import base64, json, os, re, urllib.request
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.crypto import salted_hmac

env = os.environ.get

def clean_phone(value):
    m = re.fullmatch(r"(?:\+?254|0)([17]\d{8})", value.replace(" ", ""))
    if not m:
        raise ValidationError("Enter a Safaricom number such as 0712345678.")
    return "254" + m[1]

def signature(sale_id):
    return salted_hmac("mpesa-callback", str(sale_id)).hexdigest()

def call(path, body=None, auth=None):
    host = "api" if env("MPESA_ENV") == "production" else "sandbox"
    if auth is None:
        key = base64.b64encode(f"{env('MPESA_CONSUMER_KEY')}:{env('MPESA_CONSUMER_SECRET')}".encode()).decode()
        token = call("/oauth/v1/generate?grant_type=client_credentials", auth="Basic " + key)["access_token"]
        auth = "Bearer " + token
    req = urllib.request.Request(f"https://{host}.safaricom.co.ke{path}", json.dumps(body).encode() if body else None,
                                 {"Authorization": auth, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def credentials():
    code, stamp = env("MPESA_SHORTCODE", ""), timezone.localtime().strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(f"{code}{env('MPESA_PASSKEY', '')}{stamp}".encode()).decode()
    return {"BusinessShortCode": code, "Password": password, "Timestamp": stamp}

def stk_push(sale):
    return call("/mpesa/stkpush/v1/processrequest", {
        **credentials(), "TransactionType": env("MPESA_TYPE", "CustomerPayBillOnline"),
        "Amount": int(sale.total), "PartyA": sale.phone, "PhoneNumber": sale.phone,
        "PartyB": env("MPESA_PARTY_B") or env("MPESA_SHORTCODE"),
        "CallBackURL": f"{env('PUBLIC_URL', 'https://clubrongai.zirocreativeagency.co.ke')}/mpesa/{sale.pk}/{signature(sale.pk)}/",
        "AccountReference": sale.number, "TransactionDesc": "Liquor sale"})

def query(sale):
    return call("/mpesa/stkpushquery/v1/query", {**credentials(), "CheckoutRequestID": sale.checkout_id})
