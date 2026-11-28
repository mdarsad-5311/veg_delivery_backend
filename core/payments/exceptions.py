"""
Payment Exceptions for FreshVeg.
"""

class PaymentGatewayError(Exception):
    """Base exception for payment gateway operations."""
    def __init__(self, message, code=None, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}


class SignatureVerificationError(PaymentGatewayError):
    """Raised when payment or webhook cryptographic signature is invalid."""
    pass


class PaymentCaptureError(PaymentGatewayError):
    """Raised when payment is not captured on gateway."""
    pass


class RefundError(PaymentGatewayError):
    """Raised when gateway refund fails."""
    pass
