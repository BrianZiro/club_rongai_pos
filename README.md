# Club Rongai POS

## Install and update

1. Install dependencies with `python -m pip install -r requirements.txt`.
2. Configure `.env` with a strong `SECRET_KEY`, database settings, email settings, and Daraja credentials.
3. Run `python manage.py migrate` and `python manage.py setup_roles`.
4. Create or retain a manager account with `python manage.py createsuperuser`; management is handled in the POS, not Django Admin.
5. Run `python manage.py collectstatic` for deployment, then start the app behind HTTPS.

## M-Pesa routing

Register Till, PayBill, or Bank channels in **Payment channels**. Assign each cashier an active channel in Employees. A manager without an assigned channel chooses one during checkout. Bank payments are recorded as pending until an authorized manager enters the bank reference and confirms them. Stock stays reserved while a payment is pending and is released once the payment is failed or cancelled.

Channel records contain business destinations and a profile key only. They never contain secrets. The default Daraja profile reads `MPESA_CONSUMER_KEY`, `MPESA_CONSUMER_SECRET`, `MPESA_SHORTCODE`, `MPESA_PASSKEY`, `MPESA_TYPE`, and `MPESA_PARTY_B`. A Till requires the server-configured, Safaricom-authorized `MPESA_PARTY_B`; a PayBill uses its configured shortcode unless a separate `MPESA_PARTY_B` is configured. Do not route a destination until the matching shortcode, PartyB, credentials, and transaction type are approved by Safaricom.

For a named integration profile such as `rongai_till`, configure `MPESA_RONGAI_TILL_CONSUMER_KEY`, `MPESA_RONGAI_TILL_CONSUMER_SECRET`, `MPESA_RONGAI_TILL_SHORTCODE`, `MPESA_RONGAI_TILL_PASSKEY`, `MPESA_RONGAI_TILL_PARTY_B`, `MPESA_RONGAI_TILL_TYPE`, and optionally `MPESA_RONGAI_TILL_ENV`. Use the profile name on the channel record. No keys or passkeys are entered into the POS. `PUBLIC_URL` must be the public HTTPS origin used for Daraja callbacks.

The default integration must be configured and tested against the current live Till before switching production. Sandbox and production credentials, shortcode authorization, transaction type and callback registration must match.

## Staff and access

Reusable permissions are managed through Roles and assigned to staff. Cashiers need an active shift and an assigned active payment channel for M-Pesa checkout. Managers can leave their channel blank and choose at sale time. The receipt served-by label is configured in Settings. Password recovery emails a temporary password and requires a change on the next login. Inactive browser sessions are logged out after 30 minutes.

## Reports and operations

Dashboard and Reports include sales trends, payment mix, products, categories, staff, trading hours, weekdays and stock charts. Payments provides channel, employee, date, status and receipt filters, plus confirmed totals by destination. Audit records are available to users with the audit permission.

Run `python manage.py check`, `python manage.py makemigrations --check --dry-run pos`, and `python manage.py test pos` after updates. The test suite uses SQLite and does not contact Daraja or email providers.
