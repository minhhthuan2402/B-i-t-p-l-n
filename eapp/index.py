
from flask import redirect, render_template, request, jsonify, session, flash
from flask_login import current_user, login_user, logout_user
from functools import wraps
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from eapp import app, db, dao, login, vnpay
import secrets
import hmac


@login.user_loader
def get_user(user_id):
    return dao.get_user_by_id(int(user_id))

# thiết lập phân quyền
def roles_required(*roles):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify(error='Can dang nhap.'), 401
            if current_user.status != 'ACTIVE' or current_user.role not in roles:
                return jsonify(error='Khong co quyen su dung chuc nang nay.'), 403
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                expected = session.get('csrf_token', '')
                if not expected or not hmac.compare_digest(expected.encode('utf-8'), request.headers.get('X-CSRF-Token', '').encode('utf-8')):
                    return jsonify(error='CSRF token khong hop le.'), 403
            return function(*args, **kwargs)
        return wrapper
    return decorator


cashier_required = roles_required('CASHIER')
admin_required = roles_required('ADMIN')
receptionist_required = roles_required('RECEPTIONIST')
technician_required = roles_required('TECHNICIAN')


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise dao.PaymentError('Can gui JSON object.')
    return data


def get_page():
    try:
        page = int(request.args.get('page', '1'))
    except ValueError:
        raise dao.PaymentError('page phai la so nguyen duong.')
    if page < 1:
        raise dao.PaymentError('page phai la so nguyen duong.')
    return page


@app.errorhandler(dao.PaymentError)
def payment_error(error):
    db.session.rollback()
    return jsonify(error=error.message), error.status


@app.errorhandler(SQLAlchemyError)
def database_error(error):
    db.session.rollback()
    app.logger.exception('Database operation failed')
    if request.path == '/api/payments/vnpay/ipn':
        return jsonify(RspCode='99', Message='Database error')
    if request.path.startswith('/api/admin/') and isinstance(error, IntegrityError):
        return jsonify(error='Du lieu trung lap hoac dang duoc tham chieu. Vui long kiem tra lai.'), 409
    if request.path.startswith(('/api/vehicle-intakes', '/api/repair-orders')) and isinstance(error, IntegrityError):
        return jsonify(error='Du lieu bi trung lap hoac thay doi dong thoi. Hay tai lai va thu lai.'), 409
    return jsonify(error='Khong the luu/lay du lieu. Vui long thu lai.'), 500


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = json_body()
    username = data.get('username')
    password = data.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        raise dao.PaymentError('Can username va password.')
    user = dao.authenticate(username, password)
    if not user:
        return jsonify(error='Sai tai khoan, mat khau hoac tai khoan bi khoa.'), 401
    if user.role not in ('RECEPTIONIST', 'TECHNICIAN', 'CASHIER', 'ADMIN'):
        return jsonify(error='Tai khoan khong co quyen su dung he thong.'), 403
    session.clear()
    login_user(user)
    session['csrf_token'] = secrets.token_hex(32)
    return jsonify(user={'id': user.id, 'full_name': user.full_name, 'role': user.role},
                   csrf_token=session['csrf_token'])


# Chuc nang 1: tiep nhan xe.
@app.route('/api/vehicle-intakes', methods=['GET', 'POST'])
@roles_required('RECEPTIONIST', 'TECHNICIAN', 'ADMIN')
def vehicle_intakes():
    if request.method == 'POST':
        intake = dao.create_vehicle_intake(json_body(), current_user.id)
        return jsonify(message='Tiep nhan xe thanh cong.',
                       ticket_code=intake.id,
                       data=dao.intake_to_dict(intake)), 201
    intakes = dao.load_vehicle_intakes(status=request.args.get('status'), page=get_page(),
                                       kw=request.args.get('kw'))
    return jsonify(data=[dao.intake_to_dict(intake) for intake in intakes])


@app.route('/api/vehicle-intakes/<int:intake_id>')
@roles_required('RECEPTIONIST', 'TECHNICIAN', 'ADMIN')
def vehicle_intake_detail(intake_id):
    return jsonify(data=dao.intake_to_dict(dao.get_vehicle_intake(intake_id)))


# Linh kien dang kinh doanh va so luong ton de ky thuat vien chon khi sua xe.
@app.route('/api/technician/parts')
@technician_required
def technician_parts():
    parts = dao.load_parts(kw=request.args.get('kw'),
                           category_id=request.args.get('category_id'),
                           active='true', page=get_page())
    return jsonify(data=[dao.part_to_dict(part) for part in parts])


# Chuc nang 2: ky thuat vien lap va hoan thanh phieu sua chua.
@app.route('/api/repair-orders', methods=['GET', 'POST'])
@technician_required
def technician_repair_orders():
    if request.method == 'POST':
        order = dao.create_repair_order(json_body(), current_user.id)
        return jsonify(message='Lap phieu sua chua thanh cong.',
                       data=dao.repair_order_to_dict(order)), 201
    orders = dao.load_technician_repair_orders(current_user.id,
                                               status=request.args.get('status'), page=get_page())
    return jsonify(data=[dao.repair_order_to_dict(order) for order in orders])


@app.route('/api/repair-orders/<int:order_id>', methods=['GET', 'PATCH'])
@technician_required
def technician_repair_order_detail(order_id):
    if request.method == 'PATCH':
        body = json_body()
        dao.check_fields(body, ('status',), ('status',))
        if body['status'] != 'COMPLETED':
            raise dao.PaymentError('Chi ho tro chuyen trang thai sang COMPLETED.')
        order = dao.complete_repair_order(order_id, current_user.id)
    else:
        order = dao.get_technician_repair_order(order_id, current_user.id)
    return jsonify(data=dao.repair_order_to_dict(order))


@app.route('/api/auth/logout', methods=['POST'])
@roles_required('CASHIER', 'ADMIN', 'RECEPTIONIST', 'TECHNICIAN')
def api_logout():
    logout_user()
    session.clear()
    return jsonify(message='Da dang xuat.')


@app.route('/api/repair-orders/payable')
@cashier_required
def payable_repair_orders():
    orders = dao.load_repair_orders(page=get_page(), kw=request.args.get('kw'))
    return jsonify(data=[{'id': order.id, 'status': order.status,
                          'license_plate': order.intake.vehicle.license_plate,
                          'customer_name': order.intake.vehicle.customer.full_name}
                         for order in orders])

#Tạo hóa đơn từ phiếu sửa chữa
@app.route('/api/invoices', methods=['POST'])
@cashier_required
def create_invoice():
    repair_order_id = json_body().get('repair_order_id')
    if type(repair_order_id) is not int or repair_order_id <= 0:
        raise dao.PaymentError('repair_order_id phai la so nguyen duong.')
    invoice, created = dao.create_invoice(repair_order_id, current_user.id)
    return jsonify(data=dao.invoice_to_dict(invoice)), 201 if created else 200

#Lấy danh sách hóa đơn
@app.route('/api/invoices')
@cashier_required
def load_invoices():
    invoices = dao.load_invoices(status=request.args.get('status'), page=get_page(), kw=request.args.get('kw'))
    return jsonify(data=[dao.invoice_to_dict(invoice) for invoice in invoices])

#Xem chi tiết hóa đơn
@app.route('/api/invoices/<int:invoice_id>')
@cashier_required
def invoice_detail(invoice_id):
    return jsonify(data=dao.invoice_to_dict(dao.get_invoice(invoice_id)))

#Tạo giao dịch thanh toán cho hóa đơn
@app.route('/api/invoices/<int:invoice_id>/payments', methods=['POST'])
@cashier_required
def pay_invoice(invoice_id):
    body = json_body()
    method = body.get('payment_method')
    if method not in ('CASH', 'VNPAY'):
        raise dao.PaymentError('payment_method phai la CASH hoac VNPAY.')
    confirm_cash = body.get('confirm_pending_cash', False)
    if type(confirm_cash) is not bool or (confirm_cash and method != 'CASH'):
        raise dao.PaymentError('confirm_pending_cash phải là boolean và chỉ dùng cho tiền mặt.')
    payment, payment_url = dao.create_payment(invoice_id, method, request.remote_addr or '127.0.0.1', confirm_cash)
    return jsonify(data=dao.payment_to_dict(payment), payment_url=payment_url), 201


@app.route('/api/invoices/<int:invoice_id>/reconcile', methods=['POST'])
@cashier_required
def reconcile_invoice(invoice_id):
    invoice, warnings = dao.reconcile_invoice(invoice_id, request.remote_addr or '127.0.0.1')
    return jsonify(data=dao.invoice_to_dict(invoice), warnings=warnings)

#Xem biên lai thanh toán
@app.route('/api/invoices/<int:invoice_id>/payment-link')
@cashier_required
def pending_payment_link(invoice_id):
    return jsonify(payment_url=dao.get_pending_payment_url(invoice_id, request.remote_addr or '127.0.0.1'))


@app.route('/api/invoices/<int:invoice_id>/receipt')
@cashier_required
def invoice_receipt(invoice_id):
    invoice = dao.get_invoice(invoice_id)
    if invoice.status != 'PAID':
        raise dao.PaymentError('Chi xuat hoa don da thanh toan.', 409)
    return jsonify(data=dao.invoice_to_dict(invoice))

#Xử lý IPN từ VNPAY
@app.route('/api/payments/vnpay/ipn')
def vnpay_ipn():
    if any(len(request.args.getlist(key)) != 1 for key in request.args):
        return jsonify(RspCode='97', Message='Duplicate parameter')
    return jsonify(dao.process_vnpay_ipn(request.args.to_dict()))

#Xử lý Return URL từ VNPAY
@app.route('/api/payments/vnpay/return')
def vnpay_return():
    data = request.args.to_dict()
    if any(len(request.args.getlist(key)) != 1 for key in request.args) or not vnpay.verify_signature(data) or data.get('vnp_TmnCode') != app.config['VNPAY_TMN_CODE']:
        return redirect('/invoices?vnpay=invalid')
    # Chi IPN duoc cap nhat PAID. Trang hoa don doc lai trang thai tu database.
    try:
        invoice_id = dao.get_return_invoice(data)
    except dao.ApiError:
        return redirect('/invoices?vnpay=invalid')
    return redirect('/invoices?invoice=' + str(invoice_id) + '&vnpay=returned')


# quản lý linh kiện cho Admin.
@app.route('/api/admin/part-categories', methods=['GET', 'POST'])
@admin_required
def admin_part_categories():
    if request.method == 'POST':
        category = dao.save_part_category(json_body())
        return jsonify(data=dao.category_to_dict(category)), 201
    categories = dao.load_part_categories(kw=request.args.get('kw'),
                                          status=request.args.get('status'), page=get_page())
    return jsonify(data=[dao.category_to_dict(c) for c in categories])


@app.route('/api/admin/part-categories/<int:category_id>', methods=['GET', 'PATCH', 'DELETE'])
@admin_required
def admin_part_category(category_id):
    if request.method == 'PATCH':
        category = dao.save_part_category(json_body(), category_id)
    elif request.method == 'DELETE':
        category = dao.save_part_category({'status': 'INACTIVE'}, category_id)
    else:
        category = dao.get_part_category(category_id)
    return jsonify(data=dao.category_to_dict(category))


@app.route('/api/admin/parts', methods=['GET', 'POST'])
@admin_required
def admin_parts():
    if request.method == 'POST':
        part = dao.save_part(json_body())
        return jsonify(data=dao.part_to_dict(part)), 201
    parts = dao.load_parts(kw=request.args.get('kw'), category_id=request.args.get('category_id'),
                           active=request.args.get('is_active'), page=get_page())
    return jsonify(data=[dao.part_to_dict(p) for p in parts])


@app.route('/api/admin/parts/<int:part_id>', methods=['GET', 'PATCH', 'DELETE'])
@admin_required
def admin_part(part_id):
    if request.method == 'PATCH':
        part = dao.save_part(json_body(), part_id)
    elif request.method == 'DELETE':
        part = dao.save_part({'is_active': False}, part_id)
    else:
        part = dao.get_part(part_id)
    return jsonify(data=dao.part_to_dict(part))

#quản lý quy định cho Admin.
@app.route('/api/admin/regulations', methods=['GET', 'POST', 'PATCH'])
@admin_required
def admin_regulations():
    if request.method == 'GET':
        regulation = dao.get_current_regulation()
    else:
        regulation = dao.save_regulation(json_body(), current_user.id, create=request.method == 'POST')
    return jsonify(data=dao.regulation_to_dict(regulation)), 201 if request.method == 'POST' else 200


@app.route('/api/admin/regulations/history')
@admin_required
def admin_regulation_history():
    history = dao.load_regulation_history(page=get_page())
    return jsonify(data=[{'id': h.id, 'regulation_id': h.regulation_id,
                          'user_id': h.user_id, 'field_name': h.field_name,
                          'old_value': h.old_value, 'new_value': h.new_value,
                          'changed_at': h.changed_at.isoformat()} for h in history])


@app.route('/api/admin/regulations/intake-capacity')
@admin_required
def admin_intake_capacity():
    return jsonify(data=dao.get_intake_capacity(request.args.get('date')))


@app.route('/')
def index():
    if not current_user.is_authenticated:
        return redirect('/login')

    kw = request.args.get('kw')
    show_all = request.args.get('all')
    limit = None if kw or show_all else 6

    return render_template('index.html',
                           intakes=dao.load_intakes(kw=kw, limit=limit),
                           waiting_repair=dao.count_waiting_repair(),
                           waiting_payment=dao.count_waiting_payment(),
                           monthly_revenue=dao.monthly_revenue(),
                           kw=kw,
                           show_all=show_all)


@app.route('/login')
def login_view():
    if current_user.is_authenticated:
        return redirect('/')
    return render_template('login.html')


@app.route('/login', methods=['post'])
def login_process():
    username = request.form.get('username')
    password = request.form.get('password')

    user = dao.authenticate(username, password)
    if user:
        login_user(user=user)
        session['csrf_token'] = secrets.token_hex(32)
        return redirect('/')

    flash('Thông tin đăng nhập không hợp lệ! Vui lòng kiểm tra lại', 'danger')
    return redirect('/login')


@app.route('/logout')
def logout_process():
    logout_user()
    session.clear()
    return redirect('/login')

@app.route('/repair-intake')
def repair_intake():
    if not current_user.is_authenticated or current_user.role != 'RECEPTIONIST':
        return redirect('/')
    return render_template('repair-intake.html')

@app.route('/create-ticket')
def create_ticket():
    if not current_user.is_authenticated or current_user.role != 'TECHNICIAN':
        return redirect('/')
    return render_template('create-ticket.html')

@app.route('/invoices')
def invoices_view():
    if not current_user.is_authenticated or current_user.role != 'CASHIER':
        return redirect('/')
    return render_template('invoices.html')


@app.route('/regulations')
def regulations():
    if not current_user.is_authenticated or current_user.role != 'ADMIN':
        return redirect('/')
    return render_template('regulations.html')


@app.route('/reports')
def reports():
    current = dao.now()
    tab = request.args.get('tab', 'revenue')
    mode = request.args.get('mode', 'month')
    year = request.args.get('year', current.year, type=int)
    month = request.args.get('month', current.month, type=int)
    day = request.args.get('day', current.day, type=int)
    day_filter = day if mode == 'day' else None

    invoices = []
    if tab == 'vehicles':
        if mode == 'day':
            stats = dao.count_vehicles_by_day(year, month, day)
        else:
            stats = dao.count_vehicles_by_month(year, month)
    elif tab == 'issues':
        stats = dao.common_issues_stats(year, month, day_filter)
    else:
        stats = dao.revenue_stats(year, month, day_filter)
        invoices = dao.load_paid_invoices(year, month, day_filter)

    return render_template('reports.html', tab=tab, stats=stats, invoices=invoices,
                           mode=mode, year=year, month=month, day=day)
@app.route('/api/reports/revenue')
@admin_required
def api_report_revenue():
    current = dao.now()
    mode = request.args.get('mode', 'month')
    year = request.args.get('year', current.year, type=int)
    month = request.args.get('month', current.month, type=int)
    day = request.args.get('day', current.day, type=int) if mode == 'day' else None

    chart = dao.revenue_stats(year, month, day)
    invoices = dao.load_paid_invoices(year, month, day)

    return jsonify(
        chart=[{'label': 'Ngày ' + str(r[0]), 'value': float(r[1])} for r in chart],
        invoices=[dao.invoice_to_dict(inv) for inv in invoices]
    )


@app.route('/api/reports/vehicle-types')
@admin_required
def api_report_vehicle_types():
    current = dao.now()
    mode = request.args.get('mode', 'month')
    year = request.args.get('year', current.year, type=int)
    month = request.args.get('month', current.month, type=int)
    day = request.args.get('day', current.day, type=int)

    if mode == 'day':
        rows = dao.count_vehicles_by_day(year, month, day)
    else:
        rows = dao.count_vehicles_by_month(year, month)

    return jsonify(data=[{'label': r[0], 'value': r[1]} for r in rows])


@app.route('/api/reports/common-issues')
@admin_required
def api_report_common_issues():
    current = dao.now()
    mode = request.args.get('mode', 'month')
    year = request.args.get('year', current.year, type=int)
    month = request.args.get('month', current.month, type=int)
    day = request.args.get('day', current.day, type=int) if mode == 'day' else None

    rows = dao.common_issues_stats(year, month, day)
    return jsonify(data=[{'label': r[0], 'value': r[1]} for r in rows])

@app.context_processor
def common_responses():
    try:
        reg = dao.get_current_regulation()
        cap = dao.get_intake_capacity()
        return {
            'today_count': cap['received_count'],
            'max_vehicles': reg.max_vehicles_per_day,
            'vat_rate': reg.vat_rate
        }
    except dao.ApiError:
        return {}

if __name__ == '__main__':
    with app.app_context():
        app.run(debug=True)
