from django.urls import path
from .views import (
    CheckUniqueAPI,
    ClinicRegisterView,
    DoctorRegisterView,
    PasswordResetConfirmView,
    PasswordResetExpiredView,
    PasswordResetRequestView,
    RegisterView,
    SessionExpiredView,
    SignInView,
    SignOutView,
)

app_name = "accounts"

urlpatterns = [
    path("sign-in/", SignInView.as_view(), name="sign_in"),
    path("sign-out/", SignOutView.as_view(), name="sign_out"),
    path("register/", RegisterView.as_view(), name="register"),
    path("register/clinic/", ClinicRegisterView.as_view(), name="register_clinic"),
    path("register/doctor/", DoctorRegisterView.as_view(), name="register_doctor"),
    path("api/check-unique/", CheckUniqueAPI.as_view(), name="check_unique"),
    path("reset/", PasswordResetRequestView.as_view(), name="password_reset"),
    path("reset/expired/", PasswordResetExpiredView.as_view(), name="password_reset_expired"),
    path("reset/<uidb64>/<token>/", PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("session-expired/", SessionExpiredView.as_view(), name="session_expired"),
]
