from django.urls import path
from .views import (
    AdminPaymentsView,
    GatewayWebhookView,
    PaymentCheckoutView,
    ReceiptDownloadView,
    SimulatedCheckoutView,
)

app_name = "payments"

urlpatterns = [
    path("book/payment/", PaymentCheckoutView.as_view(), name="checkout"),
    path("book/payment/card/", SimulatedCheckoutView.as_view(), name="checkout_card"),
    path("api/payments/webhook/", GatewayWebhookView.as_view(), name="webhook"),
    path("receipts/<int:payment_id>/", ReceiptDownloadView.as_view(), name="receipt"),
    path("admin/payments/", AdminPaymentsView.as_view(), name="admin_payments"),
]
