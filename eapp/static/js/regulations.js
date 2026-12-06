'use strict';
document.addEventListener('DOMContentLoaded', () => {
    if (!document.getElementById('adminWorkspace')) return;
    const {api, escape: esc, money} = Garage;
    const el = id => document.getElementById(id);
    let tab = 'rules', version = 0, editVersion = 0, busy = false, authLost = false;
    let hasRegulation = null, categories = [];
    const pages = {categories: 1, parts: 1, history: 1};
    const message = (text, success = false) => Garage.message('adminMessage', text, success);
    const current = token => token === version && !authLost;

    async function loadCategoriesForSelect() {
        const rows = [];
        for (let page = 1; ; page++) {
            const result = await api('/api/admin/part-categories?page=' + page);
            rows.push(...result.data);
            if (result.data.length < 20) return rows;
        }
    }

    async function loadPanel() {
        const token = ++version;
        if (tab === 'rules') {
            hasRegulation = null; el('ruleFields').disabled = true;
            el('regulationState').textContent = 'Đang tải quy định…';
            try {
                let result;
                try { result = await api('/api/admin/regulations'); }
                catch (e) {
                    if (e.status !== 409) throw e;
                    if (!current(token)) return;
                    hasRegulation = false; el('ruleForm').reset();
                    el('regulationState').textContent = 'Chưa có quy định. Nhập VAT và số xe/ngày để khởi tạo.';
                    el('intakeCapacity').textContent = '';
                }
                if (!current(token)) return;
                if (result) {
                    hasRegulation = true;
                    el('vatRate').value = result.data.vat_rate;
                    el('maxVehicles').value = result.data.max_vehicles_per_day;
                    el('regulationState').textContent = 'Cập nhật gần nhất: ' + result.data.updated_at.replace('T', ' ') + ' (giờ VN)';
                    el('vatBadge').textContent = 'VAT ' + result.data.vat_rate + '%';
                }
                el('ruleFields').disabled = false;
                if (result) {
                    const {data: cap} = await api('/api/admin/regulations/intake-capacity');
                    if (!current(token)) return;
                    el('intakeCapacity').textContent = 'Hôm nay đã nhận ' + cap.received_count + '/' + cap.max_vehicles_per_day + ' lượt xe. Còn ' + cap.remaining + ' lượt.';
                    el('capacityBadge').textContent = 'Hôm nay: ' + cap.received_count + ' / ' + cap.max_vehicles_per_day + ' xe';
                }
            } catch (e) {
                if (current(token)) {
                    message(e.message);
                    if (hasRegulation === null) el('regulationState').textContent = 'Không tải được quy định. Bấm Tải lại; chức năng lưu đang khóa.';
                }
                return false;
            }
            return true;
        }
        const prefix = {categories: 'category', parts: 'part', history: 'history'}[tab];
        const panel = tab, page = pages[tab];
        el(prefix + 'Rows').innerHTML = '<tr><td colspan="6">Đang tải…</td></tr>';
        el(prefix + 'Prev').disabled = true; el(prefix + 'Next').disabled = true;
        try {
            let url, params = new URLSearchParams({page});
            if (panel === 'categories') {
                params.set('kw', el('categoryKeyword').value.trim());
                if (el('categoryStatus').value) params.set('status', el('categoryStatus').value);
                url = '/api/admin/part-categories?';
            } else if (panel === 'parts') {
                const fresh = await loadCategoriesForSelect();
                if (!current(token)) return;
                categories = fresh;
                const selectedFilter = el('partCategoryFilter').value;
                el('partCategoryFilter').replaceChildren(new Option('Tất cả danh mục', ''));
                categories.forEach(c => el('partCategoryFilter').add(new Option(c.name + (c.status === 'INACTIVE' ? ' (đã ngừng)' : ''), c.id)));
                el('partCategoryFilter').value = selectedFilter;
                params.set('kw', el('partKeyword').value.trim());
                if (el('partCategoryFilter').value) params.set('category_id', el('partCategoryFilter').value);
                if (el('partStatus').value) params.set('is_active', el('partStatus').value);
                url = '/api/admin/parts?';
            } else url = '/api/admin/regulations/history?';
            const {data: rows} = await api(url + params);
            if (!current(token)) return;
            el(prefix + 'Rows').replaceChildren();
            if (!rows.length) el(prefix + 'Rows').innerHTML = '<tr><td colspan="6">Không có dữ liệu ở trang này.</td></tr>';
            rows.forEach(row => {
                const tr = document.createElement('tr');
                if (panel === 'history') {
                    tr.innerHTML = '<td>' + esc(row.changed_at.replace('T', ' ')) + '</td><td>' + esc(row.user_id ?? '—') + '</td><td>' + (row.field_name === 'VAT_RATE' ? 'VAT (%)' : 'Số xe/ngày') + '</td><td>' + esc(row.old_value) + '</td><td>' + esc(row.new_value) + '</td>';
                } else {
                    const active = panel === 'categories' ? row.status === 'ACTIVE' : row.is_active;
                    tr.innerHTML = panel === 'categories'
                        ? '<td>' + esc(row.name) + '</td><td>' + esc(row.description) + '</td>'
                        : '<td>' + esc(row.name) + '</td><td>' + esc(categories.find(c => c.id === row.category_id)?.name || row.category_id) + '</td><td>' + money(row.price) + '</td><td>' + esc(row.stock_quantity) + '</td>';
                    tr.innerHTML += '<td>' + (active ? 'Đang dùng' : 'Đã ngừng') + '</td>';
                    const actions = document.createElement('td');
                    const edit = document.createElement('button'); edit.className = 'btn btn-sm btn-outline-primary me-2'; edit.textContent = 'Sửa';
                    edit.onclick = () => openEditor(panel, row.id);
                    const toggle = document.createElement('button'); toggle.className = 'btn btn-sm btn-outline-secondary'; toggle.textContent = active ? 'Ngừng sử dụng' : 'Khôi phục';
                    toggle.onclick = () => perform(toggle, async () => {
                        if (!confirm((active ? 'Ngừng sử dụng ' : 'Khôi phục ') + row.name + '?')) return;
                        const path = panel === 'categories' ? '/api/admin/part-categories/' : '/api/admin/parts/';
                        await api(path + row.id, active ? 'DELETE' : 'PATCH', active ? undefined : (panel === 'categories' ? {status: 'ACTIVE'} : {is_active: true}));
                        if (await loadPanel()) message('Đã cập nhật trạng thái.', true);
                    });
                    actions.append(edit, toggle); tr.append(actions);
                }
                el(prefix + 'Rows').append(tr);
            });
            Garage.pager(prefix, page, rows.length);
        } catch (e) {
            if (current(token)) {
                el(prefix + 'Rows').innerHTML = '<tr><td colspan="6">Không tải được dữ liệu. Bấm Tải lại để thử lại.</td></tr>';
                message(e.message);
            }
            return false;
        }
        return true;
    }

    async function openEditor(panel, id = null) {
        if (busy || authLost) return;
        const token = ++editVersion;
        const prefix = panel === 'categories' ? 'category' : 'part';
        el(prefix + 'Form').classList.add('d-none'); message('');
        try {
            const row = id ? (await api((panel === 'categories' ? '/api/admin/part-categories/' : '/api/admin/parts/') + id)).data : null;
            if (panel === 'parts') {
                const fresh = await loadCategoriesForSelect();
                if (token !== editVersion || panel !== tab || authLost) return;
                categories = fresh;
                el('partCategory').replaceChildren(new Option('Chọn danh mục', ''));
                categories.filter(c => c.status === 'ACTIVE' || c.id === row?.category_id).forEach(c => el('partCategory').add(new Option(c.name + (c.status === 'INACTIVE' ? ' (đã ngừng)' : ''), c.id)));
            }
            if (token !== editVersion || panel !== tab || authLost) return;
            el(prefix + 'Form').reset();
            el(prefix + 'Id').value = id || '';
            el(prefix + 'FormTitle').textContent = (id ? 'Sửa ' : 'Thêm ') + (panel === 'categories' ? 'danh mục' : 'linh kiện');
            if (panel === 'categories') {
                el('categoryName').value = row?.name || '';
                el('categoryDescription').value = row?.description || '';
                el('categoryState').value = row?.status || 'ACTIVE';
            } else {
                el('partName').value = row?.name || '';
                el('partCategory').value = row?.category_id || '';
                el('partPrice').value = row?.price || '';
                el('partStock').value = row?.stock_quantity ?? 0;
                el('partImage').value = row?.image || '';
                el('partActive').value = String(row?.is_active ?? true);
            }
            el(prefix + 'Form').classList.remove('d-none'); el(prefix + 'Name').focus();
        } catch (e) { if (token === editVersion) message(e.message); }
    }

    async function perform(button, action) {
        if (busy || authLost) return;
        busy = true; button.disabled = true; message('');
        try { await action(); } catch (e) { message(e.message); }
        finally { busy = false; if (!authLost) button.disabled = false; }
    }

    el('ruleForm').onsubmit = event => {
        event.preventDefault();
        if (hasRegulation === null) return;
        const body = {vat_rate: el('vatRate').value, max_vehicles_per_day: Number(el('maxVehicles').value)};
        perform(event.submitter, async () => {
            if (!confirm('Lưu VAT ' + body.vat_rate + '% và giới hạn ' + body.max_vehicles_per_day + ' xe/ngày?')) return;
            try {
                await api('/api/admin/regulations', hasRegulation ? 'PATCH' : 'POST', body);
                if (await loadPanel()) message('Đã lưu quy định.', true);
            } catch (e) {
                // Sau loi khong suy doan POST/PATCH; buoc tai lai trang thai truoc lan luu tiep.
                hasRegulation = null; el('ruleFields').disabled = true;
                throw new Error(e.message + ' Bấm Tải lại trước khi lưu tiếp.');
            }
        });
    };
    el('categoryForm').onsubmit = event => {
        event.preventDefault(); const id = el('categoryId').value;
        perform(event.submitter, async () => {
            await api('/api/admin/part-categories' + (id ? '/' + id : ''), id ? 'PATCH' : 'POST', {
                name: el('categoryName').value.trim(), description: el('categoryDescription').value, status: el('categoryState').value
            });
            el('categoryForm').classList.add('d-none'); if (await loadPanel()) message('Đã lưu danh mục.', true);
        });
    };
    el('partForm').onsubmit = event => {
        event.preventDefault(); const id = el('partId').value;
        perform(event.submitter, async () => {
            await api('/api/admin/parts' + (id ? '/' + id : ''), id ? 'PATCH' : 'POST', {
                category_id: Number(el('partCategory').value), name: el('partName').value.trim(), price: el('partPrice').value,
                stock_quantity: Number(el('partStock').value), image: el('partImage').value || null, is_active: el('partActive').value === 'true'
            });
            el('partForm').classList.add('d-none'); if (await loadPanel()) message('Đã lưu linh kiện và đơn giá.', true);
        });
    };
    document.querySelectorAll('[data-admin-tab]').forEach(button => button.onclick = () => {
        if (busy || authLost) return;
        tab = button.dataset.adminTab; ++editVersion;
        el('categoryForm').classList.add('d-none'); el('partForm').classList.add('d-none');
        document.querySelectorAll('[data-admin-panel]').forEach(p => p.classList.toggle('d-none', p.dataset.adminPanel !== tab));
        document.querySelectorAll('[data-admin-tab]').forEach(b => b.className = 'btn btn-' + (b.dataset.adminTab === tab ? 'primary' : 'outline-primary'));
        message(''); loadPanel();
    });
    for (const [panel, prefix] of [['categories', 'category'], ['parts', 'part'], ['history', 'history']]) {
        for (const [suffix, delta] of [['Prev', -1], ['Next', 1]]) el(prefix + suffix).onclick = () => {
            if (busy || authLost) return; pages[panel] += delta; message(''); loadPanel();
        };
        el(prefix + 'Search')?.addEventListener('submit', event => {
            event.preventDefault(); if (busy || authLost) return; pages[panel] = 1; message(''); loadPanel();
        });
    }
    el('newCategory').onclick = () => openEditor('categories');
    el('newPart').onclick = () => openEditor('parts');
    document.querySelectorAll('[data-close]').forEach(b => b.onclick = () => { if (!busy) { ++editVersion; el(b.dataset.close).classList.add('d-none'); } });
    el('adminReload').onclick = () => { if (!busy && !authLost) { message(''); loadPanel(); } };
    window.addEventListener('garage-auth-error', () => {
        authLost = true; ++version; ++editVersion;
        document.querySelectorAll('#adminWorkspace fieldset, #adminWorkspace button').forEach(e => e.disabled = true);
    });
    loadPanel();
});
