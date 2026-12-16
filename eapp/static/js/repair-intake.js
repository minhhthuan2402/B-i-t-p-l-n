'use strict';
document.addEventListener('DOMContentLoaded', () => {
    if (!document.getElementById('intakeWorkspace')) return;
    const {api, escape: esc, pager, message} = Garage;
    const form = document.getElementById('intakeForm');
    const rows = document.getElementById('intakeRows');
    let page = 1, busy = false, authLost = false;
    const statusNames = {
        RECEIVED: 'Chờ sửa', IN_REPAIR: 'Đang sửa', REPAIRED: 'Đã sửa',
        DELIVERED: 'Đã giao xe', CANCELLED: 'Đã hủy'
    };

    async function loadIntakes() {
        rows.innerHTML = '<tr><td colspan="7" class="text-secondary">Đang tải…</td></tr>';
        const params = new URLSearchParams({
            page,
            kw: document.getElementById('intakeKeyword').value.trim(),
            status: document.getElementById('intakeStatus').value
        });
        try {
            const result = await api('/api/vehicle-intakes?' + params);
            rows.replaceChildren();
            if (!result.data.length) {
                rows.innerHTML = '<tr><td colspan="7" class="text-secondary">Không có phiếu ở trang này.</td></tr>';
            }
            result.data.forEach(intake => {
                const tr = document.createElement('tr');
                const received = (intake.received_at || '').replace('T', ' ').slice(0, 16);
                const type = intake.vehicle.vehicle_type === 'CAR' ? 'Ô tô' : 'Xe máy';
                tr.innerHTML = '<td>#' + esc(intake.id) + '</td>' +
                    '<td>' + esc(received) + '</td>' +
                    '<td>' + esc(intake.customer.full_name) + '<br><small class="text-secondary">' + esc(intake.customer.phone_number || '—') + '</small></td>' +
                    '<td>' + esc(intake.vehicle.license_plate) + '</td>' +
                    '<td>' + type + '</td>' +
                    '<td class="text-wrap" style="min-width:220px">' + esc(intake.description) + '</td>' +
                    '<td>' + esc(statusNames[intake.status] || intake.status) + '</td>';
                rows.append(tr);
            });
            pager('intake', page, result.data.length);
        } catch (error) {
            rows.innerHTML = '<tr><td colspan="7" class="text-danger">Không tải được danh sách phiếu.</td></tr>';
            message('intakeMessage', error.message);
        }
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy || authLost) return;
        busy = true;
        const button = document.getElementById('intakeSubmit');
        button.disabled = true;
        message('intakeMessage', '');
        const body = {
            customer_name: form.elements.customer_name.value.trim(),
            phone_number: form.elements.phone_number.value.trim() || null,
            address: form.elements.address.value.trim() || null,
            license_plate: form.elements.license_plate.value.trim(),
            vehicle_type: form.elements.vehicle_type.value,
            brand: form.elements.brand.value.trim() || null,
            description: form.elements.description.value.trim()
        };
        try {
            const result = await api('/api/vehicle-intakes', 'POST', body);
            message('intakeMessage', result.message + ' Mã phiếu: #' + result.ticket_code, true);
            form.reset();
            page = 1;
            await loadIntakes();
        } catch (error) {
            message('intakeMessage', error.message);
        } finally {
            busy = false;
            button.disabled = authLost;
        }
    });

    document.getElementById('intakeSearch').addEventListener('submit', event => {
        event.preventDefault();
        if (busy || authLost) return;
        page = 1;
        loadIntakes();
    });
    document.getElementById('intakeReload').addEventListener('click', () => {
        if (!busy && !authLost) loadIntakes();
    });
    document.getElementById('intakePrev').addEventListener('click', () => {
        if (page > 1 && !busy && !authLost) { page--; loadIntakes(); }
    });
    document.getElementById('intakeNext').addEventListener('click', () => {
        if (!busy && !authLost) { page++; loadIntakes(); }
    });
    window.addEventListener('garage-auth-error', () => {
        authLost = true;
        document.querySelectorAll('#intakeWorkspace button, #intakeWorkspace input, #intakeWorkspace select, #intakeWorkspace textarea').forEach(el => el.disabled = true);
    });
    loadIntakes();
});
