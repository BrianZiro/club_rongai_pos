# Club Rongai Liquor Store POS (core build)

## Run locally
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    export DEBUG=1
    python manage.py migrate
    python manage.py setup_roles
    python manage.py createsuperuser   # the manager
    python manage.py runserver
    python manage.py test pos

Create employees at /admin/: add the user, then pick a group (role) or individual permissions.
Leave "staff status" off for employees. Untick "active" to deactivate.

## Server
Create the PostgreSQL database, copy .env.example to .env and fill it in, then load it
(`set -a; . ./.env; set +a`), run migrate, setup_roles and `collectstatic`, and run
`gunicorn config.wsgi` behind Nginx with HTTPS. Nginx must serve /static/ from staticfiles/
and send X-Forwarded-Proto.

## Not built yet
Login photo (save a licensed one as pos/static/images/login.jpg and record its source here), discounts, voids and refunds, PDF export,
full audit coverage (employee and permission edits appear only in Django's own admin history), login throttling,
forced first-login password change, password reset email, brand/description/barcode as
separate fields, systemd/Nginx/backup files.

## M-Pesa and shifts
Fill the MPESA_* values in the environment (Daraja sandbox first). For a till number use
MPESA_TYPE=CustomerBuyGoodsOnline and set MPESA_PARTY_B to the till. The callback needs a public
HTTPS PUBLIC_URL. Cashiers open a shift before selling. The audit log is in /admin/.

Known gap: if Safaricom never replies to the push and never calls back, the sale stays pending
and its stock stays held. There is no manual resolve screen yet.

After updating: run `migrate`, `setup_roles` and `collectstatic`.

## Employees and security
Manage staff under Employees and Roles. Password reset needs the EMAIL_* values and an email on the account.
Login locks for 15 minutes after 5 failures per username and address. Nginx must set `proxy_set_header X-Real-IP $remote_addr;`.
