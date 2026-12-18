# Halcyon — Hospital Appointment Management System

Halcyon is a single-clinic appointment management system built with Django 5, Bootstrap 5, PostgreSQL (SQLite in local dev), Leaflet + OpenStreetMap, and Razorpay (test/mock mode).

## Local Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
python manage.py migrate
python manage.py seed_demo
python manage.py collectstatic --noinput
python manage.py runserver
```

## Running Tests

```powershell
pytest
```

## Demo Walkthrough

1. **Patient flow:** Sign in as `kavya.nair@example.com` / `HalcyonPat123!` (or register a new account at `/register/`), browse `/doctors/`, pick a slot on the 15-minute time ruler, enter visit details, complete checkout (or choose Pay at hospital), and print/download the QR slip.
2. **Doctor flow:** Sign in as `meera@halcyon.example` / `HalcyonDoc123!`, view `/doctor/today/` (masked patient phone numbers; outcome buttons unlock after slot start), `/doctor/appointments/`, `/doctor/schedule/`, and `/doctor/profile/`.
3. **Administrator flow:** Sign in as `divya@halcyon.example` / `HalcyonAdmin123!`, inspect `/admin/` KPIs and Needs Attention queue, book walk-ins at `/admin/book/` (no ₹30 online fee), reschedule/cancel at `/admin/appointments/`, manage hours/leave/holidays at `/admin/schedule/`, reconcile payments/refunds at `/admin/payments/`, and inspect `/admin/reports/` and `/admin/audit/`.

## Production Deployment Notes

* Set `DJANGO_SETTINGS_MODULE=config.settings.prod`, `DJANGO_DEBUG=False`, and `DATABASE_URL=postgres://...` in `.env`.
* Serve via `deploy/gunicorn.service` + `deploy/nginx_halcyon.conf` with TLS (Let's Encrypt).
* Install `deploy/crontab.example` for `release_holds` (1m) and `generate_slots` (06:00 IST).
* Daily PostgreSQL backup: `pg_dump -Fc halcyon > halcyon_$(date +%F).dump`.
