"""
Phase 3D: Razorpay Payment Gateway Hardened Security Verification Tests (TEST MODE).
Required Security Test Suite:
1. Missing Razorpay signature rejected.
2. Empty Razorpay signature rejected.
3. Invalid Razorpay signature rejected.
4. Missing Razorpay payment ID rejected.
5. Missing Razorpay order ID rejected.
6. Mismatched Razorpay order ID rejected.
7. Cross-user payment verification rejected (403).
8. Client sends status='successful' without signature rejected (CRITICAL SECURITY PROOF).
9. Valid Razorpay signature successfully settles order.
10. Repeated valid verification is idempotent.
11. Duplicate webhook event rejected idempotently via database WebhookEvent.
12. COD checkout and payment regression unaffected.
"""

import hmac
import hashlib
import json
import uuid
from decimal import Decimal
from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework.authtoken.models import Token
from core.models import Category, Product, Address, Order, Payment, WebhookEvent, UserProfile
from core.payments.razorpay_gateway import RazorpayGateway
from core.payments import get_payment_gateway


class RazorpayGatewayUnitTests(APITestCase):
    """
    Unit tests for the RazorpayGateway service layer.
    """

    def setUp(self):
        self.gateway = RazorpayGateway(
            key_id="rzp_test_placeholder",
            key_secret="test_secret_freshveg67890",
            webhook_secret="test_webhook_secret_placeholder",
        )

    def test_signature_verification_valid(self):
        """Valid HMAC-SHA256 signature is verified successfully."""
        order_id = "order_test_998877"
        payment_id = "pay_test_112233"
        message = f"{order_id}|{payment_id}".encode("utf-8")
        secret = b"test_secret_freshveg67890"
        valid_signature = hmac.new(secret, message, hashlib.sha256).hexdigest()

        is_valid = self.gateway.verify_payment_signature(
            razorpay_order_id=order_id,
            razorpay_payment_id=payment_id,
            razorpay_signature=valid_signature,
        )
        self.assertTrue(is_valid)

    def test_signature_verification_invalid(self):
        """Tampered or invalid signature is rejected."""
        order_id = "order_test_998877"
        payment_id = "pay_test_112233"
        forged_signature = "bad_signature_00000000000000000000000000000000000000000000000000000000"

        is_valid = self.gateway.verify_payment_signature(
            razorpay_order_id=order_id,
            razorpay_payment_id=payment_id,
            razorpay_signature=forged_signature,
        )
        self.assertFalse(is_valid)

    def test_webhook_signature_verification(self):
        """Webhook HMAC-SHA256 signature is verified."""
        body = b'{"event":"payment.captured","id":"evt_123"}'
        secret = b"test_webhook_secret_placeholder"
        valid_sig = hmac.new(secret, body, hashlib.sha256).hexdigest()

        self.assertTrue(self.gateway.verify_webhook_signature(body, valid_sig))
        self.assertFalse(self.gateway.verify_webhook_signature(body, "invalid_sig"))


class RazorpaySecurityIntegrationTests(APITestCase):
    """
    Integration tests verifying hardened payment verification security.
    """

    def setUp(self):
        # 1. Base Category & Product
        self.cat = Category.objects.create(name="Organic Vegetables", slug="organic-veg")
        self.product = Product.objects.create(
            category=self.cat,
            name="Organic Spinach",
            slug="organic-spinach",
            sku="SPINACH-001",
            price=Decimal("45.50"),
            unit="bunch",
            stock_quantity=50,
            is_available=True,
            is_active=True,
        )

        # 2. Customers
        self.user = User.objects.create_user(
            username="rzp_customer",
            email="rzp_customer@freshveg.local",
            password="Password123!",
            first_name="Ramesh",
            last_name="Sharma",
        )
        UserProfile.objects.create(user=self.user, phone_number="9876543210", role="customer")
        self.token = Token.objects.create(user=self.user)

        self.other_user = User.objects.create_user(
            username="rzp_other",
            email="rzp_other@freshveg.local",
            password="Password123!",
        )
        UserProfile.objects.create(user=self.other_user, phone_number="9876543211", role="customer")
        self.other_token = Token.objects.create(user=self.other_user)

        # 3. Address
        self.address = Address.objects.create(
            user=self.user,
            full_name="Ramesh Sharma",
            phone_number="9876543210",
            address_line_1="Flat 402, Green Meadows",
            city="Pune",
            state="Maharashtra",
            postal_code="411045",
            is_default=True,
        )

    def _create_test_order(self, payment_method="online", total=Decimal("150.00")):
        order_number = f"FV-20261126-{uuid.uuid4().hex[:6].upper()}"
        order = Order.objects.create(
            user=self.user,
            order_number=order_number,
            address=self.address,
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            subtotal=total,
            delivery_charge=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            total_amount=total,
            order_status="pending",
            payment_status="pending",
        )
        payment = Payment.objects.create(
            order=order,
            payment_method=payment_method,
            amount=total,
            payment_status="pending",
            gateway_name="razorpay" if payment_method != "COD" else "COD",
        )
        return order, payment

    def _initiate_online_payment(self, order):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}")
        res = self.client.post("/api/payments/initiate/", {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        return res.data

    def _compute_signature(self, order_id, payment_id):
        secret = settings.RAZORPAY_KEY_SECRET.encode("utf-8")
        msg = f"{order_id}|{payment_id}".encode("utf-8")
        return hmac.new(secret, msg, hashlib.sha256).hexdigest()

    # 1. Missing Razorpay signature
    def test_01_verify_missing_signature_rejected(self):
        """Request omitting razorpay_signature is rejected with 400 and order remains pending."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": init_data["razorpay_order_id"],
            "razorpay_payment_id": "pay_test_01",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("razorpay_signature", res.data)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")
        self.assertEqual(order.order_status, "pending")

    # 2. Empty Razorpay signature
    def test_02_verify_empty_signature_rejected(self):
        """Request with empty or whitespace razorpay_signature is rejected with 400."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": init_data["razorpay_order_id"],
            "razorpay_payment_id": "pay_test_02",
            "razorpay_signature": "   ",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("razorpay_signature", res.data)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 3. Invalid Razorpay signature
    def test_03_verify_invalid_signature_rejected(self):
        """Request with forged or tampered signature fails cryptographic verification."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": init_data["razorpay_order_id"],
            "razorpay_payment_id": "pay_test_03",
            "razorpay_signature": "bad_forged_signature_hex_value",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Invalid payment signature", res.data["detail"])

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 4. Missing Razorpay payment ID
    def test_04_verify_missing_payment_id_rejected(self):
        """Request omitting razorpay_payment_id is rejected with 400."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": init_data["razorpay_order_id"],
            "razorpay_signature": "sample_signature",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("razorpay_payment_id", res.data)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 5. Missing Razorpay order ID
    def test_05_verify_missing_order_id_rejected(self):
        """Request omitting razorpay_order_id is rejected with 400."""
        order, _ = self._create_test_order()
        self._initiate_online_payment(order)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_payment_id": "pay_test_05",
            "razorpay_signature": "sample_signature",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("razorpay_order_id", res.data)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 6. Mismatched Razorpay order ID
    def test_06_verify_mismatched_order_id_rejected(self):
        """Request with razorpay_order_id not matching database gateway order is rejected."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)

        mismatched_order_id = "order_test_DIFFERENT_99999"
        pay_id = "pay_test_06"
        sig = self._compute_signature(mismatched_order_id, pay_id)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": mismatched_order_id,
            "razorpay_payment_id": pay_id,
            "razorpay_signature": sig,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("does not match", res.data["detail"])

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 7. Cross-user payment verification
    def test_07_verify_cross_user_forbidden(self):
        """Customer cannot verify another customer's payment (403 Forbidden)."""
        order, _ = self._create_test_order()
        init_data = self._initiate_online_payment(order)
        pay_id = "pay_test_07"
        sig = self._compute_signature(init_data["razorpay_order_id"], pay_id)

        # Attacker authenticates with second user token
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.other_token.key}")
        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": init_data["razorpay_order_id"],
            "razorpay_payment_id": pay_id,
            "razorpay_signature": sig,
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "pending")

    # 8. CRITICAL SECURITY PROOF: Client sends status='successful' without signature
    def test_08_client_cannot_mark_paid_without_signature_even_with_status_successful(self):
        """
        CRITICAL VULNERABILITY TEST:
        Proves an attacker CANNOT mark an online order paid by omitting razorpay_signature,
        even if sending status='successful', transaction_id, or amounts.
        The endpoint MUST reject with 400 Bad Request and leave order in pending status.
        """
        order, payment = self._create_test_order(total=Decimal("250.00"))
        init_data = self._initiate_online_payment(order)

        # Attempt exploit: omit razorpay_signature, send status="successful" and transaction_id
        exploit_payload = {
            "order_number": order.order_number,
            "transaction_id": init_data["transaction_id"],
            "razorpay_order_id": init_data["razorpay_order_id"],
            "status": "successful",
            "amount": "250.00",
        }

        res = self.client.post("/api/payments/verify/", exploit_payload)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Confirm order and payment status were NOT updated
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, "pending", "CRITICAL FAILURE: Order was marked paid without signature!")
        self.assertEqual(order.order_status, "pending")
        self.assertEqual(payment.payment_status, "pending", "CRITICAL FAILURE: Payment marked successful without signature!")

    # 9. Valid Razorpay signature
    def test_09_verify_valid_signature_settles_order(self):
        """Cryptographic HMAC-SHA256 signature verification atomically marks payment successful and order paid."""
        order, payment = self._create_test_order(total=Decimal("150.00"))
        init_data = self._initiate_online_payment(order)

        rzp_order_id = init_data["razorpay_order_id"]
        rzp_payment_id = f"pay_test_{uuid.uuid4().hex[:8]}"
        valid_sig = self._compute_signature(rzp_order_id, rzp_payment_id)

        res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": valid_sig,
        })

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["payment_status"], "successful")
        self.assertEqual(res.data["order_status"], "confirmed")

        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")
        self.assertEqual(order.order_status, "confirmed")
        self.assertEqual(payment.payment_status, "successful")
        self.assertEqual(payment.gateway_payment_id, rzp_payment_id)
        self.assertEqual(payment.gateway_signature, valid_sig)
        self.assertIsNotNone(payment.payment_date)

    # 10. Repeated valid verification (idempotency)
    def test_10_verify_repeated_valid_verification_idempotent(self):
        """Duplicate verification of an already paid order returns 200 OK with idempotent=True and no double-credit."""
        order, payment = self._create_test_order(total=Decimal("150.00"))
        init_data = self._initiate_online_payment(order)

        rzp_order_id = init_data["razorpay_order_id"]
        rzp_payment_id = f"pay_test_{uuid.uuid4().hex[:8]}"
        valid_sig = self._compute_signature(rzp_order_id, rzp_payment_id)

        payload = {
            "order_number": order.order_number,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": valid_sig,
        }

        # First verification
        res1 = self.client.post("/api/payments/verify/", payload)
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # Duplicate verification
        res2 = self.client.post("/api/payments/verify/", payload)
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data.get("idempotent"))
        self.assertIn("already been verified", res2.data["message"])

        order.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")

    # 11. Duplicate webhook event
    def test_11_webhook_duplicate_event_deduplication(self):
        """Webhook events are recorded in WebhookEvent table and replayed events are handled idempotently."""
        order, payment = self._create_test_order(total=Decimal("80.00"))
        payment.transaction_id = "TXN-WH-DEDUP-002"
        payment.save()

        event_id = f"evt_db_dedup_{uuid.uuid4().hex[:8]}"
        payload = {
            "event_id": event_id,
            "event": "payment.captured",
            "data": {
                "order_number": order.order_number,
                "transaction_id": payment.transaction_id,
            },
        }
        body = json.dumps(payload).encode("utf-8")
        secret = settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8")
        sig = hmac.new(secret, body, hashlib.sha256).hexdigest()

        # First webhook
        res1 = self.client.post(
            "/api/payments/webhook/",
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        db_event = WebhookEvent.objects.get(event_id=event_id)
        self.assertTrue(db_event.processed)

        # Replayed webhook
        res2 = self.client.post(
            "/api/payments/webhook/",
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data.get("idempotent"))
        self.assertIn("already processed", res2.data["message"])

    # 12. COD checkout and payment regression
    def test_12_cod_checkout_and_payment_regression(self):
        """COD orders remain completely functional: initiation confirms COD, and online verify rejects COD."""
        order, payment = self._create_test_order(payment_method="COD")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token.key}")

        # 1. COD initiate
        init_res = self.client.post("/api/payments/initiate/", {
            "order_number": order.order_number,
            "payment_method": "COD",
        })
        self.assertEqual(init_res.status_code, status.HTTP_200_OK)
        self.assertEqual(init_res.data["payment_method"], "COD")
        self.assertEqual(init_res.data["status"], "pending")
        self.assertIn("collected upon delivery", init_res.data["message"].lower())

        # 2. Online verification must reject COD
        verify_res = self.client.post("/api/payments/verify/", {
            "order_number": order.order_number,
            "razorpay_order_id": "order_test_cod",
            "razorpay_payment_id": "pay_test_cod",
            "razorpay_signature": "sig_test_cod",
        })
        self.assertEqual(verify_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cannot be verified online", verify_res.data["detail"])
