import time
from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone


class ClinicTimezoneMiddleware:
    """Activate Asia/Kolkata timezone for every request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        timezone.activate(settings.TIME_ZONE)
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()


class InactivityTimeoutMiddleware:
    """Enforce strict 20-minute inactivity logout for authenticated users."""

    EXEMPT_PATHS = ("/sign-in/", "/sign-out/", "/register/", "/reset/", "/session-expired/", "/static/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now_ts = time.time()
            last_ts = request.session.get("last_activity_ts")
            timeout = getattr(settings, "SESSION_COOKIE_AGE", 1200)
            if last_ts is not None and (now_ts - float(last_ts)) > timeout:
                pending_booking = request.session.get("pending_booking")
                logout(request)
                if pending_booking:
                    request.session["pending_booking"] = pending_booking
                resp = redirect("/session-expired/")
                resp.delete_cookie("halcyon_session_active")
                return resp
            request.session["last_activity_ts"] = now_ts
            response = self.get_response(request)
            response.set_cookie("halcyon_session_active", "1", httponly=True, samesite="Lax")
            return response

        if request.COOKIES.get("halcyon_session_active") == "1" and not any(
            request.path.startswith(p) for p in self.EXEMPT_PATHS
        ):
            resp = redirect("/session-expired/")
            resp.delete_cookie("halcyon_session_active")
            return resp

        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Apply baseline security headers and prevent caching of authenticated views."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "same-origin")
        if request.user.is_authenticated:
            response.setdefault("Cache-Control", "no-store")
        return response
