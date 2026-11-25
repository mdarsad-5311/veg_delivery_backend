"""
Unit Tests for FreshVeg Database Models and Constraints.
"""

from decimal import Decimal
from datetime import time, date
from django.test import TestCase
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from .models import (
    UserProfile,
    Category,
    DeliverySlot,
    Product,
    ProductImage,
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    Payment,
)


class FreshVegModelTests(TestCase):
    def setUp(self):
        # Base user
        self.user = User.objects.create_user(
            username='rahul_sharma',
            email='rahul@example.com',
            password='Password123!',
            first_name='Rahul',
            last_name='Sharma',
        )

        # Base category
        self.category = Category.objects.create(
            name='Leafy Vegetables',
            slug='leafy-vegetables',
            description='Freshly harvested organic leafy greens',
        )

        # Base product
        self.product = Product.objects.create(
            category=self.category,
            name='Fresh Organic Spinach',
            slug='fresh-organic-spinach',
            sku='VEG-SPINACH-001',
            description='Crisp farm spinach rich in iron',
            price=Decimal('40.00'),
            discount_price=Decimal('35.00'),
            unit='500 g',
            stock_quantity=100,
            is_available=True,
            is_featured=True,
        )

    def test_user_profile_creation(self):
        """Test UserProfile creation and relation to User."""
        profile = UserProfile.objects.create(
            user=self.user,
            phone_number='9876543210',
            role='customer',
            is_verified=True,
        )
        self.assertEqual(self.user.profile.phone_number, '9876543210')
        self.assertEqual(str(profile), 'rahul_sharma (Customer)')

    def test_category_and_subcategories(self):
        """Test Category hierarchy and self-referencing ForeignKey."""
        subcat = Category.objects.create(
            name='Exotic Leafy',
            slug='exotic-leafy',
            parent=self.category,
        )
        self.assertEqual(subcat.parent, self.category)
        self.assertIn(subcat, self.category.subcategories.all())
        self.assertEqual(str(subcat), 'Leafy Vegetables -> Exotic Leafy')

    def test_delivery_slot_validation(self):
        """Test DeliverySlot validation prevents invalid time ranges."""
        valid_slot = DeliverySlot(
            name='Morning Slot',
            start_time=time(7, 0),
            end_time=time(10, 0),
            max_orders=25,
        )
        valid_slot.full_clean()
        valid_slot.save()
        self.assertIn('Morning Slot', str(valid_slot))

        # Invalid: start_time >= end_time
        invalid_slot = DeliverySlot(
            name='Invalid Slot',
            start_time=time(12, 0),
            end_time=time(10, 0),
            max_orders=10,
        )
        with self.assertRaises(ValidationError):
            invalid_slot.full_clean()

    def test_product_pricing_and_discount_validation(self):
        """Test DecimalField currency and discount validation."""
        self.assertEqual(self.product.effective_price, Decimal('35.00'))
        self.assertTrue(self.product.in_stock)

        # Invalid discount price >= price
        invalid_product = Product(
            category=self.category,
            name='Invalid Tomato',
            slug='invalid-tomato',
            sku='VEG-TOMATO-INV',
            description='Test',
            price=Decimal('30.00'),
            discount_price=Decimal('35.00'),
        )
        with self.assertRaises(ValidationError):
            invalid_product.full_clean()

    def test_product_unique_sku_and_slug(self):
        """Test SKU and slug uniqueness enforcement."""
        with self.assertRaises(IntegrityError):
            Product.objects.create(
                category=self.category,
                name='Duplicate SKU Product',
                slug='spinach-unique-2',
                sku='VEG-SPINACH-001', # Duplicate
                description='Test',
                price=Decimal('20.00'),
            )

    def test_product_images(self):
        """Test ProductImage model."""
        img1 = ProductImage.objects.create(
            product=self.product,
            image='products/spinach1.jpg',
            is_primary=True,
            display_order=0,
        )
        img2 = ProductImage.objects.create(
            product=self.product,
            image='products/spinach2.jpg',
            is_primary=False,
            display_order=1,
        )
        self.assertEqual(self.product.images.count(), 2)
        self.assertTrue(img1.is_primary)
        self.assertFalse(img2.is_primary)

    def test_address_management_and_default_flag(self):
        """Test Address creation and default flag auto-unsetting."""
        addr1 = Address.objects.create(
            user=self.user,
            full_name='Rahul Sharma',
            phone_number='9876543210',
            address_line_1='Flat 402, Green Meadows',
            city='Pune',
            state='Maharashtra',
            postal_code='411045',
            address_type='home',
            is_default=True,
        )
        self.assertTrue(addr1.is_default)

        # Create second address as default
        addr2 = Address.objects.create(
            user=self.user,
            full_name='Rahul Sharma Office',
            phone_number='9876543210',
            address_line_1='Tech Park, Hinjewadi',
            city='Pune',
            state='Maharashtra',
            postal_code='411057',
            address_type='office',
            is_default=True,
        )
        addr1.refresh_from_db()
        self.assertFalse(addr1.is_default)
        self.assertTrue(addr2.is_default)

    def test_cart_and_cart_items_unique_constraint(self):
        """Test Cart, CartItem, and unique constraint on cart + product."""
        cart = Cart.objects.create(user=self.user)
        item1 = CartItem.objects.create(cart=cart, product=self.product, quantity=2)
        self.assertEqual(item1.item_total, Decimal('70.00')) # 2 * 35.00
        self.assertEqual(cart.total_items, 2)
        self.assertEqual(cart.subtotal, Decimal('70.00'))

        # Duplicate product in same cart should raise IntegrityError
        with self.assertRaises(IntegrityError):
            CartItem.objects.create(cart=cart, product=self.product, quantity=1)

    def test_order_and_historical_snapshots(self):
        """Test Order creation preserves immutable address and product snapshots."""
        addr = Address.objects.create(
            user=self.user,
            full_name='Rahul Sharma',
            phone_number='9876543210',
            address_line_1='Flat 402, Green Meadows',
            city='Pune',
            state='Maharashtra',
            postal_code='411045',
            address_type='home',
        )

        order = Order.objects.create(
            user=self.user,
            order_number='FV-20261125-1001',
            address=addr,
            shipping_full_name=addr.full_name,
            shipping_phone_number=addr.phone_number,
            shipping_address_line_1=addr.address_line_1,
            shipping_city=addr.city,
            shipping_state=addr.state,
            shipping_postal_code=addr.postal_code,
            subtotal=Decimal('70.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('100.00'),
            order_status='confirmed',
            payment_status='paid',
        )

        order_item = OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            product_price=self.product.effective_price,
            quantity=2,
            unit=self.product.unit,
            total_price=Decimal('70.00'),
        )

        # Verify historical snapshot integrity
        self.assertEqual(order.shipping_city, 'Pune')
        self.assertEqual(order_item.product_name, 'Fresh Organic Spinach')
        self.assertEqual(order.total_amount, Decimal('100.00'))

        # Customer changes address later
        addr.city = 'Mumbai'
        addr.save()

        # Order snapshot remains unchanged
        order.refresh_from_db()
        self.assertEqual(order.shipping_city, 'Pune')

    def test_payment_tracking(self):
        """Test Payment creation and multiple attempts for an order."""
        order = Order.objects.create(
            user=self.user,
            order_number='FV-20261125-1002',
            shipping_full_name='Rahul Sharma',
            shipping_phone_number='9876543210',
            shipping_address_line_1='Flat 402',
            shipping_city='Pune',
            shipping_state='Maharashtra',
            shipping_postal_code='411045',
            subtotal=Decimal('50.00'),
            total_amount=Decimal('50.00'),
        )

        # Failed attempt 1
        payment1 = Payment.objects.create(
            order=order,
            payment_method='UPI',
            transaction_id='TXN_FAIL_001',
            amount=Decimal('50.00'),
            payment_status='failed',
        )

        # Successful attempt 2
        payment2 = Payment.objects.create(
            order=order,
            payment_method='UPI',
            transaction_id='TXN_SUCCESS_002',
            amount=Decimal('50.00'),
            payment_status='successful',
        )

        self.assertEqual(order.payments.count(), 2)
        self.assertEqual(payment1.payment_status, 'failed')
        self.assertEqual(payment2.payment_status, 'successful')
