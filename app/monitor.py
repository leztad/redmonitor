import asyncio
import platform
import re
import subprocess
import time
from urllib.parse import urlparse

import aiohttp

try:
    from pysnmp.hlapi import CommunityData, ContextData, ObjectIdentity, ObjectType, SnmpEngine, UdpTransportTarget, getCmd
except ImportError:
    CommunityData = ContextData = ObjectIdentity = ObjectType = SnmpEngine = UdpTransportTarget = None
    getCmd = None


def parse_host_port(target: str) -> tuple[str, int]:
    target = target.strip()
    if not target:
        return target, 161

    if target.startswith(("http://", "https://")):
        parsed = urlparse(target)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return host, port

    if "/" in target:
        clean = target.split("/", 1)[0]
        target = clean

    if ":" in target and target.count(":") == 1:
        host, port = target.rsplit(":", 1)
        if port.isdigit():
            return host, int(port)

    return target, 161


async def ping_ip(target: str, timeout: float = 1.0) -> tuple[str, float, str]:
    host = target.strip()
    if not host:
        return "offline", 9999, "Host vacío"

    if platform.system().lower().startswith("win"):
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(int(timeout)), host]

    start = time.perf_counter()
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        latency = (time.perf_counter() - start) * 1000
        stdout = (result.stdout or "") + (result.stderr or "")

        if "TTL=" in stdout or "ttl=" in stdout or "Respuesta desde" in stdout or "bytes from" in stdout:
            latency_value = None
            match = re.search(r"time[=<]\s*([0-9]+)ms", stdout, re.IGNORECASE)
            if match:
                latency_value = float(match.group(1))
            elif re.search(r"Tiempo<1ms", stdout, re.IGNORECASE):
                latency_value = 0.5
            if latency_value is None:
                latency_value = round(latency, 2)
            return "online", round(latency_value, 2), "Respuesta ICMP"

        return "offline", round(latency, 2), "Sin respuesta ICMP"
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        return "offline", round(latency, 2), f"Error ICMP: {exc}"


async def http_check(target: str, timeout: float = 3.0) -> tuple[str, float, str]:
    normalized = target if target.startswith(("http://", "https://")) else f"http://{target}"
    start = time.perf_counter()
    try:
        timeout_cfg = aiohttp.ClientTimeout(total=timeout)
        async with aiohttp.ClientSession(timeout=timeout_cfg) as session:
            async with session.get(normalized, ssl=False) as response:
                latency = (time.perf_counter() - start) * 1000
                status = "online" if response.status < 500 else "offline"
                return status, round(latency, 2), f"HTTP {response.status}"
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        return "offline", round(latency, 2), f"Error HTTP: {exc}"


async def tcp_check(target: str, timeout: float = 3.0) -> tuple[str, float, str]:
    host, port = parse_host_port(target)
    start = time.perf_counter()
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        writer.close()
        await writer.wait_closed()
        latency = (time.perf_counter() - start) * 1000
        return "online", round(latency, 2), f"TCP {port} abierto"
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        return "offline", round(latency, 2), f"Error TCP: {exc}"


async def ping_check(target: str, timeout: float = 3.0) -> tuple[str, float, str]:
    host, _ = parse_host_port(target)
    status, latency, detail = await ping_ip(host, timeout=timeout)
    if status == "online":
        return "online", latency, detail
    return "offline", latency, detail


async def snmp_check(target: str, community: str = "public", timeout: float = 3.0) -> tuple[str, float, str]:
    if getCmd is None:
        return "offline", 9999, "SNMP no disponible (biblioteca no instalada)"

    host, port = parse_host_port(target)
    start = time.perf_counter()
    try:
        iterator = getCmd(
            SnmpEngine(),
            CommunityData(community, mpModel=1),
            UdpTransportTarget((host, port), timeout=int(timeout), retries=0),
            ContextData(),
            ObjectType(ObjectIdentity("SNMPv2-MIB", "sysUpTime.0")),
        )
        error_indication, error_status, error_index, var_binds = next(iterator)
        latency = (time.perf_counter() - start) * 1000
        if error_indication or error_status:
            return "offline", round(latency, 2), f"SNMP error: {error_indication or error_status}"
        sys_uptime = str(var_binds[0][1]) if var_binds else "desconocido"
        return "online", round(latency, 2), f"SNMP OK ({sys_uptime})"
    except Exception as exc:
        latency = (time.perf_counter() - start) * 1000
        return "offline", round(latency, 2), f"Error SNMP: {exc}"


async def monitor_device(device: dict) -> dict:
    check_type = (device.get("check_type") or "http").strip().lower()
    if check_type == "tcp":
        status, latency, detail = await tcp_check(device["host"])
    elif check_type == "ping":
        status, latency, detail = await ping_check(device["host"])
    elif check_type == "snmp":
        status, latency, detail = await snmp_check(device["host"], community=device.get("snmp_community") or "public")
    else:
        status, latency, detail = await http_check(device["host"])

    return {
        "device_id": device["id"],
        "status": status,
        "latency": latency,
        "check_type": check_type,
        "detail": detail,
    }
