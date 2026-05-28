# Monitoreo de Redes (Python)

Sistema web local para monitoreo de redes con panel de control, administración de dispositivos, alertas persistentes y checks HTTP/TCP/PING/SNMP.

## Ejecutar

1. Crear entorno virtual:
   python -m venv .venv
   .venv\Scripts\activate

2. Instalar dependencias:
   pip install -r requirements.txt

3. Ejecutar la app:
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

4. Abrir en el navegador:
   http://localhost:8000

## Funcionalidades

- Dashboard con resumen de dispositivos, alertas y estado.
- Alta, modificación y eliminación de dispositivos.
- Checks HTTP, TCP, PING y SNMP.
- Alertas automáticas con resolución/ack.
- Historial automático en SQLite.
