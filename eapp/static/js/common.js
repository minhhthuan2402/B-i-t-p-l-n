'use strict';
window.Garage = {
    escape(value) {
        return String(value ?? '').replace(/[&<>"']/g, char => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        }[char]));
    },
    money(value) { return Number(value || 0).toLocaleString('vi-VN') + ' đ'; },
    async api(url, method = 'GET', body) {
        const headers = {Accept: 'application/json'};
        if (body !== undefined) headers['Content-Type'] = 'application/json';
        if (method !== 'GET') headers['X-CSRF-Token'] = document.querySelector('meta[name="csrf-token"]').content;
        let response;
        try {
            response = await fetch(url, {method, headers, credentials: 'same-origin', cache: 'no-store',
                body: body === undefined ? undefined : JSON.stringify(body)});
        } catch (_) { throw new Error('Không kết nối được máy chủ. Hãy kiểm tra mạng rồi tải lại dữ liệu trước khi thử lại thao tác.'); }
        if ([401, 403].includes(response.status) && url !== '/api/auth/login') {
            document.getElementById('sessionNotice')?.classList.remove('d-none');
            window.dispatchEvent(new Event('garage-auth-error'));
        }
        let data;
        try { data = await response.json(); }
        catch (_) { throw new Error('Máy chủ trả kết quả không hợp lệ (HTTP ' + response.status + '). Hãy tải lại dữ liệu.'); }
        if (!response.ok) {
            const error = new Error(data.error || 'Yêu cầu thất bại (HTTP ' + response.status + ').');
            error.status = response.status;
            throw error;
        }
        return data;
    },
    message(id, message, success = false) {
        const box = document.getElementById(id);
        if (!box) return;
        box.textContent = message || '';
        box.className = 'alert ' + (success ? 'alert-success' : 'alert-danger') + (message ? '' : ' d-none');
    },
    pager(prefix, page, length) {
        document.getElementById(prefix + 'Page').textContent = 'Trang ' + page;
        document.getElementById(prefix + 'Prev').disabled = page <= 1;
        document.getElementById(prefix + 'Next').disabled = length < 20;
    }
};
document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('apiLoginForm')?.addEventListener('submit', async event => {
        event.preventDefault();
        const button = event.target.querySelector('button');
        button.disabled = true;
        document.getElementById('loginError').textContent = '';
        try {
            const result = await Garage.api('/api/auth/login', 'POST', {
                username: event.target.username.value, password: event.target.password.value
            });
            const targetByRole = {
                ADMIN: '/regulations', CASHIER: '/invoices',
                RECEPTIONIST: '/repair-intake', TECHNICIAN: '/create-ticket'
            };
            const target = targetByRole[result.user.role] || '/';
            if (location.pathname === target) location.reload();
            else location.assign(target);
        } catch (error) { document.getElementById('loginError').textContent = error.message; }
        finally { button.disabled = false; }
    });
    document.getElementById('logoutButton')?.addEventListener('click', async event => {
        event.target.disabled = true;
        try { await Garage.api('/api/auth/logout', 'POST'); location.reload(); }
        catch (error) { document.getElementById('logoutError').textContent = error.message; event.target.disabled = false; }
    });
});
