import asyncio
import ipaddress
from datetime import datetime
from pathlib import Path

import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .database import get_connection, init_db, seed_demo_data
from .monitor import monitor_device, ping_ip

app = FastAPI(title="Monitoreo de Redes")
monitor_task = None

app.mount("/static", StaticFiles(directory=Path(__file__).resolve().parent / "static"), name="static")

templates = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")


class DeviceCreate(BaseModel):
    name: str
    host: str
    type: str = "host"
    check_type: str = "http"
    snmp_community: str = "public"
    warning_threshold: float = 150
    critical_threshold: float = 300
    enabled: bool = True


class DeviceUpdate(BaseModel):
    name: str | None = None
    host: str | None = None
    type: str | None = None
    check_type: str | None = None
    snmp_community: str | None = None
    warning_threshold: float | None = None
    critical_threshold: float | None = None
    enabled: bool | None = None


class NetworkScanRequest(BaseModel):
    interface_name: str
    segment: str


async def evaluate_alerts(conn, device: dict, result: dict):
    device_id = device["id"]
    existing = conn.execute(
        """
        SELECT id, level, resolved_at
        FROM alerts
        WHERE device_id = ? AND resolved_at IS NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (device_id,),
    ).fetchone()

    active_level = None
    message = None
    if result["status"] == "offline":
        active_level = "critical"
        message = f"{device['name']} está offline"
    elif result["latency"] >= device["critical_threshold"]:
        active_level = "critical"
        message = f"{device['name']} supera el umbral crítico ({result['latency']:.1f} ms)"
    elif result["latency"] >= device["warning_threshold"]:
        active_level = "warning"
        message = f"{device['name']} supera el umbral de advertencia ({result['latency']:.1f} ms)"

    if existing:
        existing_level = existing["level"]
        if active_level:
            if existing_level != active_level:
                conn.execute(
                    "UPDATE alerts SET resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (existing["id"],),
                )
                conn.execute(
                    "INSERT INTO alerts(device_id, level, message) VALUES (?, ?, ?)",
                    (device_id, active_level, message),
                )
            else:
                conn.execute(
                    "UPDATE alerts SET acknowledged = 0 WHERE id = ?",
                    (existing["id"],),
                )
        else:
            conn.execute(
                "UPDATE alerts SET resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
                (existing["id"],),
            )
    elif active_level:
        conn.execute(
            "INSERT INTO alerts(device_id, level, message) VALUES (?, ?, ?)",
            (device_id, active_level, message),
        )


async def run_monitor_cycle():
    conn = get_connection()
    try:
        devices = conn.execute(
            "SELECT * FROM devices WHERE enabled = 1 ORDER BY id"
        ).fetchall()

        for row in devices:
            device = dict(row)
            result = await monitor_device(device)
            conn.execute(
                """
                INSERT INTO checks(device_id, check_type, status, response_time, detail)
                VALUES (?, ?, ?, ?, ?)
                """,
                (device["id"], result["check_type"], result["status"], result["latency"], result["detail"]),
            )
            conn.execute(
                """
                UPDATE devices
                SET status = ?, latency = ?, last_check = CURRENT_TIMESTAMP, last_error = ?
                WHERE id = ?
                """,
                (result["status"], result["latency"], result["detail"], device["id"]),
            )
            await evaluate_alerts(conn, device, result)

        conn.commit()
    finally:
        conn.close()


async def background_monitor():
    while True:
        await run_monitor_cycle()
        await asyncio.sleep(30)


@app.on_event("startup")
async def startup():
    global monitor_task
    init_db()
    seed_demo_data()
    monitor_task = asyncio.create_task(background_monitor())


@app.on_event("shutdown")
async def shutdown():
    global monitor_task
    if monitor_task:
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    conn = get_connection()
    try:
        devices = conn.execute(
            """
            SELECT id, name, host, type, check_type, status, latency, last_check, warning_threshold, critical_threshold, enabled
            FROM devices
            ORDER BY id
            """
        ).fetchall()
        active_alerts = conn.execute(
            """
            SELECT a.id, a.level, a.message, a.created_at, d.name AS device_name
            FROM alerts a
            JOIN devices d ON d.id = a.device_id
            WHERE a.resolved_at IS NULL
            ORDER BY a.created_at DESC
            """
        ).fetchall()
        stats = {
            "total": len(devices),
            "online": sum(1 for row in devices if row[6] == "online"),
            "offline": sum(1 for row in devices if row[6] == "offline"),
            "alerts": len(active_alerts),
        }
    finally:
        conn.close()

    interfaces = []
    for iface, addrs in psutil.net_if_addrs().items():
        ipv4 = [addr.address for addr in addrs if addr.family == 2]
        if ipv4:
            interfaces.append({
                "name": iface,
                "addresses": ipv4,
            })

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "devices": devices,
            "active_alerts": active_alerts,
            "interfaces": interfaces,
            "stats": stats,
            "now": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
    )


@app.get("/api/interfaces")
async def list_interfaces():
    interfaces = []
    for iface, addrs in psutil.net_if_addrs().items():
        ipv4 = [addr.address for addr in addrs if addr.family == 2]
        if ipv4:
            interfaces.append({
                "name": iface,
                "addresses": ipv4,
            })
    return interfaces


@app.post("/api/scan")
async def scan_network(payload: NetworkScanRequest):
    try:
        network = ipaddress.ip_network(payload.segment, strict=False)
    except ValueError:
        raise HTTPException(status_code=400, detail="Segmento inválido")

    interfaces = psutil.net_if_addrs()
    if payload.interface_name not in interfaces:
        raise HTTPException(status_code=400, detail="Interfaz no encontrada")

    discovered = []
    conn = get_connection()
    try:
        for host in network.hosts():
            status, latency, detail = await ping_ip(str(host))
            if status == "online":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO devices(name, host, type, check_type, enabled, status, latency, last_check, last_error)
                    VALUES (?, ?, 'host', 'ping', 1, 'unknown', 0, CURRENT_TIMESTAMP, NULL)
                    """,
                    (f"Host {host}", str(host)),
                )
                conn.execute(
                    "UPDATE devices SET status = ?, latency = ?, last_check = CURRENT_TIMESTAMP, last_error = ? WHERE host = ?",
                    (status, latency, detail, str(host)),
                )
                discovered.append({
                    "name": f"Host {host}",
                    "host": str(host),
                    "type": "host",
                    "check_type": "ping",
                    "status": status,
                    "latency": latency,
                    "detail": detail,
                })
        conn.commit()
    finally:
        conn.close()

    return {
        "interface_name": payload.interface_name,
        "segment": str(network),
        "discovered": discovered,
        "count": len(discovered),
    }


@app.get("/api/devices")
async def list_devices():
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, name, host, type, check_type, snmp_community, warning_threshold, critical_threshold,
                   enabled, status, latency, last_check, last_error
            FROM devices
            ORDER BY id
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


@app.post("/api/devices")
async def create_device(payload: DeviceCreate):
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO devices(name, host, type, check_type, snmp_community, warning_threshold, critical_threshold, enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (payload.name, payload.host, payload.type, payload.check_type, payload.snmp_community, payload.warning_threshold, payload.critical_threshold, int(payload.enabled)),
        )
        conn.commit()
        device_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.put("/api/devices/{device_id}")
async def update_device(device_id: int, payload: DeviceUpdate):
    conn = get_connection()
    try:
        updates = []
        values = []
        if payload.name is not None:
            updates.append("name = ?")
            values.append(payload.name)
        if payload.host is not None:
            updates.append("host = ?")
            values.append(payload.host)
        if payload.type is not None:
            updates.append("type = ?")
            values.append(payload.type)
        if payload.check_type is not None:
            updates.append("check_type = ?")
            values.append(payload.check_type)
        if payload.snmp_community is not None:
            updates.append("snmp_community = ?")
            values.append(payload.snmp_community)
        if payload.warning_threshold is not None:
            updates.append("warning_threshold = ?")
            values.append(payload.warning_threshold)
        if payload.critical_threshold is not None:
            updates.append("critical_threshold = ?")
            values.append(payload.critical_threshold)
        if payload.enabled is not None:
            updates.append("enabled = ?")
            values.append(int(payload.enabled))

        if not updates:
            return {"status": "noop"}

        values.append(device_id)
        conn.execute(f"UPDATE devices SET {', '.join(updates)} WHERE id = ?", values)
        conn.commit()
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.delete("/api/devices/{device_id}")
async def delete_device(device_id: int):
    conn = get_connection()
    try:
        conn.execute("DELETE FROM checks WHERE device_id = ?", (device_id,))
        conn.execute("DELETE FROM alerts WHERE device_id = ?", (device_id,))
        conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        conn.commit()
        return {"deleted": device_id}
    finally:
        conn.close()


@app.get("/api/alerts")
async def list_alerts():
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT a.id, a.level, a.message, a.created_at, a.acknowledged, d.name AS device_name
            FROM alerts a
            JOIN devices d ON d.id = a.device_id
            WHERE a.resolved_at IS NULL
            ORDER BY a.created_at DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


@app.post("/api/alerts/{alert_id}/ack")
async def acknowledge_alert(alert_id: int):
    conn = get_connection()
    try:
        conn.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
        conn.commit()
        return {"acknowledged": alert_id}
    finally:
        conn.close()


@app.get("/api/summary")
async def summary():
    conn = get_connection()
    try:
        devices = conn.execute("SELECT status FROM devices").fetchall()
        active_alerts = conn.execute("SELECT id FROM alerts WHERE resolved_at IS NULL").fetchall()
        return {
            "total": len(devices),
            "online": sum(1 for row in devices if row[0] == "online"),
            "offline": sum(1 for row in devices if row[0] == "offline"),
            "alerts": len(active_alerts),
        }
    finally:
        conn.close()


@app.post("/api/check")
async def run_check():
    await run_monitor_cycle()
    conn = get_connection()
    try:
        devices = conn.execute(
            "SELECT id, name, host, type, check_type, status, latency, last_check FROM devices ORDER BY id"
        ).fetchall()
        return {"checked": len(devices), "results": [dict(row) for row in devices]}
    finally:
        conn.close()
