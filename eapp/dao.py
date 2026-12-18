from datetime import datetime, date, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from uuid import uuid4
from werkzeug.security import check_password_hash
from eapp import app, db, vnpay
from eapp.models import (User, RepairOrder, Regulation, Invoice, Payment,
                         PartCategory, Part, RegulationChangeHistory, VehicleIntake,
                         RepairOrderItem, RepairPartUsage)
from sqlalchemy import func, extract, or_
from eapp.models import (User, RepairOrder, Regulation, Invoice, Payment,
                         PartCategory, Part, RegulationChangeHistory, VehicleIntake, Vehicle, Customer)

class ApiError(Exception):
    def __init__(self, message, status=400):
        self.message = message
        self.status = status


# Giu ten loi cu cho cac API thanh toan.
PaymentError = ApiError


def now():
    # Database luu thoi gian Viet Nam
    return datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)


def get_user_by_id(user_id):
    return db.session.get(User, user_id)


def authenticate(username, password):
    user = User.query.filter(User.username == username.strip(), User.status == 'ACTIVE').first()
    if user and check_password_hash(user.password_hash, password):
        return user

# DTO ROLE THU NGAN

def load_repair_orders(page=1, kw=None):
    query = RepairOrder.query.filter(RepairOrder.status == 'COMPLETED',
                                    ~RepairOrder.invoice.has())
    if kw:
        query = query.join(VehicleIntake).join(Vehicle).join(Customer).filter(or_(
            Vehicle.license_plate.contains(kw.strip()), Customer.full_name.contains(kw.strip()),
            Customer.phone_number.contains(kw.strip())))
    return query.order_by(RepairOrder.id.desc()).offset((page - 1) * 20).limit(20).all()


# API cho tiep nhan xe va lap phieu sua chua.
def intake_to_dict(intake):
    vehicle = intake.vehicle
    customer = vehicle.customer
    return {
        'id': intake.id, 'received_at': intake.received_at.isoformat(),
        'description': intake.description, 'status': intake.status,
        'receptionist_id': intake.receptionist_id,
        'customer': {'id': customer.id, 'full_name': customer.full_name,
                     'phone_number': customer.phone_number, 'address': customer.address},
        'vehicle': {'id': vehicle.id, 'license_plate': vehicle.license_plate,
                    'vehicle_type': vehicle.vehicle_type, 'brand': vehicle.brand}
    }


def load_vehicle_intakes(status=None, page=1, kw=None):
    query = VehicleIntake.query.join(Vehicle).join(Customer)
    if status:
        if status not in ('RECEIVED', 'IN_REPAIR', 'REPAIRED', 'DELIVERED', 'CANCELLED'):
            raise ApiError('Trang thai phieu tiep nhan khong hop le.')
        query = query.filter(VehicleIntake.status == status)
    if kw:
        term = kw.strip()
        query = query.filter(or_(Vehicle.license_plate.contains(term),
                                 Customer.full_name.contains(term),
                                 Customer.phone_number.contains(term)))
    return query.order_by(VehicleIntake.id.desc()).offset((page - 1) * 20).limit(20).all()


def get_vehicle_intake(intake_id):
    intake = db.session.get(VehicleIntake, intake_id)
    if not intake:
        raise ApiError('Khong tim thay phieu tiep nhan.', 404)
    return intake


def create_vehicle_intake(data, receptionist_id):
    fields = ('customer_name', 'phone_number', 'address', 'license_plate',
              'vehicle_type', 'brand', 'description')
    check_fields(data, fields, ('customer_name', 'license_plate', 'vehicle_type', 'description'))
    customer_name = text_value(data['customer_name'], 'customer_name', 120)
    phone = text_value(data.get('phone_number'), 'phone_number', 20, optional=True)
    address = text_value(data.get('address'), 'address', 255, optional=True)
    plate = text_value(data['license_plate'], 'license_plate', 20).upper()
    vehicle_type = data['vehicle_type']
    if vehicle_type not in ('CAR', 'MOTORBIKE'):
        raise ApiError('vehicle_type phai la CAR hoac MOTORBIKE.')
    brand = text_value(data.get('brand'), 'brand', 80, optional=True)
    description = text_value(data['description'], 'description', 2000)

    regulation = get_current_regulation(lock=True)
    received_at = now()
    day_start = datetime.combine(received_at.date(), time.min)
    received_count = VehicleIntake.query.filter(
        VehicleIntake.received_at >= day_start,
        VehicleIntake.received_at < day_start + timedelta(days=1),
        VehicleIntake.status != 'CANCELLED').count()
    if received_count >= regulation.max_vehicles_per_day:
        raise ApiError('Da dat gioi han tiep nhan xe trong ngay.', 409)

    vehicle = Vehicle.query.filter(Vehicle.license_plate == plate).with_for_update().first()
    if vehicle:
        customer = vehicle.customer
        if phone and customer.phone_number and phone != customer.phone_number:
            raise ApiError('Bien so xe da gan voi mot khach hang co so dien thoai khac.', 409)
        customer.full_name = customer_name
        if phone:
            customer.phone_number = phone
        if address:
            customer.address = address
        vehicle.vehicle_type = vehicle_type
        vehicle.brand = brand
    else:
        customer = Customer.query.filter(Customer.phone_number == phone).first() if phone else None
        if not customer:
            customer = Customer(full_name=customer_name, phone_number=phone, address=address)
            db.session.add(customer)
            db.session.flush()
        vehicle = Vehicle(customer_id=customer.id, license_plate=plate,
                          vehicle_type=vehicle_type, brand=brand)
        db.session.add(vehicle)
        db.session.flush()

    intake = VehicleIntake(vehicle_id=vehicle.id, receptionist_id=receptionist_id,
                           received_at=received_at, description=description, status='RECEIVED')
    db.session.add(intake)
    db.session.commit()
    return intake


def repair_order_to_dict(order):
    return {
        'id': order.id, 'intake_id': order.intake_id,
        'technician_id': order.technician_id, 'created_at': order.created_at.isoformat(),
        'status': order.status, 'total_cost': str(order.total_cost),
        'intake': intake_to_dict(order.intake),
        'items': [{
            'id': item.id, 'service_name': item.service_name, 'price': str(item.price),
            'quantity': item.quantity, 'notes': item.notes,
            'labor_total': str(item.price * item.quantity),
            'parts': [{'part_id': usage.part_id, 'name': usage.part.name,
                       'quantity': usage.quantity, 'price': str(usage.price),
                       'total': str(usage.price * usage.quantity)} for usage in item.part_usages]
        } for item in order.items]
    }


def create_repair_order(data, technician_id):
    check_fields(data, ('intake_id', 'items'), ('intake_id', 'items'))
    intake_id = integer_value(data['intake_id'], 'intake_id', 1)
    items_data = data['items']
    if not isinstance(items_data, list) or not items_data or len(items_data) > 100:
        raise ApiError('items phai la danh sach tu 1 den 100 hang muc.')
    intake = VehicleIntake.query.filter(VehicleIntake.id == intake_id).with_for_update().first()
    if not intake:
        raise ApiError('Khong tim thay phieu tiep nhan.', 404)
    if intake.status != 'RECEIVED' or RepairOrder.query.filter_by(intake_id=intake_id).first():
        raise ApiError('Xe khong o trang thai cho sua chua hoac da co phieu sua.', 409)

    order = RepairOrder(intake_id=intake.id, technician_id=technician_id,
                        created_at=now(), status='IN_PROGRESS', total_cost=Decimal('0'))
    db.session.add(order)
    db.session.flush()
    total = Decimal('0')
    for row in items_data:
        if not isinstance(row, dict):
            raise ApiError('Moi hang muc phai la JSON object.')
        check_fields(row, ('service_name', 'price', 'quantity', 'notes', 'parts'),
                     ('service_name', 'price', 'quantity'))
        name = text_value(row['service_name'], 'service_name', 200)
        price = decimal_value(row['price'], 'price', '9999999999999.99')
        quantity = integer_value(row['quantity'], 'quantity', 1)
        notes = text_value(row.get('notes'), 'notes', 255, optional=True)
        parts_data = row.get('parts', [])
        if not isinstance(parts_data, list) or len(parts_data) > 100:
            raise ApiError('parts phai la danh sach toi da 100 linh kien.')
        item = RepairOrderItem(repair_order_id=order.id, service_name=name,
                               price=price, quantity=quantity, notes=notes)
        db.session.add(item)
        db.session.flush()
        total += price * quantity
        seen_parts = set()
        for part_row in parts_data:
            if not isinstance(part_row, dict):
                raise ApiError('Moi linh kien phai la JSON object.')
            check_fields(part_row, ('part_id', 'quantity'), ('part_id', 'quantity'))
            part_id = integer_value(part_row['part_id'], 'part_id', 1)
            part_quantity = integer_value(part_row['quantity'], 'part quantity', 1)
            if part_id in seen_parts:
                raise ApiError('Khong duoc lap lai part_id trong cung mot hang muc.')
            seen_parts.add(part_id)
            part = Part.query.filter(Part.id == part_id).with_for_update().first()
            if not part or not part.is_active:
                raise ApiError('Linh kien khong ton tai hoac da ngung kinh doanh.', 404)
            if part.stock_quantity < part_quantity:
                raise ApiError('Khong du ton kho cho linh kien: ' + part.name, 409)
            part.stock_quantity -= part_quantity
            db.session.add(RepairPartUsage(repair_order_item_id=item.id, part_id=part.id,
                                           quantity=part_quantity, price=part.price))
            total += part.price * part_quantity

    order.total_cost = total
    intake.status = 'IN_REPAIR'
    db.session.commit()
    return order


def load_technician_repair_orders(technician_id, status=None, page=1):
    query = RepairOrder.query.filter(RepairOrder.technician_id == technician_id)
    if status:
        if status not in ('IN_PROGRESS', 'COMPLETED', 'CANCELLED'):
            raise ApiError('Trang thai phieu sua chua khong hop le.')
        query = query.filter(RepairOrder.status == status)
    return query.order_by(RepairOrder.id.desc()).offset((page - 1) * 20).limit(20).all()


def get_technician_repair_order(order_id, technician_id):
    order = RepairOrder.query.filter_by(id=order_id, technician_id=technician_id).first()
    if not order:
        raise ApiError('Khong tim thay phieu sua chua.', 404)
    return order


def complete_repair_order(order_id, technician_id):
    order = get_technician_repair_order(order_id, technician_id)
    if order.status != 'IN_PROGRESS':
        raise ApiError('Chi co the hoan thanh phieu dang sua.', 409)
    if not order.items:
        raise ApiError('Phieu sua chua chua co hang muc.', 409)
    order.status = 'COMPLETED'
    order.intake.status = 'REPAIRED'
    db.session.commit()
    return order


def get_invoice(invoice_id, lock=False):
    query = Invoice.query.filter(Invoice.id == invoice_id)
    if lock:
        query = query.populate_existing().with_for_update()
    invoice = query.first()
    if not invoice:
        raise PaymentError('Khong tim thay hoa don.', 404)
    return invoice


def create_invoice(repair_order_id, cashier_id):
    order = RepairOrder.query.filter(RepairOrder.id == repair_order_id).with_for_update().first()
    if not order:
        raise PaymentError('Khong tim thay phieu sua chua.', 404)
    invoice = Invoice.query.filter(Invoice.repair_order_id == order.id).with_for_update().first()
    if invoice:
        return invoice, False
    if order.status != 'COMPLETED':
        raise PaymentError('Chi lap hoa don cho phieu da hoan thanh.', 409)
    if not order.items:
        raise PaymentError('Phieu sua chua chua co hang muc.', 409)
    regulation = get_current_regulation()

    labor = Decimal('0')
    parts = Decimal('0')
    for item in order.items:
        if item.price < 0 or item.quantity <= 0:
            raise PaymentError('Hang muc sua chua khong hop le.', 409)
        labor += item.price * item.quantity
        for usage in item.part_usages:
            if usage.price < 0 or usage.quantity <= 0:
                raise PaymentError('Chi tiet linh kien khong hop le.', 409)
            # So luong linh kien la tong so dung cho hang muc, khong nhan lai item.quantity.
            parts += usage.price * usage.quantity
    vat = ((labor + parts) * regulation.vat_rate / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    total = labor + parts + vat
    if total <= 0 or total > Decimal('9999999999999.99'):
        raise PaymentError('Tong tien hoa don khong hop le.', 409)
    invoice = Invoice(repair_order_id=order.id, cashier_id=cashier_id,
                      issued_at=now(), labor_cost=labor, parts_cost=parts,
                      vat_rate=regulation.vat_rate, vat_amount=vat,
                      total_amount=total, status='UNPAID')
    db.session.add(invoice)
    db.session.commit()
    return invoice, True


def load_invoices(status=None, page=1, kw=None):
    query = Invoice.query
    if status:
        if status not in ('UNPAID', 'PAID', 'CANCELLED'):
            raise PaymentError('Trang thai hoa don khong hop le.')
        query = query.filter(Invoice.status == status)
    if kw:
        query = query.join(RepairOrder).join(VehicleIntake).join(Vehicle).join(Customer).filter(or_(
            Vehicle.license_plate.contains(kw.strip()), Customer.full_name.contains(kw.strip()),
            Customer.phone_number.contains(kw.strip())))
    return query.order_by(Invoice.id.desc()).offset((page - 1) * 20).limit(20).all()


def get_pending_payment_url(invoice_id, ip_address):
    invoice = get_invoice(invoice_id)
    payment = Payment.query.filter_by(invoice_id=invoice_id, payment_method='VNPAY', status='PENDING').first()
    if invoice.status != 'UNPAID' or not payment:
        raise ApiError('Khong co giao dich VNPAY dang cho.', 409)
    if not payment.expires_at or payment.expires_at <= now():
        raise ApiError('Lien ket da het han. Can cho xac minh/doi soat truoc khi thu tien lai.', 409)
    if not vnpay.check_config():
        raise ApiError('Chua cau hinh VNPAY.', 503)
    return vnpay.create_payment_url(payment, ip_address)


def get_return_invoice(data):
    payment = Payment.query.filter_by(transaction_reference=data.get('vnp_TxnRef'), payment_method='VNPAY').first()
    if not payment or data.get('vnp_Amount') != str(int(payment.amount * 100)):
        raise ApiError('Khong tim thay giao dich hop le.', 400)
    return payment.invoice_id


def create_payment(invoice_id, method, ip_address, confirm_pending_cash=False):
    invoice = get_invoice(invoice_id, lock=True)
    if invoice.status != 'UNPAID':
        raise PaymentError('Hoa don da thanh toan hoac da huy.', 409)
    payments = Payment.query.filter(Payment.invoice_id == invoice.id,
                                    Payment.status.in_(('PENDING', 'SUCCESS'))).with_for_update().all()
    if any(p.status == 'SUCCESS' for p in payments):
        raise PaymentError('Hóa đơn đã có giao dịch thành công.', 409)
    if payments and not (method == 'CASH' and confirm_pending_cash is True):
        raise PaymentError('VNPAY đang chờ xác minh. Cần xác nhận riêng đã nhận tiền mặt và kiểm tra nguy cơ thu trùng.', 409)
    if method == 'VNPAY' and not vnpay.check_config():
        raise PaymentError('Chua cau hinh VNPAY.', 503)
    if method == 'VNPAY' and (invoice.total_amount != invoice.total_amount.to_integral_value()
                              or invoice.total_amount * 100 >= 10 ** 12):
        raise PaymentError('So tien VNPAY phai nguyen VND va nam trong gioi han 12 chu so sau khi nhan 100.')

    created_at = now()
    payment = Payment(invoice_id=invoice.id, amount=invoice.total_amount,
                      payment_method=method, transaction_reference=uuid4().hex,
                      created_at=created_at, status='PENDING')
    payment_url = None
    if method == 'CASH':
        payment.status = 'SUCCESS'
        payment.paid_at = created_at
        invoice.status = 'PAID'
    else:
        payment.expires_at = created_at + timedelta(minutes=15)
        payment_url = vnpay.create_payment_url(payment, ip_address)
    db.session.add(payment)
    db.session.commit()
    return payment, payment_url


def process_vnpay_ipn(data):
    if not vnpay.verify_signature(data) or data.get('vnp_TmnCode') != app.config['VNPAY_TMN_CODE']:
        return {'RspCode': '97', 'Message': 'Invalid signature or merchant'}
    return apply_vnpay_result(data)


def apply_vnpay_result(data, queried=False):
    # Chi duoc goi sau khi xac minh chu ky IPN hoac phan hoi querydr.
    reference = data.get('vnp_TxnRef')
    payment = Payment.query.filter(Payment.transaction_reference == reference,
                                   Payment.payment_method == 'VNPAY').first()
    if not payment:
        return {'RspCode': '01', 'Message': 'Order not found'}
    # Cung thu tu khoa voi API tao thanh toan: hoa don truoc, giao dich sau.
    invoice = get_invoice(payment.invoice_id, lock=True)
    payment = Payment.query.filter(Payment.id == payment.id).populate_existing().with_for_update().one()
    amount = data.get('vnp_Amount', '')
    if not amount.isascii() or not amount.isdigit() or len(amount) > 12 or int(amount) != int(payment.amount * 100):
        return {'RspCode': '04', 'Message': 'Invalid amount'}
    if payment.status != 'PENDING':
        return {'RspCode': '02', 'Message': 'Order already confirmed'}
    response_code = data.get('vnp_ResponseCode', '')
    transaction_status = data.get('vnp_TransactionStatus', '')
    if len(response_code) != 2 or not response_code.isdigit() or len(transaction_status) != 2 or not transaction_status.isdigit():
        return {'RspCode': '99', 'Message': 'Invalid transaction result'}

    if response_code == '00' and transaction_status == '00':
        transaction_id = data.get('vnp_TransactionNo', '')
        if not transaction_id.isascii() or not transaction_id.isdigit() or len(transaction_id) > 15 or int(transaction_id) == 0:
            return {'RspCode': '99', 'Message': 'Invalid transaction number'}
        try:
            paid_at = datetime.strptime(data.get('vnp_PayDate', ''), '%Y%m%d%H%M%S')
        except ValueError:
            return {'RspCode': '99', 'Message': 'Invalid payment date'}
        payment.vnpay_transaction_id = transaction_id
        payment.paid_at = paid_at
        payment.status = 'SUCCESS'
        if invoice.status == 'UNPAID':
            invoice.status = 'PAID'
        # Hoa don da thu CASH van ghi nhan VNPAY den muon de phat hien thu trung.
    elif transaction_status == '02' and (queried or response_code in ('09', '10', '11', '12', '13', '24', '51', '65', '75', '79', '99')):
        payment.status = 'CANCELLED' if response_code == '24' else 'FAILED'
    # Ket qua chua ro/bi nghi ngo giu PENDING de doi soat, khong thu tien lan hai.
    payment.response_code = response_code
    payment.bank_code = data.get('vnp_BankCode', '')[:30] or None
    db.session.commit()
    return {'RspCode': '00', 'Message': 'Confirm Success'}


def reconcile_invoice(invoice_id, ip_address):
    get_invoice(invoice_id)
    pending = Payment.query.filter_by(invoice_id=invoice_id, payment_method='VNPAY', status='PENDING').all()
    references = [(p.transaction_reference, p.created_at) for p in pending]
    # Khong giu khoa/transaction DB trong khi cho HTTP; IPN co the den cung luc.
    db.session.rollback()
    messages = []
    for reference, created_at in references:
        try:
            result = vnpay.query_transaction(reference, created_at, ip_address, now())
            applied = apply_vnpay_result(result, queried=True)
            if applied['RspCode'] not in ('00', '02'):
                db.session.rollback()
                messages.append('Kết quả VNPAY không khớp dữ liệu giao dịch: ' + applied['Message'])
        except vnpay.QueryError as error:
            messages.append(str(error))
    db.session.expire_all()
    return get_invoice(invoice_id), messages


def payment_to_dict(payment):
    return {
        'id': payment.id, 'invoice_id': payment.invoice_id,
        'transaction_reference': payment.transaction_reference,
        'payment_method': payment.payment_method, 'amount': str(payment.amount),
        'status': payment.status,
        'paid_at': payment.paid_at.isoformat() if payment.paid_at else None,
        'expires_at': payment.expires_at.isoformat() if payment.expires_at else None,
        'vnpay_transaction_id': payment.vnpay_transaction_id,
        'response_code': payment.response_code
    }


def invoice_to_dict(invoice):
    vehicle = invoice.repair_order.intake.vehicle
    received = sum((p.amount for p in invoice.payments if p.status == 'SUCCESS'), Decimal('0'))
    return {
        'id': invoice.id, 'repair_order_id': invoice.repair_order_id,
        'cashier_id': invoice.cashier_id, 'status': invoice.status,
        'issued_at': invoice.issued_at.isoformat(), 'currency': 'VND',
        'customer_name': vehicle.customer.full_name, 'license_plate': vehicle.license_plate,
        'labor_cost': str(invoice.labor_cost), 'parts_cost': str(invoice.parts_cost),
        'vat_rate': str(invoice.vat_rate), 'vat_amount': str(invoice.vat_amount),
        'total_amount': str(invoice.total_amount),
        'received_amount': str(received),
        'overpaid_amount': str(max(Decimal('0'), received - invoice.total_amount)),
        'needs_reconciliation': any(p.status == 'PENDING' for p in invoice.payments) or received > invoice.total_amount,
        'items': [{'id': item.id, 'service_name': item.service_name,
                   'price': str(item.price), 'quantity': item.quantity,
                   'labor_amount': str(item.price * item.quantity),
                   'parts': [{'part_id': usage.part_id, 'name': usage.part.name,
                              'price': str(usage.price), 'quantity': usage.quantity,
                              'amount': str(usage.price * usage.quantity)}
                             for usage in item.part_usages]}
                  for item in invoice.repair_order.items],
        'payments': [payment_to_dict(p) for p in sorted(invoice.payments, key=lambda p: p.id)]
    }

# DTO ROLE ADMIN

def check_fields(data, allowed, required=()):
    if not data or set(data) - set(allowed):
        raise ApiError('Du lieu rong hoac co truong khong duoc ho tro.')
    if any(field not in data for field in required):
        raise ApiError('Thieu truong bat buoc: ' + ', '.join(required))


def text_value(value, field, limit, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or len(value.strip()) > limit or (not optional and not value.strip()):
        raise ApiError(field + ' khong hop le.')
    return value.strip()


def integer_value(value, field, minimum=0):
    if type(value) is not int or not minimum <= value <= 2147483647:
        raise ApiError(field + ' phai la so nguyen tu ' + str(minimum) + ' den 2147483647.')
    return value


def decimal_value(value, field, maximum):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ApiError(field + ' phai la so.')
    try:
        result = Decimal(str(value))
        if not result.is_finite() or not 0 <= result <= Decimal(maximum):
            raise InvalidOperation
        rounded = result.quantize(Decimal('0.01'))
        if result != rounded:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise ApiError(field + ' phai tu 0 den ' + maximum + ', toi da 2 chu so thap phan.')
    return rounded


def get_part_category(category_id, lock=False):
    query = PartCategory.query.filter(PartCategory.id == category_id)
    if lock:
        query = query.populate_existing().with_for_update()
    category = query.first()
    if not category:
        raise ApiError('Khong tim thay danh muc linh kien.', 404)
    return category


def load_part_categories(kw=None, status=None, page=1):
    query = PartCategory.query
    if kw:
        query = query.filter(PartCategory.name.contains(kw.strip()))
    if status is not None:
        if status not in ('ACTIVE', 'INACTIVE'):
            raise ApiError('status phai la ACTIVE hoac INACTIVE.')
        query = query.filter(PartCategory.status == status)
    return query.order_by(PartCategory.id).offset((page - 1) * 20).limit(20).all()


def save_part_category(data, category_id=None):
    check_fields(data, ('name', 'description', 'status'), ('name',) if category_id is None else ())
    values = {}
    if 'name' in data:
        values['name'] = text_value(data['name'], 'name', 120)
    if 'description' in data:
        values['description'] = text_value(data['description'], 'description', 255, optional=True)
    if 'status' in data:
        if data['status'] not in ('ACTIVE', 'INACTIVE'):
            raise ApiError('status phai la ACTIVE hoac INACTIVE.')
        values['status'] = data['status']
    category = get_part_category(category_id, lock=True) if category_id is not None else PartCategory()
    if 'name' in values:
        duplicate = PartCategory.query.filter(PartCategory.name == values['name'],
                                              PartCategory.id != category_id).first()
        if duplicate:
            raise ApiError('Ten danh muc da ton tai.', 409)
    if category_id is not None and values.get('status') == 'INACTIVE':
        if Part.query.filter(Part.category_id == category_id, Part.is_active.is_(True)).with_for_update().first():
            raise ApiError('Can ngung su dung cac linh kien trong danh muc truoc.', 409)
    for field, value in values.items():
        setattr(category, field, value)
    db.session.add(category)
    db.session.commit()
    return category


def get_part(part_id, lock=False):
    query = Part.query.filter(Part.id == part_id)
    if lock:
        query = query.populate_existing().with_for_update()
    part = query.first()
    if not part:
        raise ApiError('Khong tim thay linh kien.', 404)
    return part


def load_parts(kw=None, category_id=None, active=None, page=1):
    query = Part.query
    if kw:
        query = query.filter(Part.name.contains(kw.strip()))
    if category_id is not None:
        try:
            category_id = int(category_id)
        except ValueError:
            raise ApiError('category_id phai la so nguyen duong.')
        integer_value(category_id, 'category_id', 1)
        query = query.filter(Part.category_id == category_id)
    if active is not None:
        if active not in ('true', 'false'):
            raise ApiError('is_active phai la true hoac false.')
        query = query.filter(Part.is_active == (active == 'true'))
    return query.order_by(Part.id).offset((page - 1) * 20).limit(20).all()


def save_part(data, part_id=None):
    check_fields(data, ('category_id', 'name', 'price', 'stock_quantity', 'image', 'is_active'),
                 ('category_id', 'name', 'price') if part_id is None else ())
    values = {}
    if 'category_id' in data:
        values['category_id'] = integer_value(data['category_id'], 'category_id', 1)
    if 'name' in data:
        values['name'] = text_value(data['name'], 'name', 150)
    if 'price' in data:
        values['price'] = decimal_value(data['price'], 'price', '9999999999999.99')
    if 'stock_quantity' in data:
        values['stock_quantity'] = integer_value(data['stock_quantity'], 'stock_quantity')
    if 'image' in data:
        values['image'] = text_value(data['image'], 'image', 255, optional=True)
    if 'is_active' in data:
        if type(data['is_active']) is not bool:
            raise ApiError('is_active phai la boolean.')
        values['is_active'] = data['is_active']

    part = get_part(part_id) if part_id is not None else Part(is_active=True)
    # Khoa danh muc truoc linh kien, cung thu tu voi thao tac ngung danh muc.
    previous_category_id = part.category_id
    category_id = values.get('category_id', previous_category_id)
    category = get_part_category(category_id, lock=True)
    if part_id is not None:
        part = get_part(part_id, lock=True)
        if part.category_id != previous_category_id:
            raise ApiError('Linh kien vua duoc chuyen danh muc. Vui long thu lai.', 409)
    if values.get('is_active', part.is_active) and category.status != 'ACTIVE':
        raise ApiError('Khong the su dung linh kien trong danh muc da ngung.', 409)
    for field, value in values.items():
        setattr(part, field, value)
    db.session.add(part)
    db.session.commit()
    return part


def get_current_regulation(lock=False):
    query = Regulation.query.order_by(Regulation.updated_at.desc(), Regulation.id.desc())
    if lock:
        query = query.populate_existing().with_for_update()
    regulation = query.first()
    if not regulation:
        raise ApiError('Chua thiet lap quy dinh. Admin can khoi tao quy dinh.', 409)
    return regulation


def save_regulation(data, user_id, create=False):
    fields = ('vat_rate', 'max_vehicles_per_day')
    check_fields(data, fields, fields if create else ())
    values = {}
    if 'vat_rate' in data:
        values['vat_rate'] = decimal_value(data['vat_rate'], 'vat_rate', '100')
    if 'max_vehicles_per_day' in data:
        values['max_vehicles_per_day'] = integer_value(data['max_vehicles_per_day'], 'max_vehicles_per_day', 1)
    if create:
        if Regulation.query.with_for_update().first():
            raise ApiError('Quy dinh da ton tai. Dung PATCH de cap nhat.', 409)
        # ID co dinh khi khoi tao de rang buoc PK chan hai lan khoi tao dong thoi.
        regulation = Regulation(id=1, updated_at=now(), updated_by_id=user_id, **values)
        db.session.add(regulation)
    else:
        regulation = get_current_regulation(lock=True)
        changed_at = now()
        for field, value in values.items():
            old_value = getattr(regulation, field)
            if old_value != value:
                db.session.add(RegulationChangeHistory(
                    regulation_id=regulation.id, user_id=user_id,
                    field_name=field.upper(), old_value=str(old_value), new_value=str(value),
                    changed_at=changed_at))
                setattr(regulation, field, value)
                regulation.updated_by_id = user_id
                regulation.updated_at = changed_at
    db.session.commit()
    return regulation


def load_regulation_history(page=1):
    return RegulationChangeHistory.query.order_by(RegulationChangeHistory.changed_at.desc(),
                                                  RegulationChangeHistory.id.desc()).offset((page - 1) * 20).limit(20).all()


def get_intake_capacity(day=None):
    try:
        selected_day = date.fromisoformat(day) if day is not None else now().date()
    except ValueError:
        raise ApiError('date phai co dinh dang YYYY-MM-DD.')
    if day is not None and selected_day.isoformat() != day:
        raise ApiError('date phai co dinh dang YYYY-MM-DD.')
    if selected_day == date.max:
        raise ApiError('Ngay vuot qua pham vi ho tro.')
    regulation = get_current_regulation()
    start = datetime.combine(selected_day, time.min)
    count = VehicleIntake.query.filter(VehicleIntake.received_at >= start,
                                       VehicleIntake.received_at < start + timedelta(days=1),
                                       VehicleIntake.status != 'CANCELLED').count()
    return {'date': selected_day.isoformat(), 'max_vehicles_per_day': regulation.max_vehicles_per_day,
            'received_count': count, 'remaining': max(0, regulation.max_vehicles_per_day - count),
            'can_receive': count < regulation.max_vehicles_per_day}


def category_to_dict(category):
    return {'id': category.id, 'name': category.name, 'description': category.description,
            'status': category.status}


def part_to_dict(part):
    return {'id': part.id, 'category_id': part.category_id, 'name': part.name,
            'price': str(part.price), 'stock_quantity': part.stock_quantity,
            'image': part.image, 'is_active': part.is_active}


def regulation_to_dict(regulation):
    return {'id': regulation.id, 'vat_rate': str(regulation.vat_rate),
            'max_vehicles_per_day': regulation.max_vehicles_per_day,
            'updated_by_id': regulation.updated_by_id, 'updated_at': regulation.updated_at.isoformat()}

def count_vehicles_by_month(year, month):
    return (db.session.query(
                Vehicle.vehicle_type,
                func.count(VehicleIntake.id)
            )
            .join(Vehicle, Vehicle.id == VehicleIntake.vehicle_id)
            .filter(
                VehicleIntake.status != 'CANCELLED',
                extract('year', VehicleIntake.received_at) == year,
                extract('month', VehicleIntake.received_at) == month
            )
            .group_by(Vehicle.vehicle_type)
            .all())
def count_vehicles_by_day(year, month, day):
    return (db.session.query(
                Vehicle.vehicle_type,
                func.count(VehicleIntake.id)
            )
            .join(Vehicle, Vehicle.id == VehicleIntake.vehicle_id)
            .filter(
                VehicleIntake.status != 'CANCELLED',
                extract('year', VehicleIntake.received_at) == year,
                extract('month', VehicleIntake.received_at) == month,
                extract('day', VehicleIntake.received_at) == day
            )
            .group_by(Vehicle.vehicle_type)
            .all())

def revenue_stats(year, month, day=None):
    query = db.session.query(
        func.day(Invoice.issued_at),
        func.sum(Invoice.total_amount)
    ).filter(
        Invoice.status == 'PAID',
        extract('year', Invoice.issued_at) == year,
        extract('month', Invoice.issued_at) == month
    )
    if day:
        query = query.filter(extract('day', Invoice.issued_at) == day)

    return query.group_by(func.day(Invoice.issued_at)).order_by(func.day(Invoice.issued_at)).all()


def load_paid_invoices(year, month, day=None):
    query = Invoice.query.filter(
        Invoice.status == 'PAID',
        extract('year', Invoice.issued_at) == year,
        extract('month', Invoice.issued_at) == month
    )
    if day:
        query = query.filter(extract('day', Invoice.issued_at) == day)

    return query.order_by(Invoice.issued_at.desc()).all()


def common_issues_stats(year, month, day=None):
    query = db.session.query(
        RepairOrderItem.service_name,
        func.count(RepairOrderItem.id)
    ).join(RepairOrder, RepairOrder.id == RepairOrderItem.repair_order_id).filter(
        RepairOrder.status != 'CANCELLED',
        extract('year', RepairOrder.created_at) == year,
        extract('month', RepairOrder.created_at) == month
    )
    if day:
        query = query.filter(extract('day', RepairOrder.created_at) == day)

    return query.group_by(RepairOrderItem.service_name).order_by(func.count(RepairOrderItem.id).desc()).limit(10).all()

def load_intakes(kw=None, limit=6):
    query = VehicleIntake.query.join(Vehicle).join(Customer)
    if kw:
        query = query.filter(or_(
            Vehicle.license_plate.contains(kw),
            Customer.full_name.contains(kw),
            Customer.phone_number.contains(kw)
        ))
    query = query.order_by(VehicleIntake.id.desc())
    if limit:
        query = query.limit(limit)
    return query.all()


def count_waiting_repair():
    return VehicleIntake.query.filter(VehicleIntake.status.in_(['RECEIVED', 'IN_REPAIR'])).count()


def count_waiting_payment():
    return Invoice.query.filter(Invoice.status == 'UNPAID').count() + RepairOrder.query.filter(
        RepairOrder.status == 'COMPLETED', ~RepairOrder.invoice.has()).count()


def monthly_revenue():
    current = now()
    total = db.session.query(func.sum(Invoice.total_amount)).filter(
        Invoice.status == 'PAID',
        extract('year', Invoice.issued_at) == current.year,
        extract('month', Invoice.issued_at) == current.month
    ).scalar()
    return total or 0
