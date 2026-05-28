document.addEventListener('DOMContentLoaded', () => {
    const refreshBtn = document.getElementById('refreshBtn');
    const updateLabel = document.getElementById('last-update');
    const tableBody = document.getElementById('device-table-body');
    const alertsList = document.getElementById('alerts-list');
    const deviceForm = document.getElementById('device-form');
    const scanForm = document.getElementById('scan-form');
    const scanResults = document.getElementById('scan-results');

    const statusClass = (status) => (status === 'online' ? 'online' : 'offline');

    async function refreshSummary() {
        const response = await fetch('/api/summary');
        const summary = await response.json();
        document.getElementById('summary-total').textContent = summary.total;
        document.getElementById('summary-online').textContent = summary.online;
        document.getElementById('summary-offline').textContent = summary.offline;
        document.getElementById('summary-alerts').textContent = summary.alerts;
    }

    async function refreshAlerts() {
        const response = await fetch('/api/alerts');
        const alerts = await response.json();

        alertsList.innerHTML = alerts.length ? alerts.map(alert => `
            <article class="alert-item ${alert.level}">
                <div>
                    <p class="alert-level">${alert.level.toUpperCase()}</p>
                    <h3>${alert.device_name} - ${alert.message}</h3>
                    <p class="alert-meta">${alert.created_at}</p>
                </div>
                <button class="secondary-btn" data-alert-id="${alert.id}">Ack</button>
            </article>
        `).join('') : '<p class="empty-state">Sin alertas activas.</p>';

        alertsList.querySelectorAll('[data-alert-id]').forEach(button => {
            button.addEventListener('click', async () => {
                const alertId = button.dataset.alertId;
                await fetch(`/api/alerts/${alertId}/ack`, { method: 'POST' });
                refreshAlerts();
                refreshSummary();
            });
        });
    }

    async function refreshDevices() {
        const response = await fetch('/api/devices');
        const devices = await response.json();

        tableBody.innerHTML = devices.map(device => `
            <tr>
                <td>${device.name}</td>
                <td>${device.host}</td>
                <td>${device.type}</td>
                <td><span class="badge">${device.check_type.toUpperCase()}</span></td>
                <td><span class="status-pill ${statusClass(device.status)}">${device.status}</span></td>
                <td>${Number(device.latency).toFixed(1)}</td>
                <td>${device.last_check || '—'}</td>
                <td>
                    <button class="danger-btn" data-delete-id="${device.id}">Eliminar</button>
                </td>
            </tr>
        `).join('');

        tableBody.querySelectorAll('[data-delete-id]').forEach(button => {
            button.addEventListener('click', async () => {
                const deviceId = button.dataset.deleteId;
                await fetch(`/api/devices/${deviceId}`, { method: 'DELETE' });
                refreshData();
            });
        });
    }

    async function refreshData() {
        try {
            await fetch('/api/check', { method: 'POST' });
            await refreshDevices();
            await refreshAlerts();
            await refreshSummary();
            updateLabel.textContent = new Date().toLocaleString('es-ES');
        } catch (error) {
            console.error('Error actualizando datos', error);
        }
    }

    if (deviceForm) {
        deviceForm.addEventListener('submit', async (event) => {
            event.preventDefault();
            const formData = new FormData(deviceForm);
            const payload = {
                name: formData.get('name'),
                host: formData.get('host'),
                type: formData.get('type'),
                check_type: formData.get('check_type'),
                snmp_community: formData.get('snmp_community'),
                warning_threshold: Number(formData.get('warning_threshold')),
                critical_threshold: Number(formData.get('critical_threshold')),
                enabled: formData.get('enabled') === 'on',
            };

            await fetch('/api/devices', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });

            deviceForm.reset();
            refreshData();
        });
    }

    if (scanForm) {
        scanForm.addEventListener('submit', async (event) => {
            event.preventDefault();
            const formData = new FormData(scanForm);
            const payload = {
                interface_name: formData.get('interface_name'),
                segment: formData.get('segment'),
            };

            const response = await fetch('/api/scan', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });

            const result = await response.json();
            const hostsHtml = result.discovered.length ? result.discovered.map(host => `
                <article class="scan-host">
                    <div>
                        <p class="alert-level">${host.status.toUpperCase()}</p>
                        <h3>${host.host}</h3>
                        <p class="alert-meta">${host.detail}</p>
                    </div>
                    <span class="badge">${host.latency.toFixed(1)} ms</span>
                </article>
            `).join('') : '<p class="empty-state">No se encontraron hosts activos.</p>';

            scanResults.innerHTML = `
                <div class="scan-summary">
                    <strong>${result.segment}</strong>
                    <span>${result.count} host(s) detectado(s) en ${result.interface_name}</span>
                </div>
                <div class="scan-host-list">${hostsHtml}</div>
            `;

            refreshData();
        });
    }

    refreshBtn.addEventListener('click', refreshData);
    refreshData();
    setInterval(refreshData, 30000);
});
