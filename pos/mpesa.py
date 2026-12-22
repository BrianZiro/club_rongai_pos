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

def call(path, body=None, auth=None, profile="default"):
    host = "api" if env("MPESA_ENV" if profile == "default" else f"MPESA_{profile.upper()}_ENV", env("MPESA_ENV", "sandbox")) == "production" else "sandbox"
    prefix = "MPESA_" if profile == "default" else f"MPESA_{profile.upper()}_"
    if auth is None:
        consumer_key = env(prefix + "CONSUMER_KEY", "")
        consumer_secret = env(prefix + "CONSUMER_SECRET", "")
        if not consumer_key or not consumer_secret:
            raise ValidationError("M-Pesa consumer credentials are missing for this integration profile.")
        key = base64.b64encode(f"{consumer_key}:{consumer_secret}".encode()).decode()
        token = call("/oauth/v1/generate?grant_type=client_credentials", auth="Basic " + key, profile=profile)["access_token"]
        auth = "Bearer " + token
    req = urllib.request.Request(f"https://{host}.safaricom.co.ke{path}", json.dumps(body).encode() if body else None,
                                 {"Authorization": auth, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def credentials(channel=None):
    profile = (channel.integration.upper() if channel else "DEFAULT")
    prefix = "MPESA_" if profile == "DEFAULT" else f"MPESA_{profile}_"
    code = env(prefix + "SHORTCODE", "")
    passkey = env(prefix + "PASSKEY", "")
    stamp = timezone.localtime().strftime("%Y%m%d%H%M%S")
    if not code or not passkey:
        raise ValidationError("M-Pesa server credentials are incomplete.")
    password = base64.b64encode(f"{code}{passkey}{stamp}".encode()).decode()
    return {"BusinessShortCode": code, "Password": password, "Timestamp": stamp}

def stk_push(sale, channel):
    profile = channel.integration.upper() if channel else "DEFAULT"
    prefix = "MPESA_" if profile == "DEFAULT" else f"MPESA_{profile}_"
    code = env(prefix + "SHORTCODE", env("MPESA_SHORTCODE", ""))
    transaction_type = env(prefix + "TYPE", "CustomerPayBillOnline" if profile == "DEFAULT" else "")
    if not transaction_type:
        raise ValidationError("Configure the transaction type for this M-Pesa profile.")
    if channel.kind == "bank":
        raise ValidationError("Bank destinations require manager confirmation; no bank collection integration is configured.")
    expected = "CustomerBuyGoodsOnline" if channel.kind == "till" else "CustomerPayBillOnline"
    if transaction_type != expected:
        raise ValidationError(f"M-Pesa integration for this {channel.kind} channel must use {expected}.")
    party_b = env(prefix + "PARTY_B", "")
    if channel.kind == "till" and not party_b:
        raise ValidationError("Configure the authorized PartyB for this Till integration on the server.")
    if channel.kind == "paybill":
        party_b = party_b or code
    return call("/mpesa/stkpush/v1/processrequest", {
        **credentials(channel), "TransactionType": transaction_type,
        "Amount": int(sale.total), "PartyA": sale.phone, "PhoneNumber": sale.phone,
        "PartyB": party_b,
        "CallBackURL": f"{env('PUBLIC_URL', 'https://clubrongai.zirocreativeagency.co.ke')}/mpesa/{sale.pk}/{signature(sale.pk)}/",
        "AccountReference": sale.number, "TransactionDesc": "Liquor sale"}, profile=channel.integration.lower())

def query(sale, channel=None):
    return call("/mpesa/stkpushquery/v1/query", {**credentials(channel), "CheckoutRequestID": sale.checkout_id}, profile=channel.integration.lower())
