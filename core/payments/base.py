"""
Base Payment Gateway Interface for FreshVeg.
Defines provider-independent contracts for order creation, signature verification,
webhook processing, and refunds.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any


class BasePaymentGateway(ABC):
    """
    Abstract contract for payment gateway integrations.
    """

    @abstractmethod
    def create_order(self, order, receipt: str = None) -> Dict[str, Any]:
        """
        Creates an external gateway order.
        Returns dictionary containing: gateway_order_id, amount_in_paise, currency, key_id, etc.
        """
        pass

    @abstractmethod
    def verify_payment_signature(
        self,
        razorpay_order_id: str,
        razorpay_payment_id: str,
        razorpay_signature: str,
    ) -> bool:
        """
        Cryptographically verifies payment signature using HMAC-SHA256.
        """
        pass

    @abstractmethod
    def fetch_payment(self, payment_id: str) -> Dict[str, Any]:
        """
        Fetches payment object from gateway server-to-server.
        """
        pass

    @abstractmethod
    def verify_webhook_signature(self, raw_body: bytes, signature: str) -> bool:
        """
        Verifies authenticity of incoming webhook.
        """
        pass

    @abstractmethod
    def create_refund(
        self,
        payment_id: str,
        amount_in_paise: int,
        notes: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """
        Initiates a refund on the gateway.
        """
        pass
