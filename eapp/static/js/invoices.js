'use strict';
document.addEventListener('DOMContentLoaded', () => {
    if (!document.getElementById('paymentWorkspace')) return;
    const {api, escape: esc, money} = Garage;
    const list = document.getElementById('invoiceList');
    const detail = document.getElementById('invoiceDetail');
    let tab = 'UNPAID', page = 1, listVersion = 0, detailVersion = 0;
    let selected = null, timer = null, busy = false, authLost = false;
    const lastQuery = new Map();
    const error = message => Garage.message('paymentError', message);
    const statusName = value => ({PENDING: 'Chờ xác minh', SUCCESS: 'Thành công', FAILED: 'Thất bại',
        CANCELLED: 'Đã hủy', EXPIRED: 'Hết hạn', PAID: 'Đã thanh toán', UNPAID: 'Chưa thanh toán'}[value] || value);

    function clearSelection() {
        selected = null; detailVersion++; clearTimeout(timer);
        detail.textContent = 'Chọn một mục trong danh sách.';
    }

    async function loadList() {
        const version = ++listVersion, requestedTab = tab;
        list.textContent = 'Đang tải…';
        document.getElementById('invoicePrev').disabled = true;
        document.getElementById('invoiceNext').disabled = true;
        const params = new URLSearchParams({page, kw: document.getElementById('invoiceKeyword').value.trim()});
        if (requestedTab !== 'ORDERS') params.set('status', requestedTab);
        try {
            const result = await api((requestedTab === 'ORDERS' ? '/api/repair-orders/payable?' : '/api/invoices?') + params);
            if (version !== listVersion || authLost) return;
            list.replaceChildren();
            if (!result.data.length) list.textContent = 'Không có dữ liệu ở trang này.';
            result.data.forEach(row => {
                const button = document.createElement('button');
                button.type = 'button'; button.className = 'list-group-item list-group-item-action';
                button.textContent = row.license_plate + ' — ' + row.customer_name + ' | ' +
                    (requestedTab === 'ORDERS' ? 'Phiếu #' + row.id : 'HĐ #' + row.id + ' · ' + money(row.total_amount) +
                        (Number(row.overpaid_amount) > 0 ? ' · CẦN XỬ LÝ THU TRÙNG' : row.needs_reconciliation ? ' · Cần đối soát' : ''));
                button.addEventListener('click', () => {
                    if (busy) return;
                    error(''); clearSelection();
                    if (requestedTab === 'ORDERS') {
                        detail.innerHTML = '<p>Khách hàng: ' + esc(row.customer_name) + '</p><p>Biển số: ' + esc(row.license_plate) + '</p><button class="btn btn-primary" id="createInvoiceButton">Lập hóa đơn</button>';
                        document.getElementById('createInvoiceButton').onclick = () => mutate(async () => {
                            const response = await api('/api/invoices', 'POST', {repair_order_id: row.id});
                            switchTab('UNPAID', false);
                            await loadList();
                            await showInvoice(response.data.id);
                        });
                    } else showInvoice(row.id);
                });
                list.append(button);
            });
            Garage.pager('invoice', page, result.data.length);
        } catch (e) {
            if (version === listVersion) { list.textContent = 'Không tải được danh sách. Bấm Tải lại để thử lại.'; error(e.message); }
        }
    }

    function invoiceHTML(inv) {
        let html = '<h4>Hóa đơn #' + esc(inv.id) + '</h4><p>Khách hàng: ' + esc(inv.customer_name) +
            '<br>Biển số: ' + esc(inv.license_plate) + '<br>Ngày lập (VN): ' + esc(inv.issued_at?.slice(0, 19).replace('T', ' ')) + '</p>';
        html += '<div class="table-responsive"><table class="table table-bordered"><thead><tr><th>Nội dung</th><th>SL</th><th>Đơn giá</th><th>Thành tiền</th></tr></thead><tbody>';
        inv.items.forEach(item => {
            html += '<tr><td>[Công] ' + esc(item.service_name) + '</td><td>' + esc(item.quantity) + '</td><td>' + money(item.price) + '</td><td>' + money(item.labor_amount) + '</td></tr>';
            item.parts.forEach(part => { html += '<tr><td>[Linh kiện] ' + esc(part.name) + '</td><td>' + esc(part.quantity) + '</td><td>' + money(part.price) + '</td><td>' + money(part.amount) + '</td></tr>'; });
        });
        return html + '</tbody></table></div><p>Tiền công: <b>' + money(inv.labor_cost) + '</b><br>Tiền linh kiện: <b>' + money(inv.parts_cost) +
            '</b><br>VAT (' + esc(inv.vat_rate) + '%): <b>' + money(inv.vat_amount) + '</b></p><h5>Tổng tiền: ' + money(inv.total_amount) + '</h5><p>Trạng thái: ' + esc(statusName(inv.status)) + '</p>';
    }

    async function showInvoice(id, forceQuery = false) {
        selected = id; clearTimeout(timer);
        const version = ++detailVersion;
        try {
            let {data: inv} = await api('/api/invoices/' + id);
            if (version !== detailVersion || selected !== id || authLost) return;
            renderInvoice(inv);
            if (inv.payments.some(p => p.status === 'PENDING') &&
                (forceQuery || (!busy && Date.now() - (lastQuery.get(id) || 0) >= 30000))) {
                lastQuery.set(id, Date.now());
                try {
                    const result = await api('/api/invoices/' + id + '/reconcile', 'POST');
                    if (version !== detailVersion || selected !== id || authLost) return;
                    inv = result.data; renderInvoice(inv, result.warnings || []);
                } catch (e) {
                    if (version !== detailVersion || selected !== id || authLost) return;
                    renderInvoice(inv, [e.message]);
                }
            }
            if (inv.status === 'PAID' && new URLSearchParams(location.search).get('vnpay') === 'returned') {
                Garage.message('paymentNotice', 'Hệ thống đã xác nhận thanh toán thành công. Bạn có thể in hóa đơn.', true);
            }
            const pending = inv.payments.some(p => p.status === 'PENDING');
            if (pending) scheduleCheck(id);
            if (inv.status === 'PAID' && tab === 'UNPAID') {
                switchTab('PAID', false); await loadList();
            }
        } catch (e) {
            if (version === detailVersion) {
                error(e.message);
                detail.textContent = 'Không tải được trạng thái hiện tại. Bấm Tải lại để kiểm tra trước khi thu tiền.';
            }
        }
    }

    function scheduleCheck(id) {
        timer = setTimeout(() => {
            if (selected !== id || authLost) return;
            if (busy || document.hidden) scheduleCheck(id);
            else showInvoice(id);
        }, 5000);
    }

    function renderInvoice(inv, warnings = []) {
        detail.innerHTML = invoiceHTML(inv);
        const history = document.createElement('div');
        history.innerHTML = '<h6 class="mt-3">Lịch sử giao dịch</h6>';
        inv.payments.forEach(p => {
            const line = document.createElement('p'); line.className = 'small mb-1';
            line.textContent = p.payment_method + ' · ' + statusName(p.status) + ' · ' + money(p.amount) + ' · ' + p.transaction_reference;
            history.append(line);
        });
        detail.append(history);
        if (Number(inv.overpaid_amount) > 0) {
            const warning = document.createElement('p'); warning.className = 'alert alert-danger mt-3';
            warning.textContent = 'Phát hiện thu trùng: đã nhận ' + money(inv.received_amount) + ', vượt hóa đơn ' + money(inv.overpaid_amount) + '. Cần đối soát và hoàn phần thu dư cho khách. Hệ thống chưa tự hoàn tiền.';
            detail.append(warning);
        }
        warnings.forEach(message => {
            const warning = document.createElement('p'); warning.className = 'alert alert-warning mt-3';
            warning.textContent = message; detail.append(warning);
        });
        function button(label, action, style = 'primary') {
            const el = document.createElement('button'); el.className = 'btn btn-' + style + ' mt-3 me-2';
            el.type = 'button'; el.textContent = label; el.onclick = () => mutate(action); el.disabled = busy || authLost;
            detail.append(el);
        }
        const pending = inv.payments.find(p => p.status === 'PENDING');
        if (pending) {
            const text = document.createElement('p'); text.className = 'alert alert-warning mt-3';
            text.textContent = inv.status === 'PAID'
                ? 'Hóa đơn đã thanh toán nhưng còn giao dịch VNPAY chờ xác minh. Hệ thống tiếp tục kiểm tra để phát hiện thu trùng; không yêu cầu khách thanh toán thêm.'
                : 'VNPAY chưa xác nhận kết quả. Hệ thống đọc trạng thái mỗi 5 giây và đối soát trực tiếp VNPAY mỗi 30 giây. Trước khi nhận tiền mặt, kiểm tra khách đã bị trừ tiền chưa.';
            detail.append(text);
            if (inv.status === 'UNPAID' && pending.expires_at && Date.parse(pending.expires_at + '+07:00') > Date.now()) {
                button('Mở lại VNPAY', async () => {
                    const result = await api('/api/invoices/' + inv.id + '/payment-link');
                    location.assign(result.payment_url);
                }, 'outline-primary');
            }
            button('Đối soát VNPAY ngay', () => showInvoice(inv.id, true), 'outline-secondary');
        }
        if (inv.status === 'UNPAID') {
            if (!pending) button('Thanh toán VNPAY', () => pay(inv.id, 'VNPAY'));
            button('Xác nhận đã nhận tiền mặt', () => confirmCash(inv), 'success');
        } else if (inv.status === 'PAID') {
            button('In / lưu PDF hóa đơn', async () => {
                const {data: receipt} = await api('/api/invoices/' + inv.id + '/receipt');
                document.getElementById('printCopy')?.remove();
                const copy = document.createElement('div'); copy.id = 'printCopy'; copy.style.display = 'none';
                copy.innerHTML = invoiceHTML(receipt);
                const paid = document.createElement('p');
                paid.textContent = receipt.payments.filter(p => p.status === 'SUCCESS').map(p => p.payment_method + ' · ' + (p.paid_at || '').replace('T', ' ')).join('; ');
                copy.append(paid); document.body.append(copy); window.print();
            }, 'success');
        }
    }

    async function confirmCash(inv) {
        let latest = inv, warnings = [];
        if (inv.payments.some(p => p.status === 'PENDING')) {
            try {
                const result = await api('/api/invoices/' + inv.id + '/reconcile', 'POST');
                latest = result.data; warnings = result.warnings || [];
            } catch (e) {
                if (authLost) throw e;
                warnings = [e.message];
            }
        }
        if (latest.status !== 'UNPAID') { await showInvoice(inv.id); return; }
        const stillPending = latest.payments.some(p => p.status === 'PENDING');
        const warning = stillPending ? 'VNPAY vẫn chưa rõ kết quả và có thể đã trừ tiền khách. Chỉ xác nhận nếu đã kiểm tra với khách và thực sự nhận đủ tiền mặt. Giao dịch VNPAY vẫn được giữ để phát hiện thu trùng.\n\n' : '';
        if (confirm(warning + warnings.join('\n') + '\nĐã nhận đủ ' + money(latest.total_amount) + ' tiền mặt cho hóa đơn #' + inv.id + '?')) {
            await pay(inv.id, 'CASH', stillPending);
        } else await showInvoice(inv.id);
    }

    async function pay(id, method, confirmPendingCash = false) {
        try {
            const result = await api('/api/invoices/' + id + '/payments', 'POST', {
                payment_method: method, confirm_pending_cash: confirmPendingCash
            });
            if (method === 'VNPAY') {
                if (!result.payment_url) throw new Error('Thiếu liên kết VNPAY. Hãy kiểm tra lại trạng thái hóa đơn.');
                location.assign(result.payment_url);
            } else { await showInvoice(id); await loadList(); }
        } catch (e) {
            // Request co the da duoc luu truoc khi mat mang: doc lai truoc khi cho phep thu lai.
            await showInvoice(id); throw e;
        }
    }

    async function mutate(action) {
        if (busy || authLost) return;
        busy = true; ++detailVersion; clearTimeout(timer); error('');
        detail.querySelectorAll('button').forEach(b => b.disabled = true);
        try { await action(); } catch (e) { error(e.message); }
        finally {
            busy = false;
            if (!authLost) detail.querySelectorAll('button').forEach(b => b.disabled = false);
        }
    }

    function switchTab(value, clear = true) {
        tab = value; page = 1;
        document.querySelectorAll('[data-invoice-tab]').forEach(b => b.classList.toggle('active', b.dataset.invoiceTab === value));
        if (clear) clearSelection();
    }
    document.querySelectorAll('[data-invoice-tab]').forEach(b => b.onclick = () => {
        if (busy || authLost) return; error(''); switchTab(b.dataset.invoiceTab); loadList();
    });
    document.getElementById('invoiceSearch').onsubmit = event => {
        event.preventDefault(); if (busy || authLost) return; page = 1; clearSelection(); error(''); loadList();
    };
    for (const [suffix, change] of [['Prev', -1], ['Next', 1]]) document.getElementById('invoice' + suffix).onclick = () => {
        if (busy || authLost) return; page += change; clearSelection(); error(''); loadList();
    };
    document.getElementById('invoiceReload').onclick = () => {
        if (busy || authLost) return; error(''); loadList(); if (selected) showInvoice(selected);
    };
    window.addEventListener('garage-auth-error', () => {
        authLost = true; ++listVersion; clearSelection(); list.replaceChildren();
        document.querySelectorAll('#paymentWorkspace button').forEach(b => b.disabled = true);
    });
    window.addEventListener('pagehide', () => clearTimeout(timer));
    window.addEventListener('pageshow', event => {
        if (event.persisted && !authLost) {
            loadList(); if (selected) showInvoice(selected);
        }
    });
    window.addEventListener('afterprint', () => document.getElementById('printCopy')?.remove());
    const params = new URLSearchParams(location.search);
    if (params.has('vnpay')) {
        Garage.message('paymentNotice', params.get('vnpay') === 'invalid'
            ? 'Kết quả chuyển về từ VNPAY không hợp lệ. Chọn hóa đơn để kiểm tra trạng thái đã được xác minh.'
            : 'Đã quay về từ VNPAY. Đang kiểm tra trạng thái thanh toán trong hệ thống.');
        if (params.get('vnpay') === 'returned') document.getElementById('paymentNotice').className = 'alert alert-info';
    }
    loadList();
    if (/^[1-9]\d*$/.test(params.get('invoice') || '')) showInvoice(Number(params.get('invoice')));
});
