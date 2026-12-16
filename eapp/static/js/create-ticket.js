'use strict';
document.addEventListener('DOMContentLoaded', () => {
    if (!document.getElementById('repairWorkspace')) return;
    const {api, escape: esc, money, message} = Garage;
    const intakeSelect = document.getElementById('intakeSelect');
    const intakeInfo = document.getElementById('intakeInfo');
    const partSelect = document.getElementById('partSelect');
    const currentPartsBody = document.getElementById('currentParts');
    const itemsBody = document.getElementById('repairItems');
    const activeOrdersBody = document.getElementById('activeOrders');
    let intakes = [], parts = [], selectedParts = [], items = [];
    let intakePage = 1, busy = false, authLost = false;

    function selectedIntake() {
        return intakes.find(row => String(row.id) === intakeSelect.value) || null;
    }

    function updateSaveButton() {
        document.getElementById('saveRepairOrder').disabled = busy || authLost || !intakeSelect.value || !items.length;
    }

    async function loadIntakes() {
        const params = new URLSearchParams({
            status: 'RECEIVED', page: intakePage,
            kw: document.getElementById('intakeLookupKeyword').value.trim()
        });
        const result = await api('/api/vehicle-intakes?' + params);
        intakes = result.data;
        intakeSelect.replaceChildren(new Option(intakes.length ? 'Chọn phiếu tiếp nhận' : 'Không có xe chờ sửa', ''));
        intakes.forEach(row => {
            const label = '#' + row.id + ' · ' + row.vehicle.license_plate + ' · ' + row.customer.full_name;
            intakeSelect.add(new Option(label, row.id));
        });
        intakeInfo.textContent = intakes.length
            ? 'Chọn một xe để xem lỗi khách mô tả.'
            : 'Hiện không có phiếu tiếp nhận ở trang này.';
        document.getElementById('intakePrev').disabled = intakePage <= 1;
        document.getElementById('intakeNext').disabled = result.data.length < 20;
        updateSaveButton();
    }

    function showIntake() {
        const row = selectedIntake();
        if (!row) {
            intakeInfo.textContent = 'Chọn phiếu để xem thông tin xe và lỗi khách mô tả.';
            updateSaveButton();
            return;
        }
        intakeInfo.innerHTML = '<strong>Khách:</strong> ' + esc(row.customer.full_name) +
            ' · <strong>Điện thoại:</strong> ' + esc(row.customer.phone_number || '—') +
            ' · <strong>Xe:</strong> ' + esc(row.vehicle.license_plate) + ' (' +
            (row.vehicle.vehicle_type === 'CAR' ? 'Ô tô' : 'Xe máy') + ')' +
            '<br><strong>Lỗi khách mô tả:</strong> ' + esc(row.description);
        updateSaveButton();
    }

    async function loadParts() {
        const resultRows = [];
        for (let page = 1; page <= 50; page++) {
            const result = await api('/api/technician/parts?page=' + page);
            resultRows.push(...result.data);
            if (result.data.length < 20) break;
        }
        parts = resultRows;
        partSelect.replaceChildren(new Option('Không dùng linh kiện', ''));
        parts.forEach(part => {
            const label = part.name + ' · ' + money(part.price) + ' · Tồn ' + part.stock_quantity;
            partSelect.add(new Option(label, part.id));
        });
    }

    function renderSelectedParts() {
        currentPartsBody.replaceChildren();
        if (!selectedParts.length) {
            currentPartsBody.innerHTML = '<tr><td colspan="5" class="text-secondary">Chưa chọn linh kiện.</td></tr>';
            return;
        }
        selectedParts.forEach((part, index) => {
            const tr = document.createElement('tr');
            tr.innerHTML = '<td>' + esc(part.name) + '</td><td>' + esc(part.stock_quantity) +
                '</td><td>' + esc(part.quantity) + '</td><td>' + money(part.price) +
                '</td><td><button class="btn btn-sm btn-outline-danger" type="button" data-remove-part="' + index + '">Bỏ</button></td>';
            currentPartsBody.append(tr);
        });
        currentPartsBody.querySelectorAll('[data-remove-part]').forEach(button => {
            button.addEventListener('click', () => {
                selectedParts.splice(Number(button.dataset.removePart), 1);
                renderSelectedParts();
            });
        });
    }

    function renderItems() {
        itemsBody.replaceChildren();
        if (!items.length) {
            itemsBody.innerHTML = '<tr><td colspan="6" class="text-secondary">Chưa có hạng mục.</td></tr>';
        }
        let grandTotal = 0;
        items.forEach((item, index) => {
            const laborTotal = item.price * item.quantity;
            const partsTotal = item.parts.reduce((sum, part) => sum + Number(part.price) * part.quantity, 0);
            const rowTotal = laborTotal + partsTotal;
            grandTotal += rowTotal;
            const partNames = item.parts.length
                ? item.parts.map(part => esc(part.name) + ' × ' + esc(part.quantity)).join('<br>')
                : '<span class="text-secondary">Không dùng</span>';
            const tr = document.createElement('tr');
            tr.innerHTML = '<td><strong>' + esc(item.service_name) + '</strong>' +
                (item.notes ? '<br><small class="text-secondary">' + esc(item.notes) + '</small>' : '') +
                '</td><td>' + esc(item.quantity) + '</td><td>' + money(laborTotal) +
                '</td><td>' + partNames + '</td><td>' + money(rowTotal) +
                '</td><td><button class="btn btn-sm btn-outline-danger" type="button" data-remove-item="' + index + '">Xóa</button></td>';
            itemsBody.append(tr);
        });
        document.getElementById('repairTotal').textContent = money(grandTotal);
        itemsBody.querySelectorAll('[data-remove-item]').forEach(button => {
            button.addEventListener('click', () => {
                items.splice(Number(button.dataset.removeItem), 1);
                renderItems();
                updateSaveButton();
            });
        });
        updateSaveButton();
    }

    async function loadActiveOrders() {
        activeOrdersBody.innerHTML = '<tr><td colspan="5" class="text-secondary">Đang tải…</td></tr>';
        try {
            const result = await api('/api/repair-orders?status=IN_PROGRESS');
            activeOrdersBody.replaceChildren();
            if (!result.data.length) {
                activeOrdersBody.innerHTML = '<tr><td colspan="5" class="text-secondary">Không có phiếu đang sửa cần hoàn tất.</td></tr>';
                return;
            }
            result.data.forEach(order => {
                const tr = document.createElement('tr');
                tr.innerHTML = '<td>#' + esc(order.id) + '</td><td>' + esc(order.intake.vehicle.license_plate) +
                    '</td><td>' + esc(order.intake.customer.full_name) + '</td><td>' + money(order.total_cost) +
                    '</td><td><button class="btn btn-sm btn-success" type="button" data-complete-order="' + esc(order.id) + '">Hoàn tất</button></td>';
                activeOrdersBody.append(tr);
            });
            activeOrdersBody.querySelectorAll('[data-complete-order]').forEach(button => {
                button.addEventListener('click', () => finishOrder(Number(button.dataset.completeOrder), button));
            });
        } catch (error) {
            activeOrdersBody.innerHTML = '<tr><td colspan="5" class="text-danger">Không tải được phiếu đang sửa.</td></tr>';
            message('repairMessage', error.message);
        }
    }

    async function finishOrder(orderId, button) {
        if (busy || authLost) return;
        busy = true;
        if (button) button.disabled = true;
        updateSaveButton();
        try {
            await api('/api/repair-orders/' + orderId, 'PATCH', {status: 'COMPLETED'});
            message('repairMessage', 'Phiếu sửa chữa #' + orderId + ' đã hoàn tất.', true);
            await Promise.all([loadIntakes(), loadActiveOrders()]);
        } catch (error) {
            message('repairMessage', error.message);
        } finally {
            busy = false;
            updateSaveButton();
            if (button && button.isConnected && !authLost) button.disabled = false;
        }
    }

    document.getElementById('intakeLookup').addEventListener('submit', async event => {
        event.preventDefault();
        if (busy || authLost) return;
        intakePage = 1;
        try { await loadIntakes(); showIntake(); }
        catch (error) { message('repairMessage', error.message); }
    });
    document.getElementById('intakePrev').addEventListener('click', async () => {
        if (intakePage <= 1 || busy || authLost) return;
        intakePage--;
        try { await loadIntakes(); showIntake(); }
        catch (error) { message('repairMessage', error.message); }
    });
    document.getElementById('intakeNext').addEventListener('click', async () => {
        if (busy || authLost) return;
        intakePage++;
        try { await loadIntakes(); showIntake(); }
        catch (error) { message('repairMessage', error.message); }
    });
    intakeSelect.addEventListener('change', showIntake);

    document.getElementById('addPart').addEventListener('click', () => {
        if (busy || authLost || !partSelect.value) return;
        const part = parts.find(row => String(row.id) === partSelect.value);
        const quantity = Number(document.getElementById('partQuantity').value);
        if (!part || !Number.isInteger(quantity) || quantity < 1) {
            message('repairMessage', 'Chọn linh kiện và nhập số lượng hợp lệ.');
            return;
        }
        const existing = selectedParts.find(row => row.part_id === part.id);
        const totalQuantity = quantity + (existing?.quantity || 0);
        if (totalQuantity > part.stock_quantity) {
            message('repairMessage', 'Số lượng dùng vượt tồn kho của ' + part.name + '.');
            return;
        }
        if (existing) existing.quantity = totalQuantity;
        else selectedParts.push({part_id: part.id, name: part.name, price: part.price,
                                 stock_quantity: part.stock_quantity, quantity});
        message('repairMessage', '');
        partSelect.value = '';
        document.getElementById('partQuantity').value = '1';
        renderSelectedParts();
    });

    document.getElementById('repairItemForm').addEventListener('submit', event => {
        event.preventDefault();
        if (busy || authLost) return;
        const name = document.getElementById('serviceName').value.trim();
        const price = Number(document.getElementById('laborPrice').value);
        const quantity = Number(document.getElementById('serviceQuantity').value);
        if (!name || !Number.isFinite(price) || price < 0 || !Number.isInteger(quantity) || quantity < 1) {
            message('repairMessage', 'Nhập tên hạng mục, đơn giá và số lượng hợp lệ.');
            return;
        }
        items.push({
            service_name: name, price, quantity,
            notes: document.getElementById('serviceNotes').value.trim(),
            parts: selectedParts.map(part => ({part_id: part.part_id, quantity: part.quantity}))
        });
        selectedParts = [];
        event.target.reset();
        document.getElementById('serviceQuantity').value = '1';
        document.getElementById('partQuantity').value = '1';
        renderSelectedParts();
        renderItems();
        message('repairMessage', 'Đã thêm hạng mục. Bạn có thể tiếp tục thêm hạng mục khác. ', true);
    });

    document.getElementById('saveRepairOrder').addEventListener('click', async () => {
        const intake = selectedIntake();
        if (!intake || !items.length || busy || authLost) return;
        busy = true;
        updateSaveButton();
        message('repairMessage', 'Đang lưu phiếu sửa chữa…', true);
        try {
            const result = await api('/api/repair-orders', 'POST', {
                intake_id: intake.id,
                items: items.map(item => ({
                    service_name: item.service_name, price: item.price,
                    quantity: item.quantity, notes: item.notes, parts: item.parts
                }))
            });
            const orderId = result.data.id;
            items = [];
            selectedParts = [];
            renderSelectedParts();
            renderItems();
            try {
                await api('/api/repair-orders/' + orderId, 'PATCH', {status: 'COMPLETED'});
                message('repairMessage', 'Đã lưu và hoàn tất phiếu sửa chữa #' + orderId + '.', true);
            } catch (error) {
                message('repairMessage', 'Đã lưu phiếu #' + orderId + ', nhưng chưa hoàn tất được: ' + error.message + '. Bạn có thể bấm Hoàn tất trong danh sách bên dưới.', false);
            }
            await Promise.all([loadIntakes(), loadActiveOrders()]);
        } catch (error) {
            message('repairMessage', error.message);
        } finally {
            busy = false;
            updateSaveButton();
        }
    });

    document.getElementById('repairReload').addEventListener('click', async () => {
        if (busy || authLost) return;
        try { await Promise.all([loadIntakes(), loadParts(), loadActiveOrders()]); }
        catch (error) { message('repairMessage', error.message); }
    });
    window.addEventListener('garage-auth-error', () => {
        authLost = true;
        document.querySelectorAll('#repairWorkspace button, #repairWorkspace input, #repairWorkspace select').forEach(el => el.disabled = true);
    });

    Promise.all([loadIntakes(), loadParts(), loadActiveOrders()]).catch(error => message('repairMessage', error.message));
});
