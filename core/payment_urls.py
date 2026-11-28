"""
URL configuration for FreshVeg Payment Management API (Step 9).
"""

from django.urls import path
from .views import (
    PaymentInitiateAPIView,
    PaymentVerifyAPIView,
    PaymentWebhookAPIView,
    PaymentRefundAPIView,
)

urlpatterns = [
    path('initiate/', PaymentInitiateAPIView.as_view(), name='payment-initiate'),
    path('verify/', PaymentVerifyAPIView.as_view(), name='payment-verify'),
    path('webhook/', PaymentWebhookAPIView.as_view(), name='payment-webhook'),
    path('refund/', PaymentRefundAPIView.as_view(), name='payment-refund'),
]
