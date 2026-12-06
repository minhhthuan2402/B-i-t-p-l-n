import hashlib
import hmac
import json
from uuid import uuid4
from urllib.request import Request, urlopen
from urllib.error import URLError
from urllib.parse import urlencode
from eapp import app


class QueryError(Exception):
    pass


QUERY_REQUEST_FIELDS = ('vnp_RequestId', 'vnp_Version', 'vnp_Command', 'vnp_TmnCode',
                        'vnp_TxnRef', 'vnp_TransactionDate', 'vnp_CreateDate', 'vnp_IpAddr', 'vnp_OrderInfo')
QUERY_RESPONSE_FIELDS = ('vnp_ResponseId', 'vnp_Command', 'vnp_ResponseCode', 'vnp_Message',
                         'vnp_TmnCode', 'vnp_TxnRef', 'vnp_Amount', 'vnp_BankCode', 'vnp_PayDate',
                         'vnp_TransactionNo', 'vnp_TransactionType', 'vnp_TransactionStatus', 'vnp_OrderInfo')


def query_signature(data, fields):
    value = '|'.join(str(data.get(key, '') if data.get(key) is not None else '') for key in fields)
    return hmac.new(app.config['VNPAY_HASH_SECRET'].encode('utf-8'), value.encode('utf-8'), hashlib.sha512).hexdigest()


def query_transaction(reference, created_at, ip_address, query_time):
    if not check_config() or not app.config.get('VNPAY_API_URL'):
        raise QueryError('Chưa cấu hình API đối soát VNPAY.')
    payload = {
        'vnp_RequestId': uuid4().hex, 'vnp_Version': '2.1.0', 'vnp_Command': 'querydr',
        'vnp_TmnCode': app.config['VNPAY_TMN_CODE'], 'vnp_TxnRef': reference,
        'vnp_TransactionDate': created_at.strftime('%Y%m%d%H%M%S'),
        'vnp_CreateDate': query_time.strftime('%Y%m%d%H%M%S'), 'vnp_IpAddr': ip_address,
        'vnp_OrderInfo': 'Kiem tra giao dich ' + reference
    }
    payload['vnp_SecureHash'] = query_signature(payload, QUERY_REQUEST_FIELDS)
    request = Request(app.config['VNPAY_API_URL'], data=json.dumps(payload).encode('utf-8'),
                      headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read(65536).decode('utf-8'))
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise QueryError('Không truy vấn được VNPAY. Chưa có xác nhận thanh toán; hãy thử đối soát lại.') from error
    if not isinstance(data, dict):
        raise QueryError('VNPAY trả dữ liệu đối soát không hợp lệ.')
    
    if data.get('vnp_ResponseCode') != '00':
        code = str(data.get('vnp_ResponseCode', 'unknown'))
        message = str(data.get('vnp_Message', ''))

        app.logger.warning(
            "VNPAY querydr failed: code=%s, message=%s, txn_ref=%s",
            code,
            message,
            reference
        )

        raise QueryError(
            f'VNPAY querydr lỗi {code}: {message}. '
            'Không thay đổi trạng thái thanh toán.'
        )
    received_hash = str(data.get('vnp_SecureHash', '')).encode('utf-8')
    fields = QUERY_RESPONSE_FIELDS
    if 'vnp_PromotionCode' in data or 'vnp_PromotionAmount' in data:
        fields += ('vnp_PromotionCode', 'vnp_PromotionAmount')
    valid = hmac.compare_digest(query_signature(data, fields).encode('utf-8'), received_hash)
    # Mot so phien ban gateway ky them hai truong promotion rong du khong tra key.
    if not valid and fields == QUERY_RESPONSE_FIELDS:
        valid = hmac.compare_digest(query_signature(data, fields + ('vnp_PromotionCode', 'vnp_PromotionAmount')).encode('utf-8'), received_hash)
    if not valid:
        raise QueryError('Chữ ký kết quả đối soát VNPAY không hợp lệ.')
    if data.get('vnp_Command') != 'querydr' or data.get('vnp_TmnCode') != app.config['VNPAY_TMN_CODE'] or data.get('vnp_TxnRef') != reference or data.get('vnp_TransactionType') != '01':
        raise QueryError('Kết quả đối soát không khớp giao dịch thanh toán.')
    return {key: str(value) if value is not None else '' for key, value in data.items()}


def check_config():
    return all(app.config.get(key) for key in (
        'VNPAY_TMN_CODE', 'VNPAY_HASH_SECRET', 'VNPAY_RETURN_URL'))


def sign_data(data):
    query = urlencode(sorted((k, str(v)) for k, v in data.items()
                             if k.startswith('vnp_') and v != ''
                             and k not in ('vnp_SecureHash', 'vnp_SecureHashType')))
    signature = hmac.new(app.config['VNPAY_HASH_SECRET'].encode('utf-8'),
                         query.encode('utf-8'), hashlib.sha512).hexdigest()
    return query, signature


def verify_signature(data):
    if not app.config['VNPAY_HASH_SECRET']:
        return False
    return hmac.compare_digest(sign_data(data)[1].encode('utf-8'),
                               data.get('vnp_SecureHash', '').encode('utf-8'))


def create_payment_url(payment, ip_address):
    data = {
        'vnp_Version': '2.1.0', 
        'vnp_Command': 'pay',
        'vnp_TmnCode': app.config['VNPAY_TMN_CODE'],
        'vnp_Amount': str(int(payment.amount * 100)),
        'vnp_CurrCode': 'VND', 
        'vnp_TxnRef': payment.transaction_reference,
        'vnp_OrderInfo': 'Thanh toan hoa don ' + str(payment.invoice_id),
        'vnp_OrderType': 'other', 
        'vnp_Locale': 'vn',
        # 'vnp_BankCode': 'VNPAYQR',
        'vnp_ReturnUrl': app.config['VNPAY_RETURN_URL'],
        'vnp_IpAddr': ip_address,
        'vnp_CreateDate': payment.created_at.strftime('%Y%m%d%H%M%S'),
        'vnp_ExpireDate': payment.expires_at.strftime('%Y%m%d%H%M%S')
    }
    query, signature = sign_data(data)
    return app.config['VNPAY_PAYMENT_URL'] + '?' + query + '&vnp_SecureHash=' + signature
