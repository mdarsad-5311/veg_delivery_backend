"""
Payment Service Layer for FreshVeg.
Coordinates gateway operations with database models and atomic state transitions.
"""

from decimal import Decimal
from django.utils import timezone
from django.db import transaction
from core.models import Order, Payment, WebhookEvent
from .razorpay_gateway import RazorpayGateway
from .exceptions import (
    PaymentGatewayError,
    SignatureVerificationError,
    PaymentCaptureError,
    RefundError,
)

_gateway_instance = None


def get_payment_gateway() -> RazorpayGateway:
    """
    Returns active payment gateway singleton instance.
    """
    global _gateway_instance
    if _gateway_instance is None:
        _gateway_instance = RazorpayGateway()
    return _gateway_instance


def set_payment_gateway(instance):
    """
    Sets custom gateway instance (useful for unit testing).
    """
    global _gateway_instance
    _gateway_instance = instance
