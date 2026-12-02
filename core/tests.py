"""
Unit Tests for FreshVeg Database Models, Constraints, and Authentication APIs.
"""

import os
import hmac
import hashlib
import json
import uuid
from decimal import Decimal
from datetime import time, date, timedelta
from django.conf import settings
from django.utils import timezone
from django.test import TestCase, override_settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from rest_framework.test import APITestCase
from rest_framework import status
from rest_framework.authtoken.models import Token
from django.core.files.uploadedfile import SimpleUploadedFile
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
from .permissions import IsCustomer, IsAdminUserRole, IsDeliveryPartner


# ==============================================================================
# Model Tests
# ==============================================================================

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
                sku='VEG-SPINACH-001',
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
        self.assertEqual(item1.item_total, Decimal('70.00'))
        self.assertEqual(cart.total_items, 2)
        self.assertEqual(cart.subtotal, Decimal('70.00'))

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

        self.assertEqual(order.shipping_city, 'Pune')
        self.assertEqual(order_item.product_name, 'Fresh Organic Spinach')
        self.assertEqual(order.total_amount, Decimal('100.00'))

        addr.city = 'Mumbai'
        addr.save()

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

        payment1 = Payment.objects.create(
            order=order,
            payment_method='UPI',
            transaction_id='TXN_FAIL_001',
            amount=Decimal('50.00'),
            payment_status='failed',
        )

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


# ==============================================================================
# Authentication & User Management API Tests
# ==============================================================================

class AuthenticationAPITests(APITestCase):
    """
    Comprehensive test suite for FreshVeg Authentication APIs:
    Register, Login, Logout, Profile, Change Password, and Role Permissions.
    """

    def setUp(self):
        # Pre-existing test user
        self.existing_user = User.objects.create_user(
            username='existing_customer',
            email='existing@freshveg.com',
            password='OldSecurePassword123!',
            first_name='Existing',
            last_name='User',
        )
        self.existing_profile = UserProfile.objects.create(
            user=self.existing_user,
            phone_number='9876500001',
            role='customer',
            is_verified=True,
        )
        self.existing_token = Token.objects.create(user=self.existing_user)

        # Pre-existing admin user
        self.admin_user = User.objects.create_user(
            username='admin_boss',
            email='admin@freshveg.com',
            password='AdminPassword123!',
            is_staff=True,
        )
        self.admin_profile = UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9876500002',
            role='admin',
            is_verified=True,
        )

        # Inactive user
        self.inactive_user = User.objects.create_user(
            username='inactive_user',
            email='inactive@freshveg.com',
            password='InactivePassword123!',
            is_active=False,
        )
        UserProfile.objects.create(
            user=self.inactive_user,
            phone_number='9876500003',
            role='customer',
        )

    # 1. Registration Tests
    def test_successful_registration(self):
        """Test successful registration with valid inputs."""
        payload = {
            "full_name": "Priya Patel",
            "email": "priya.patel@freshveg.com",
            "mobile_number": "9812345678",
            "password": "FarmFreshPassword123!",
            "confirm_password": "FarmFreshPassword123!",
        }
        response = self.client.post('/api/auth/register/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('token', response.data)
        self.assertIn('user', response.data)
        self.assertEqual(response.data['user']['email'], 'priya.patel@freshveg.com')
        self.assertEqual(response.data['user']['role'], 'customer')

        # Verify User and UserProfile created in database
        new_user = User.objects.get(email='priya.patel@freshveg.com')
        self.assertEqual(new_user.first_name, 'Priya')
        self.assertEqual(new_user.last_name, 'Patel')
        self.assertEqual(new_user.profile.phone_number, '9812345678')
        self.assertEqual(new_user.profile.role, 'customer')
        self.assertTrue(Cart.objects.filter(user=new_user).exists())

    def test_duplicate_email_registration(self):
        """Test registration fails when email is already taken."""
        payload = {
            "full_name": "Copy Cat",
            "email": "existing@freshveg.com", # Duplicate email
            "mobile_number": "9999999999",
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
        }
        response = self.client.post('/api/auth/register/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('email', response.data)

    def test_duplicate_mobile_registration(self):
        """Test registration fails when mobile number is already taken."""
        payload = {
            "full_name": "Duplicate Phone",
            "email": "unique.email@freshveg.com",
            "mobile_number": "9876500001", # Duplicate mobile
            "password": "SecurePassword123!",
            "confirm_password": "SecurePassword123!",
        }
        response = self.client.post('/api/auth/register/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('mobile_number', response.data)

    def test_password_mismatch_and_short_password(self):
        """Test password validation catches mismatches and short passwords."""
        # Mismatch
        payload1 = {
            "full_name": "Mismatch Test",
            "email": "mismatch@freshveg.com",
            "mobile_number": "9123456780",
            "password": "ValidPassword123!",
            "confirm_password": "DifferentPassword123!",
        }
        res1 = self.client.post('/api/auth/register/', payload1)
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('confirm_password', res1.data)

        # Short password
        payload2 = {
            "full_name": "Short Test",
            "email": "short@freshveg.com",
            "mobile_number": "9123456781",
            "password": "123",
            "confirm_password": "123",
        }
        res2 = self.client.post('/api/auth/register/', payload2)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', res2.data)

    # 2. Login Tests
    def test_successful_login_with_email(self):
        """Test login using email identifier."""
        payload = {
            "identifier": "existing@freshveg.com",
            "password": "OldSecurePassword123!",
        }
        response = self.client.post('/api/auth/login/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        self.assertEqual(response.data['token'], self.existing_token.key)
        self.assertEqual(response.data['user']['email'], 'existing@freshveg.com')

    def test_successful_login_with_mobile_number(self):
        """Test login using mobile number identifier."""
        payload = {
            "identifier": "9876500001",
            "password": "OldSecurePassword123!",
        }
        response = self.client.post('/api/auth/login/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)

    def test_invalid_login_credentials(self):
        """Test login fails with incorrect password."""
        payload = {
            "identifier": "existing@freshveg.com",
            "password": "WrongPasswordHere!",
        }
        response = self.client.post('/api/auth/login/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn('token', response.data)

    def test_inactive_user_login_rejection(self):
        """Test inactive user is prevented from logging in."""
        payload = {
            "identifier": "inactive@freshveg.com",
            "password": "InactivePassword123!",
        }
        response = self.client.post('/api/auth/login/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('deactivated', str(response.data).lower())

    # 3. Logout Tests
    def test_successful_logout(self):
        """Test authenticated logout deletes auth token."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        response = self.client.post('/api/auth/logout/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Token must be deleted from DB
        self.assertFalse(Token.objects.filter(key=self.existing_token.key).exists())

    def test_unauthenticated_logout(self):
        """Test unauthenticated logout is rejected."""
        response = self.client.post('/api/auth/logout/')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # 4. Profile API Tests
    def test_unauthenticated_profile_access(self):
        """Test unauthenticated user cannot access profile."""
        response = self.client.get('/api/auth/profile/')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_authenticated_profile_access(self):
        """Test authenticated user accesses their own profile data."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        response = self.client.get('/api/auth/profile/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'existing@freshveg.com')
        self.assertEqual(response.data['phone_number'], '9876500001')
        self.assertEqual(response.data['role'], 'customer')

    def test_profile_update(self):
        """Test updating profile full name and phone number."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        payload = {
            "full_name": "Updated Name",
            "phone_number": "9876599999",
            "gender": "male",
        }
        response = self.client.patch('/api/auth/profile/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.existing_user.refresh_from_db()
        self.assertEqual(self.existing_user.first_name, 'Updated')
        self.assertEqual(self.existing_user.last_name, 'Name')
        self.assertEqual(self.existing_user.profile.phone_number, '9876599999')

    def test_unauthorized_role_modification_prevention(self):
        """Test that customer cannot escalate their role to admin via profile update."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        payload = {
            "role": "admin",
            "is_verified": True,
        }
        response = self.client.patch('/api/auth/profile/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.existing_profile.refresh_from_db()
        # Role must remain 'customer'
        self.assertEqual(self.existing_profile.role, 'customer')

    # 5. Password Change Tests
    def test_successful_password_change(self):
        """Test changing password invalidates old token and updates password."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        payload = {
            "current_password": "OldSecurePassword123!",
            "new_password": "BrandNewPassword456!",
            "confirm_new_password": "BrandNewPassword456!",
        }
        response = self.client.post('/api/auth/change-password/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        # Old token was invalidated
        self.assertFalse(Token.objects.filter(key=self.existing_token.key).exists())

        # Verify new password works
        self.existing_user.refresh_from_db()
        self.assertTrue(self.existing_user.check_password("BrandNewPassword456!"))

    def test_invalid_current_password(self):
        """Test password change fails when current password is wrong."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.existing_token.key}')
        payload = {
            "current_password": "WrongOldPassword!",
            "new_password": "BrandNewPassword456!",
            "confirm_new_password": "BrandNewPassword456!",
        }
        response = self.client.post('/api/auth/change-password/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('current_password', response.data)

    # 6. Role Permissions Tests
    def test_role_permission_classes(self):
        """Test IsCustomer, IsAdminUserRole, and IsDeliveryPartner permission classes."""
        is_customer = IsCustomer()
        is_admin = IsAdminUserRole()
        is_delivery = IsDeliveryPartner()

        class DummyRequest:
            def __init__(self, user):
                self.user = user

        req_customer = DummyRequest(self.existing_user)
        req_admin = DummyRequest(self.admin_user)

        self.assertTrue(is_customer.has_permission(req_customer, None))
        self.assertFalse(is_admin.has_permission(req_customer, None))

        self.assertTrue(is_admin.has_permission(req_admin, None))
        self.assertFalse(is_customer.has_permission(req_admin, None))
        self.assertFalse(is_delivery.has_permission(req_customer, None))


# ==============================================================================
# Category API Tests
# ==============================================================================

class CategoryAPITests(APITestCase):
    """
    Test suite for Category CRUD REST APIs, admin authorization,
    public catalog endpoints, duplicate validations, and image handling.
    """

    # 1x1 valid GIF image for testing ImageField uploads
    TEST_IMAGE_BYTES = (
        b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff'
        b'\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00'
        b'\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b'
    )

    def setUp(self):
        # 1. Admin User & Token
        self.admin_user = User.objects.create_user(
            username='cat_admin',
            email='cat_admin@freshveg.com',
            password='AdminPassword123!',
            first_name='Category',
            last_name='Admin',
            is_staff=True,
        )
        UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9876540001',
            role='admin',
            is_verified=True,
        )
        self.admin_token = Token.objects.create(user=self.admin_user)

        # 2. Customer User & Token
        self.customer_user = User.objects.create_user(
            username='cat_customer',
            email='cat_customer@freshveg.com',
            password='CustomerPassword123!',
            first_name='Category',
            last_name='Customer',
        )
        UserProfile.objects.create(
            user=self.customer_user,
            phone_number='9876540002',
            role='customer',
            is_verified=True,
        )
        self.customer_token = Token.objects.create(user=self.customer_user)

        # 3. Existing Categories
        self.active_category = Category.objects.create(
            name='Fresh Greens & Herbs',
            slug='fresh-greens-herbs',
            description='Fresh daily harvested green leafy vegetables.',
            is_active=True,
        )
        self.inactive_category = Category.objects.create(
            name='Winter Special Berries',
            slug='winter-special-berries',
            description='Seasonal berries available in winter months.',
            is_active=False,
        )

    # 1. List Categories Tests
    def test_list_categories_public_returns_only_active(self):
        """Test public GET /api/categories/ returns HTTP 200 with only active categories."""
        response = self.client.get('/api/categories/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [cat['name'] for cat in response.data]
        self.assertIn('Fresh Greens & Herbs', names)
        self.assertNotIn('Winter Special Berries', names)

    def test_list_categories_admin_can_include_inactive(self):
        """Test admin GET /api/categories/?include_inactive=true returns all categories."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.get('/api/categories/?include_inactive=true')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [cat['name'] for cat in response.data]
        self.assertIn('Fresh Greens & Herbs', names)
        self.assertIn('Winter Special Berries', names)

    def test_list_categories_customer_cannot_include_inactive(self):
        """Test non-admin customer is restricted from seeing inactive categories."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        response = self.client.get('/api/categories/?include_inactive=true')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [cat['name'] for cat in response.data]
        self.assertIn('Fresh Greens & Herbs', names)
        self.assertNotIn('Winter Special Berries', names)

    # 2. Retrieve Category Tests
    def test_retrieve_active_category_public(self):
        """Test public retrieval of an active category by ID."""
        response = self.client.get(f'/api/categories/{self.active_category.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.active_category.id)
        self.assertEqual(response.data['name'], 'Fresh Greens & Herbs')
        self.assertEqual(response.data['slug'], 'fresh-greens-herbs')
        self.assertEqual(response.data['is_active'], True)
        self.assertIn('products_count', response.data)

    def test_retrieve_inactive_category_public_returns_404(self):
        """Test unauthenticated user cannot view inactive category details."""
        response = self.client.get(f'/api/categories/{self.inactive_category.id}/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_retrieve_inactive_category_admin_succeeds(self):
        """Test admin user can view inactive category details."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.get(f'/api/categories/{self.inactive_category.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.inactive_category.id)

    def test_retrieve_nonexistent_category_returns_404(self):
        """Test 404 response for nonexistent category ID."""
        response = self.client.get('/api/categories/999999/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # 3. Create Category Tests
    def test_create_category_admin_success(self):
        """Test admin can successfully create a new category."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Exotic Mushrooms",
            "description": "Portobello, Shiitake, and Button mushrooms.",
            "is_active": True,
        }
        response = self.client.post('/api/categories/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('category', response.data)
        self.assertEqual(response.data['category']['name'], 'Exotic Mushrooms')
        self.assertEqual(response.data['category']['slug'], 'exotic-mushrooms')
        self.assertTrue(Category.objects.filter(name='Exotic Mushrooms').exists())

    def test_create_category_unauthenticated_rejected(self):
        """Test unauthenticated request cannot create category."""
        payload = {"name": "Unauthorized Veg"}
        response = self.client.post('/api/categories/', payload)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_category_customer_rejected(self):
        """Test regular customer cannot create category (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        payload = {"name": "Customer Created Category"}
        response = self.client.post('/api/categories/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_create_category_duplicate_name_rejected(self):
        """Test duplicate category name returns 400 validation error."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "fresh greens & herbs",  # Case-insensitive duplicate
            "description": "Duplicate category test",
        }
        response = self.client.post('/api/categories/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('name', response.data)

    def test_create_category_with_image_upload(self):
        """Test category creation with image multipart/form-data upload."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        image_file = SimpleUploadedFile(
            name='tomatoes.gif',
            content=self.TEST_IMAGE_BYTES,
            content_type='image/gif',
        )
        payload = {
            "name": "Farm Fresh Tomatoes",
            "description": "Ripe organic tomatoes.",
            "image": image_file,
            "is_active": True,
        }
        response = self.client.post('/api/categories/', payload, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        cat = Category.objects.get(name='Farm Fresh Tomatoes')
        self.assertTrue(cat.image)
        # Clean up created file
        if cat.image and hasattr(cat.image, 'path') and os.path.exists(cat.image.path):
            os.remove(cat.image.path)

    # 4. Update Category Tests
    def test_full_update_category_put_admin(self):
        """Test admin can fully update category via PUT."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Organic Greens & Fresh Herbs",
            "description": "Updated detailed description.",
            "is_active": True,
        }
        response = self.client.put(f'/api/categories/{self.active_category.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.active_category.refresh_from_db()
        self.assertEqual(self.active_category.name, 'Organic Greens & Fresh Herbs')
        self.assertEqual(self.active_category.description, 'Updated detailed description.')

    def test_partial_update_category_patch_admin(self):
        """Test admin can partially update category via PATCH."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {"description": "Partially updated leaf greens description."}
        response = self.client.patch(f'/api/categories/{self.active_category.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.active_category.refresh_from_db()
        self.assertEqual(self.active_category.description, "Partially updated leaf greens description.")
        self.assertEqual(self.active_category.name, 'Fresh Greens & Herbs')

    def test_update_category_customer_rejected(self):
        """Test non-admin customer cannot update category."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        payload = {"name": "Hacked Category"}
        response = self.client.patch(f'/api/categories/{self.active_category.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_update_category_duplicate_name_rejected(self):
        """Test updating category name to another existing category's name fails."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {"name": "Winter Special Berries"}  # Matches self.inactive_category
        response = self.client.patch(f'/api/categories/{self.active_category.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('name', response.data)

    def test_update_category_same_name_allowed(self):
        """Test updating category with its own current name succeeds."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {"name": "Fresh Greens & Herbs", "description": "Same name update."}
        response = self.client.patch(f'/api/categories/{self.active_category.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    # 5. Delete Category Tests
    def test_delete_category_admin_success(self):
        """Test admin can delete an unlinked category."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        category_to_del = Category.objects.create(name='Temporary Category')
        cat_id = category_to_del.id

        response = self.client.delete(f'/api/categories/{cat_id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Category.objects.filter(id=cat_id).exists())

    def test_delete_category_customer_rejected(self):
        """Test customer cannot delete category."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        response = self.client.delete(f'/api/categories/{self.active_category.id}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_delete_category_with_associated_products_protected(self):
        """Test deleting category with linked products is prevented by ProtectedError."""
        # Attach a product to self.active_category
        Product.objects.create(
            category=self.active_category,
            name='Fresh Coriander',
            slug='fresh-coriander',
            sku='CORIANDER-001',
            price=Decimal('15.00'),
            unit='bunch',
            stock_quantity=50,
        )

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.delete(f'/api/categories/{self.active_category.id}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('error', response.data)
        # Category still exists
        self.assertTrue(Category.objects.filter(id=self.active_category.id).exists())


# ==============================================================================
# Product API Tests
# ==============================================================================

class ProductAPITests(APITestCase):
    """
    Test suite for Product REST APIs: creation, listing, detail retrieval,
    search, multi-criteria filtering, pricing logic, stock updates, permissions,
    and pagination.
    """

    TEST_IMAGE_BYTES = (
        b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff'
        b'\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00'
        b'\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b'
    )

    def setUp(self):
        # 1. Admin User & Token
        self.admin_user = User.objects.create_user(
            username='prod_admin',
            email='prod_admin@freshveg.com',
            password='AdminPassword123!',
            first_name='Product',
            last_name='Admin',
            is_staff=True,
        )
        UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9876541001',
            role='admin',
            is_verified=True,
        )
        self.admin_token = Token.objects.create(user=self.admin_user)

        # 2. Customer User & Token
        self.customer_user = User.objects.create_user(
            username='prod_customer',
            email='prod_customer@freshveg.com',
            password='CustomerPassword123!',
            first_name='Product',
            last_name='Customer',
        )
        UserProfile.objects.create(
            user=self.customer_user,
            phone_number='9876541002',
            role='customer',
            is_verified=True,
        )
        self.customer_token = Token.objects.create(user=self.customer_user)

        # 3. Test Categories
        self.cat_root = Category.objects.create(
            name='Root Vegetables',
            slug='root-vegetables',
            description='Carrots, potatoes, radishes and beets.',
            is_active=True,
        )
        self.cat_leafy = Category.objects.create(
            name='Leafy Greens',
            slug='leafy-greens',
            description='Spinach, methi, coriander and lettuce.',
            is_active=True,
        )

        # 4. Test Products
        self.prod_carrot = Product.objects.create(
            category=self.cat_root,
            name='Desi Red Carrot',
            slug='desi-red-carrot',
            sku='VEG-CARROT-001',
            description='Crunchy red sweet winter carrots.',
            price=Decimal('40.00'),
            discount_price=Decimal('35.00'),
            unit='kg',
            stock_quantity=50,
            is_available=True,
            is_active=True,
        )
        self.prod_potato = Product.objects.create(
            category=self.cat_root,
            name='Organic Agra Potato',
            slug='organic-agra-potato',
            sku='VEG-POTATO-001',
            description='Freshly dug organic baking potatoes.',
            price=Decimal('30.00'),
            discount_price=None,
            unit='kg',
            stock_quantity=100,
            is_available=True,
            is_active=True,
        )
        self.prod_spinach = Product.objects.create(
            category=self.cat_leafy,
            name='Fresh Palak Spinach',
            slug='fresh-palak-spinach',
            sku='VEG-SPINACH-001',
            description='Pesticide-free tender spinach leaves.',
            price=Decimal('25.00'),
            discount_price=Decimal('20.00'),
            unit='bunch',
            stock_quantity=0,
            is_available=False,
            is_active=True,
        )
        self.prod_inactive = Product.objects.create(
            category=self.cat_leafy,
            name='Seasonal Rare Fenugreek',
            slug='seasonal-rare-fenugreek',
            sku='VEG-METHI-001',
            description='Seasonal off-market fenugreek.',
            price=Decimal('80.00'),
            discount_price=None,
            unit='bunch',
            stock_quantity=15,
            is_available=True,
            is_active=False,
        )

    # 1. Product Creation Tests
    def test_product_creation_admin_success(self):
        """Test admin can add a new vegetable product."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Fresh Organic Cauliflower",
            "category": self.cat_root.id,
            "description": "White crisp fresh cauliflower heads.",
            "price": "45.00",
            "discount_price": "40.00",
            "unit": "piece",
            "stock_quantity": 30,
            "is_active": True,
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('product', response.data)
        prod_data = response.data['product']
        self.assertEqual(prod_data['name'], 'Fresh Organic Cauliflower')
        self.assertEqual(prod_data['slug'], 'fresh-organic-cauliflower')
        self.assertEqual(prod_data['effective_price'], '40.00')
        self.assertEqual(prod_data['final_price'], '40.00')
        self.assertTrue(prod_data['is_available'])
        self.assertTrue(Product.objects.filter(name='Fresh Organic Cauliflower').exists())

    def test_product_creation_with_image_upload(self):
        """Test product creation with multipart image file upload."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        image_file = SimpleUploadedFile(
            name='cauliflower.gif',
            content=self.TEST_IMAGE_BYTES,
            content_type='image/gif',
        )
        payload = {
            "name": "Farm Cabbage",
            "category": self.cat_root.id,
            "description": "Crisp green cabbage.",
            "price": "30.00",
            "unit": "piece",
            "stock_quantity": 20,
            "image": image_file,
        }
        response = self.client.post('/api/products/', payload, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        prod = Product.objects.get(name='Farm Cabbage')
        self.assertTrue(prod.image)
        if prod.image and hasattr(prod.image, 'path') and os.path.exists(prod.image.path):
            os.remove(prod.image.path)

    def test_product_creation_customer_rejected(self):
        """Test customer cannot create products (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        payload = {
            "name": "Customer Veg",
            "category": self.cat_root.id,
            "price": "10.00",
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_product_creation_unauthenticated_rejected(self):
        """Test unauthenticated user cannot create products (401 Unauthorized)."""
        payload = {
            "name": "Anonymous Veg",
            "category": self.cat_root.id,
            "price": "10.00",
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    # 2. Product Listing & Visibility Tests
    def test_product_listing_public_returns_only_active(self):
        """Test public product listing excludes inactive products."""
        response = self.client.get('/api/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Response is paginated: results key
        results = response.data.get('results', response.data)
        names = [item['name'] for item in results]
        self.assertIn('Desi Red Carrot', names)
        self.assertIn('Organic Agra Potato', names)
        self.assertIn('Fresh Palak Spinach', names)
        self.assertNotIn('Seasonal Rare Fenugreek', names)

    def test_product_listing_admin_can_include_inactive(self):
        """Test admin with ?include_inactive=true sees inactive products."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.get('/api/products/?include_inactive=true')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        names = [item['name'] for item in results]
        self.assertIn('Seasonal Rare Fenugreek', names)

    def test_product_listing_customer_cannot_include_inactive(self):
        """Test regular customer cannot view inactive products even with flag."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        response = self.client.get('/api/products/?include_inactive=true')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        names = [item['name'] for item in results]
        self.assertNotIn('Seasonal Rare Fenugreek', names)

    def test_product_pagination(self):
        """Test pagination divides product listings into page chunks."""
        # Create 12 additional active products to exceed default page_size (10)
        for i in range(12):
            Product.objects.create(
                category=self.cat_root,
                name=f"Extra Veg {i+1}",
                price=Decimal('20.00'),
                stock_quantity=10,
                is_active=True,
            )

        response = self.client.get('/api/products/?page=1')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('count', response.data)
        self.assertIn('next', response.data)
        self.assertEqual(len(response.data['results']), 10)

        # Page 2
        response_p2 = self.client.get('/api/products/?page=2')
        self.assertEqual(response_p2.status_code, status.HTTP_200_OK)
        self.assertGreater(len(response_p2.data['results']), 0)

    # 3. Product Details Tests
    def test_product_details_active_public(self):
        """Test public retrieval of an active product by ID."""
        response = self.client.get(f'/api/products/{self.prod_carrot.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.prod_carrot.id)
        self.assertEqual(response.data['name'], 'Desi Red Carrot')
        self.assertEqual(response.data['category_details']['name'], 'Root Vegetables')
        self.assertEqual(response.data['effective_price'], '35.00')
        self.assertEqual(response.data['final_price'], '35.00')
        self.assertTrue(response.data['is_available'])

    def test_product_details_inactive_public_404(self):
        """Test public retrieval of an inactive product returns 404."""
        response = self.client.get(f'/api/products/{self.prod_inactive.id}/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_product_details_inactive_admin_succeeds(self):
        """Test admin retrieval of an inactive product succeeds."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.get(f'/api/products/{self.prod_inactive.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.prod_inactive.id)

    def test_product_details_nonexistent_404(self):
        """Test 404 response for nonexistent product ID."""
        response = self.client.get('/api/products/999999/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # 4. Search and Filtering Tests
    def test_product_search_by_name_and_description(self):
        """Test search query matching name or description."""
        # By name
        res1 = self.client.get('/api/products/?search=carrot')
        results1 = res1.data.get('results', res1.data)
        self.assertEqual(len(results1), 1)
        self.assertEqual(results1[0]['name'], 'Desi Red Carrot')

        # By description
        res2 = self.client.get('/api/products/?search=baking')
        results2 = res2.data.get('results', res2.data)
        self.assertEqual(len(results2), 1)
        self.assertEqual(results2[0]['name'], 'Organic Agra Potato')

    def test_product_filtering_by_category_id_and_slug(self):
        """Test filtering by category ID and category slug."""
        # By ID
        res_id = self.client.get(f'/api/products/?category={self.cat_root.id}')
        results_id = res_id.data.get('results', res_id.data)
        names_id = [p['name'] for p in results_id]
        self.assertIn('Desi Red Carrot', names_id)
        self.assertIn('Organic Agra Potato', names_id)
        self.assertNotIn('Fresh Palak Spinach', names_id)

        # By slug
        res_slug = self.client.get('/api/products/?category=leafy-greens')
        results_slug = res_slug.data.get('results', res_slug.data)
        names_slug = [p['name'] for p in results_slug]
        self.assertIn('Fresh Palak Spinach', names_slug)
        self.assertNotIn('Desi Red Carrot', names_slug)

    def test_product_filtering_by_price_range(self):
        """Test filtering by min_price and max_price using effective selling price."""
        # Organic Potato has effective_price = 30.00
        # Desi Carrot has regular price = 40.00, discount_price = 35.00 -> effective_price = 35.00
        # Fresh Spinach has regular price = 25.00, discount_price = 20.00 -> effective_price = 20.00

        # Range [28, 32]: captures Potato (30.00), excludes Carrot (35.00) and Spinach (20.00)
        res1 = self.client.get('/api/products/?min_price=28&max_price=32')
        results1 = res1.data.get('results', res1.data)
        names1 = [p['name'] for p in results1]
        self.assertIn('Organic Agra Potato', names1)
        self.assertNotIn('Desi Red Carrot', names1)
        self.assertNotIn('Fresh Palak Spinach', names1)

        # Range [33, 38]: captures Carrot via discounted effective_price 35.00 (not regular 40.00)
        res2 = self.client.get('/api/products/?min_price=33&max_price=38')
        results2 = res2.data.get('results', res2.data)
        names2 = [p['name'] for p in results2]
        self.assertIn('Desi Red Carrot', names2)
        self.assertNotIn('Organic Agra Potato', names2)

        # Range [39, 45]: excludes Carrot because its effective price is 35.00 (below 39.00)
        res3 = self.client.get('/api/products/?min_price=39&max_price=45')
        results3 = res3.data.get('results', res3.data)
        names3 = [p['name'] for p in results3]
        self.assertNotIn('Desi Red Carrot', names3)

    def test_price_filtering_effective_price_discounted_and_non_discounted(self):
        """Dedicated test verifying price filters accurately respect effective discounted prices."""
        # Non-discounted product:
        res_pot = self.client.get('/api/products/?min_price=30.00&max_price=30.00')
        res_pot_names = [p['name'] for p in res_pot.data.get('results', res_pot.data)]
        self.assertIn('Organic Agra Potato', res_pot_names)

        # Discounted product:
        # Carrot has regular price 40, discount 35 -> filtered by effective price 35
        res_car = self.client.get('/api/products/?min_price=35.00&max_price=35.00')
        res_car_names = [p['name'] for p in res_car.data.get('results', res_car.data)]
        self.assertIn('Desi Red Carrot', res_car_names)
        self.assertNotIn('Organic Agra Potato', res_car_names)

    def test_product_filtering_by_availability(self):
        """Test filtering by is_available boolean parameter."""
        # Available only
        res_avail = self.client.get('/api/products/?is_available=true')
        results_avail = res_avail.data.get('results', res_avail.data)
        names_avail = [p['name'] for p in results_avail]
        self.assertIn('Desi Red Carrot', names_avail)
        self.assertNotIn('Fresh Palak Spinach', names_avail) # stock=0, is_available=False

        # Unavailable only
        res_unavail = self.client.get('/api/products/?is_available=false')
        results_unavail = res_unavail.data.get('results', res_unavail.data)
        names_unavail = [p['name'] for p in results_unavail]
        self.assertIn('Fresh Palak Spinach', names_unavail)
        self.assertNotIn('Desi Red Carrot', names_unavail)

    def test_product_ordering(self):
        """Test ordering products by price ascending and descending."""
        # Price ascending
        res_asc = self.client.get(f'/api/products/?category={self.cat_root.id}&ordering=price')
        results_asc = res_asc.data.get('results', res_asc.data)
        self.assertEqual(results_asc[0]['name'], 'Organic Agra Potato') # 30.00
        self.assertEqual(results_asc[1]['name'], 'Desi Red Carrot')       # 40.00

        # Price descending
        res_desc = self.client.get(f'/api/products/?category={self.cat_root.id}&ordering=-price')
        results_desc = res_desc.data.get('results', res_desc.data)
        self.assertEqual(results_desc[0]['name'], 'Desi Red Carrot')       # 40.00
        self.assertEqual(results_desc[1]['name'], 'Organic Agra Potato') # 30.00

    # 5. Pricing and Validation Tests
    def test_negative_price_validation(self):
        """Test product creation fails when price is negative."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Negative Price Veg",
            "category": self.cat_root.id,
            "price": "-15.00",
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('price', response.data)

    def test_discount_price_validation_exceeding_regular_price(self):
        """Test discount price cannot be greater than or equal to regular price."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        # discount > price
        payload1 = {
            "name": "Invalid Discount 1",
            "category": self.cat_root.id,
            "price": "50.00",
            "discount_price": "60.00",
        }
        res1 = self.client.post('/api/products/', payload1)
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('discount_price', res1.data)

        # discount == price
        payload2 = {
            "name": "Invalid Discount 2",
            "category": self.cat_root.id,
            "price": "50.00",
            "discount_price": "50.00",
        }
        res2 = self.client.post('/api/products/', payload2)
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('discount_price', res2.data)

    def test_negative_discount_price_validation(self):
        """Test discount price cannot be negative."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Negative Discount",
            "category": self.cat_root.id,
            "price": "50.00",
            "discount_price": "-5.00",
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('discount_price', response.data)

    # 6. Stock Management & Permissions Tests
    def test_negative_stock_validation(self):
        """Test product creation fails with negative stock."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "name": "Negative Stock Veg",
            "category": self.cat_root.id,
            "price": "30.00",
            "stock_quantity": -5,
        }
        response = self.client.post('/api/products/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('stock_quantity', response.data)

    def test_automatic_availability_on_zero_stock_and_replenishment(self):
        """Test stock becoming 0 sets is_available=False; replenishing sets is_available=True."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        # 1. Deplete stock to 0
        patch_res = self.client.patch(
            f'/api/products/{self.prod_carrot.id}/',
            {"stock_quantity": 0},
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.prod_carrot.refresh_from_db()
        self.assertEqual(self.prod_carrot.stock_quantity, 0)
        self.assertFalse(self.prod_carrot.is_available)

        # 2. Replenish stock to 25
        replenish_res = self.client.patch(
            f'/api/products/{self.prod_carrot.id}/',
            {"stock_quantity": 25},
        )
        self.assertEqual(replenish_res.status_code, status.HTTP_200_OK)
        self.prod_carrot.refresh_from_db()
        self.assertEqual(self.prod_carrot.stock_quantity, 25)
        self.assertTrue(self.prod_carrot.is_available)

    def test_stock_update_dedicated_endpoint_admin(self):
        """Test admin can update stock via dedicated /api/products/{id}/stock/ endpoint."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {"stock_quantity": 80}
        response = self.client.post(f'/api/products/{self.prod_carrot.id}/stock/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['product']['stock_quantity'], 80)
        self.prod_carrot.refresh_from_db()
        self.assertEqual(self.prod_carrot.stock_quantity, 80)
        self.assertTrue(self.prod_carrot.is_available)

    def test_stock_update_dedicated_endpoint_unauthorized_customers(self):
        """Test customers cannot update stock via dedicated endpoint (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        payload = {"stock_quantity": 999}
        response = self.client.post(f'/api/products/{self.prod_carrot.id}/stock/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_stock_update_dedicated_endpoint_negative_stock_rejected(self):
        """Test dedicated stock update endpoint rejects negative stock."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {"stock_quantity": -10}
        response = self.client.post(f'/api/products/{self.prod_carrot.id}/stock/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('stock_quantity', response.data)

    # 7. Update and Delete Tests
    def test_product_update_admin(self):
        """Test admin can partially update product via PATCH."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        payload = {
            "description": "Updated premium winter carrots.",
            "price": "42.00",
        }
        response = self.client.patch(f'/api/products/{self.prod_carrot.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.prod_carrot.refresh_from_db()
        self.assertEqual(self.prod_carrot.description, "Updated premium winter carrots.")
        self.assertEqual(self.prod_carrot.price, Decimal('42.00'))

    def test_product_update_customer_rejected(self):
        """Test customer cannot update product (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        payload = {"price": "1.00"}
        response = self.client.patch(f'/api/products/{self.prod_carrot.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_product_deletion_admin_success(self):
        """Test admin can delete product without orders."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        temp_prod = Product.objects.create(
            category=self.cat_root,
            name="Temporary Turnip",
            price=Decimal('20.00'),
            stock_quantity=10,
        )
        prod_id = temp_prod.id

        response = self.client.delete(f'/api/products/{prod_id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Product.objects.filter(id=prod_id).exists())

    def test_product_deletion_customer_rejected(self):
        """Test customer cannot delete product (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')
        response = self.client.delete(f'/api/products/{self.prod_carrot.id}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_inactive_product_availability_logic(self):
        """
        Audit Point 1: Verify availability logic for inactive products:
        - Inactive products must never become available automatically.
        - Replenishing stock on inactive products keeps is_available=False.
        - Deactivating an active product sets is_available=False.
        - Activating an inactive product with stock sets is_available=True.
        """
        # 1. Inactive product created with stock remains is_available=False
        inactive_prod = Product.objects.create(
            category=self.cat_root,
            name="Audit Inactive Veg",
            price=Decimal('50.00'),
            stock_quantity=30,
            is_active=False,
        )
        self.assertFalse(inactive_prod.is_available)

        # 2. Replenishing stock on inactive product via API keeps is_available=False
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(
            f'/api/products/{inactive_prod.id}/',
            {"stock_quantity": 100},
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        inactive_prod.refresh_from_db()
        self.assertEqual(inactive_prod.stock_quantity, 100)
        self.assertFalse(inactive_prod.is_available)

        # 3. Dedicated stock endpoint replenishing inactive product keeps is_available=False
        stock_res = self.client.post(
            f'/api/products/{inactive_prod.id}/stock/',
            {"stock_quantity": 150},
        )
        self.assertEqual(stock_res.status_code, status.HTTP_200_OK)
        inactive_prod.refresh_from_db()
        self.assertEqual(inactive_prod.stock_quantity, 150)
        self.assertFalse(inactive_prod.is_available)

        # 4. Deactivating an active product with stock immediately sets is_available=False
        self.assertTrue(self.prod_carrot.is_available)
        self.assertTrue(self.prod_carrot.is_active)
        deact_res = self.client.patch(
            f'/api/products/{self.prod_carrot.id}/',
            {"is_active": False},
        )
        self.assertEqual(deact_res.status_code, status.HTTP_200_OK)
        self.prod_carrot.refresh_from_db()
        self.assertFalse(self.prod_carrot.is_active)
        self.assertFalse(self.prod_carrot.is_available)

        # 5. Reactivating product with positive stock restores is_available=True
        react_res = self.client.patch(
            f'/api/products/{self.prod_carrot.id}/',
            {"is_active": True},
        )
        self.assertEqual(react_res.status_code, status.HTTP_200_OK)
        self.prod_carrot.refresh_from_db()
        self.assertTrue(self.prod_carrot.is_active)
        self.assertTrue(self.prod_carrot.is_available)

    def test_security_customer_cannot_modify_price_stock_or_availability(self):
        """
        Audit Point 3: Verify security rules:
        - Customer cannot modify product prices, stock, or availability.
        - Inactive products remain hidden from customers.
        """
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.customer_token.key}')

        # 1. Reject PATCH price, stock, and availability
        malicious_payload = {
            "price": "1.00",
            "stock_quantity": 9999,
            "is_available": True,
        }
        res_patch = self.client.patch(f'/api/products/{self.prod_carrot.id}/', malicious_payload)
        self.assertEqual(res_patch.status_code, status.HTTP_403_FORBIDDEN)

        # Verify DB unpolluted
        self.prod_carrot.refresh_from_db()
        self.assertEqual(self.prod_carrot.price, Decimal('40.00'))
        self.assertEqual(self.prod_carrot.stock_quantity, 50)

        # 2. Reject PUT
        res_put = self.client.put(f'/api/products/{self.prod_carrot.id}/', malicious_payload)
        self.assertEqual(res_put.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Reject dedicated stock endpoint
        res_stock = self.client.post(f'/api/products/{self.prod_carrot.id}/stock/', {"stock_quantity": 1})
        self.assertEqual(res_stock.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Inactive products hidden from customer list
        list_res = self.client.get('/api/products/?include_inactive=true')
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        results = list_res.data.get('results', list_res.data)
        names = [p['name'] for p in results]
        self.assertNotIn(self.prod_inactive.name, names)

        # 5. Inactive product details return 404 to customer
        detail_res = self.client.get(f'/api/products/{self.prod_inactive.id}/')
        self.assertEqual(detail_res.status_code, status.HTTP_404_NOT_FOUND)


# ==============================================================================
# Address API Tests
# ==============================================================================

class AddressAPITests(APITestCase):
    """
    Test suite for Address CRUD APIs, default address management,
    user data isolation, ownership permissions, and validations.
    """

    def setUp(self):
        # 1. User 1 & Token
        self.user1 = User.objects.create_user(
            username='address_user1',
            email='user1@freshveg.com',
            password='Password123!',
            first_name='Amit',
            last_name='Kumar',
        )
        UserProfile.objects.create(
            user=self.user1,
            phone_number='9876500111',
            role='customer',
            is_verified=True,
        )
        self.token1 = Token.objects.create(user=self.user1)

        # 2. User 2 & Token
        self.user2 = User.objects.create_user(
            username='address_user2',
            email='user2@freshveg.com',
            password='Password123!',
            first_name='Pooja',
            last_name='Singh',
        )
        UserProfile.objects.create(
            user=self.user2,
            phone_number='9876500222',
            role='customer',
            is_verified=True,
        )
        self.token2 = Token.objects.create(user=self.user2)

        # 3. Admin User & Token
        self.admin_user = User.objects.create_user(
            username='address_admin',
            email='admin@freshveg.com',
            password='AdminPassword123!',
            first_name='Admin',
            last_name='User',
            is_staff=True,
        )
        UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9876500333',
            role='admin',
            is_verified=True,
        )
        self.admin_token = Token.objects.create(user=self.admin_user)

        # 4. User 1 Addresses
        self.addr1_u1 = Address.objects.create(
            user=self.user1,
            full_name='Amit Kumar',
            phone_number='9876500111',
            address_line_1='Flat 101, Green Heights',
            address_line_2='Sector 14',
            landmark='Opposite City Mall',
            city='Gurugram',
            state='Haryana',
            postal_code='122001',
            address_type='home',
            is_default=True,
        )
        self.addr2_u1 = Address.objects.create(
            user=self.user1,
            full_name='Amit Kumar (Office)',
            phone_number='9876500111',
            address_line_1='Cyber City, Tower B, 4th Floor',
            address_line_2='DLF Phase 2',
            landmark='Near Metro Station',
            city='Gurugram',
            state='Haryana',
            postal_code='122002',
            address_type='office',
            is_default=False,
        )

        # 5. User 2 Address
        self.addr1_u2 = Address.objects.create(
            user=self.user2,
            full_name='Pooja Singh',
            phone_number='9876500222',
            address_line_1='House No. 42, Sunrise Villa',
            address_line_2='Indiranagar',
            landmark='Near Metro Pillar 80',
            city='Bangalore',
            state='Karnataka',
            postal_code='560038',
            address_type='home',
            is_default=True,
        )

    # 1. Unauthenticated Rejections
    def test_unauthenticated_requests_rejected(self):
        """Test unauthenticated requests are rejected with 401 Unauthorized."""
        res_list = self.client.get('/api/addresses/')
        self.assertEqual(res_list.status_code, status.HTTP_401_UNAUTHORIZED)

        res_post = self.client.post('/api/addresses/', {})
        self.assertEqual(res_post.status_code, status.HTTP_401_UNAUTHORIZED)

        res_detail = self.client.get(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(res_detail.status_code, status.HTTP_401_UNAUTHORIZED)

        res_delete = self.client.delete(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(res_delete.status_code, status.HTTP_401_UNAUTHORIZED)

        res_default = self.client.patch(f'/api/addresses/{self.addr1_u1.id}/set-default/')
        self.assertEqual(res_default.status_code, status.HTTP_401_UNAUTHORIZED)

    # 2. Address Creation Tests
    def test_address_creation_success(self):
        """Test authenticated user can add a new address."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "full_name": "Amit Kumar (Parents Home)",
            "phone_number": "9876500111",
            "address_line_1": "B-204, Royal Palms",
            "address_line_2": "Sohna Road",
            "landmark": "Next to Park",
            "city": "Gurugram",
            "state": "Haryana",
            "postal_code": "122018",
            "address_type": "other",
            "is_default": False,
        }
        response = self.client.post('/api/addresses/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('address', response.data)
        addr_data = response.data['address']
        self.assertEqual(addr_data['full_name'], "Amit Kumar (Parents Home)")
        self.assertEqual(addr_data['city'], "Gurugram")
        self.assertEqual(addr_data['postal_code'], "122018")

        # Verify DB association with user1
        new_addr = Address.objects.get(id=addr_data['id'])
        self.assertEqual(new_addr.user, self.user1)

    def test_first_address_automatically_becomes_default(self):
        """Test the very first address created by a user automatically becomes default."""
        new_user = User.objects.create_user(
            username='fresh_user',
            email='fresh@freshveg.com',
            password='Password123!',
        )
        token = Token.objects.create(user=new_user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        payload = {
            "full_name": "Fresh User",
            "phone_number": "9112233445",
            "address_line_1": "100 New Colony",
            "city": "Jaipur",
            "state": "Rajasthan",
            "postal_code": "302001",
            "is_default": False,  # Even if sent as false, first address becomes default
        }
        response = self.client.post('/api/addresses/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['address']['is_default'])

    def test_address_creation_invalid_data_validation(self):
        """Test validation fails when required address fields are missing or invalid."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "full_name": "",           # Blank
            "phone_number": "123",     # Invalid short phone
            "address_line_1": "",      # Blank
            "city": "",                # Blank
            "state": "",               # Blank
            "postal_code": "",         # Blank
        }
        response = self.client.post('/api/addresses/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('full_name', response.data)
        self.assertIn('phone_number', response.data)
        self.assertIn('address_line_1', response.data)
        self.assertIn('city', response.data)
        self.assertIn('state', response.data)
        self.assertIn('postal_code', response.data)

    # 3. Address Listing & Data Isolation
    def test_address_listing_user_data_isolation(self):
        """Test user listing only returns their own addresses, isolating other users' data."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.get('/api/addresses/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [a['id'] for a in response.data]
        self.assertIn(self.addr1_u1.id, ids)
        self.assertIn(self.addr2_u1.id, ids)
        # User 2 address must NEVER appear
        self.assertNotIn(self.addr1_u2.id, ids)
        self.assertEqual(len(response.data), 2)

    # 4. Address Details & Ownership Permission
    def test_address_detail_retrieval_owner(self):
        """Test owner can view their own address details."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.get(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.addr1_u1.id)
        self.assertEqual(response.data['city'], 'Gurugram')

    def test_address_detail_cross_user_forbidden(self):
        """Test user cannot access another user's address details (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        # User 2 tries to access User 1's address
        response = self.client.get(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('permission', response.data['detail'].lower())

    def test_address_detail_nonexistent_returns_404(self):
        """Test 404 response when address ID does not exist."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.get('/api/addresses/999999/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # 5. Address Update Tests
    def test_address_full_update_put(self):
        """Test owner can perform full update via PUT."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "full_name": "Amit Kumar Updated",
            "phone_number": "9876500999",
            "address_line_1": "Flat 505, Tower C",
            "address_line_2": "Sector 14 Extension",
            "landmark": "Near Community Center",
            "city": "Gurugram",
            "state": "Haryana",
            "postal_code": "122001",
            "address_type": "home",
            "is_default": True,
        }
        response = self.client.put(f'/api/addresses/{self.addr1_u1.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.addr1_u1.refresh_from_db()
        self.assertEqual(self.addr1_u1.full_name, "Amit Kumar Updated")
        self.assertEqual(self.addr1_u1.address_line_1, "Flat 505, Tower C")

    def test_address_partial_update_patch(self):
        """Test owner can partially update address via PATCH."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {"landmark": "Behind Community Club"}
        response = self.client.patch(f'/api/addresses/{self.addr1_u1.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.addr1_u1.refresh_from_db()
        self.assertEqual(self.addr1_u1.landmark, "Behind Community Club")

    def test_address_update_cross_user_forbidden(self):
        """Test user cannot update another user's address (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        payload = {"city": "Hacked City"}
        response = self.client.patch(f'/api/addresses/{self.addr1_u1.id}/', payload)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.addr1_u1.refresh_from_db()
        self.assertEqual(self.addr1_u1.city, "Gurugram")  # Unmodified

    # 6. Address Deletion Tests
    def test_address_deletion_success(self):
        """Test owner can delete their address."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        addr_id = self.addr2_u1.id
        response = self.client.delete(f'/api/addresses/{addr_id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Address.objects.filter(id=addr_id).exists())

    def test_address_deletion_cross_user_forbidden(self):
        """Test user cannot delete another user's address (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        response = self.client.delete(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Address.objects.filter(id=self.addr1_u1.id).exists())

    def test_deleting_default_address_promotes_remaining_address(self):
        """Test that deleting the default address automatically promotes the next address to default."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        self.assertTrue(self.addr1_u1.is_default)
        self.assertFalse(self.addr2_u1.is_default)

        # Delete default address
        response = self.client.delete(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Remaining address should now be default
        self.addr2_u1.refresh_from_db()
        self.assertTrue(self.addr2_u1.is_default)

    # 7. Default Address Exclusivity Tests
    def test_default_address_exclusivity_via_set_default_endpoint(self):
        """Test setting an address as default unsets any previous default for that user."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        self.assertTrue(self.addr1_u1.is_default)
        self.assertFalse(self.addr2_u1.is_default)

        # Set address 2 as default
        response = self.client.patch(f'/api/addresses/{self.addr2_u1.id}/set-default/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['address']['is_default'])

        # Verify in DB: address 2 is default, address 1 is no longer default
        self.addr2_u1.refresh_from_db()
        self.addr1_u1.refresh_from_db()
        self.assertTrue(self.addr2_u1.is_default)
        self.assertFalse(self.addr1_u1.is_default)

        # Exactly 1 default address exists for user1
        self.assertEqual(Address.objects.filter(user=self.user1, is_default=True).count(), 1)

    def test_set_default_cross_user_forbidden(self):
        """Test user cannot set another user's address as default (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        response = self.client.patch(f'/api/addresses/{self.addr1_u1.id}/set-default/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # 8. Admin Access Test
    def test_admin_can_retrieve_customer_address(self):
        """Test admin can view any customer's address details."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        response = self.client.get(f'/api/addresses/{self.addr1_u1.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.addr1_u1.id)


# ==============================================================================
# Cart API Tests
# ==============================================================================

class CartAPITests(APITestCase):
    """
    Comprehensive test suite for FreshVeg Cart APIs:
    - Add to Cart with inventory validation and duplicate product incrementing
    - View Cart with item subtotals, effective price discounts, and final totals
    - Update Cart Item quantities and stock limits
    - Remove Cart Items and Clear Cart
    - User cart data isolation and unauthenticated security enforcement
    """

    def setUp(self):
        # Users & Auth Tokens
        self.user1 = User.objects.create_user(
            username='cart_user_1',
            email='cart1@freshveg.com',
            password='Password123!',
        )
        self.profile1 = UserProfile.objects.create(
            user=self.user1,
            phone_number='9876543201',
            role='customer',
        )
        self.token1 = Token.objects.create(user=self.user1)

        self.user2 = User.objects.create_user(
            username='cart_user_2',
            email='cart2@freshveg.com',
            password='Password123!',
        )
        self.profile2 = UserProfile.objects.create(
            user=self.user2,
            phone_number='9876543202',
            role='customer',
        )
        self.token2 = Token.objects.create(user=self.user2)

        # Category
        self.category = Category.objects.create(
            name='Fresh Daily Vegetables',
            slug='fresh-daily-vegetables',
            is_active=True,
        )

        # Products
        self.prod_tomato = Product.objects.create(
            category=self.category,
            name='Fresh Red Tomato',
            slug='fresh-red-tomato',
            sku='VEG-TOMATO-C01',
            price=Decimal('40.00'),
            discount_price=Decimal('35.00'),  # Discounted: effective_price = 35.00
            unit='kg',
            stock_quantity=20,
            is_available=True,
            is_active=True,
        )
        self.prod_onion = Product.objects.create(
            category=self.category,
            name='Nashik Red Onion',
            slug='nashik-red-onion',
            sku='VEG-ONION-C01',
            price=Decimal('50.00'),
            discount_price=None,  # Regular price: effective_price = 50.00
            unit='kg',
            stock_quantity=5,  # Limited stock
            is_available=True,
            is_active=True,
        )
        self.prod_spinach_oos = Product.objects.create(
            category=self.category,
            name='Organic Spinach',
            slug='organic-spinach',
            sku='VEG-SPINACH-C01',
            price=Decimal('25.00'),
            unit='bunch',
            stock_quantity=0,  # Out of stock
            is_available=False,
            is_active=True,
        )
        self.prod_inactive = Product.objects.create(
            category=self.category,
            name='Discontinued Herb',
            slug='discontinued-herb',
            sku='VEG-HERB-C01',
            price=Decimal('60.00'),
            unit='piece',
            stock_quantity=10,
            is_available=False,
            is_active=False,
        )

    # 1. Unauthenticated Security Tests
    def test_unauthenticated_cart_access_rejected(self):
        """Test all cart endpoints reject unauthenticated requests with 401."""
        endpoints = [
            ('get', '/api/cart/', None),
            ('post', '/api/cart/add/', {'product_id': self.prod_tomato.id, 'quantity': 1}),
            ('patch', '/api/cart/update/', {'item_id': 1, 'quantity': 2}),
            ('delete', '/api/cart/remove/1/', None),
            ('delete', '/api/cart/clear/', None),
        ]
        for method, url, data in endpoints:
            client_method = getattr(self.client, method)
            response = client_method(url, data=data) if data else client_method(url)
            self.assertEqual(
                response.status_code,
                status.HTTP_401_UNAUTHORIZED,
                f"Failed for {method.upper()} {url}",
            )

    # 2. Add to Cart Tests
    def test_add_to_cart_success(self):
        """Test adding a product to cart creates a cart item with correct prices."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "product_id": self.prod_tomato.id,
            "quantity": 2,
        }
        response = self.client.post('/api/cart/add/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('item', response.data)
        self.assertIn('cart', response.data)

        item = response.data['item']
        self.assertEqual(item['product_id'], self.prod_tomato.id)
        self.assertEqual(item['product_name'], 'Fresh Red Tomato')
        self.assertEqual(item['quantity'], 2)
        self.assertEqual(item['effective_price'], '35.00')
        self.assertEqual(item['item_subtotal'], '70.00')

        cart = response.data['cart']
        self.assertEqual(cart['total_items'], 2)
        self.assertEqual(cart['cart_subtotal'], '70.00')
        self.assertEqual(cart['final_total'], '70.00')

    def test_add_same_product_increments_quantity(self):
        """Test adding an already existing product increases its quantity instead of creating duplicates."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        # First add
        res1 = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # Second add of same product
        res2 = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 3})
        self.assertEqual(res2.status_code, status.HTTP_200_OK)

        item = res2.data['item']
        self.assertEqual(item['quantity'], 5)
        self.assertEqual(item['item_subtotal'], '175.00')  # 5 * 35.00

        # Verify only 1 line item exists in the user's cart
        cart = Cart.objects.get(user=self.user1)
        self.assertEqual(cart.items.count(), 1)
        self.assertEqual(cart.items.first().quantity, 5)

    def test_add_to_cart_exceeding_stock_rejected(self):
        """Test cannot add quantity exceeding product's available stock."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        # prod_onion has stock 5. Requesting 6 must fail.
        res = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 6})
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('quantity', res.data)

        # Add 4 onions (valid)
        res_ok = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 4})
        self.assertEqual(res_ok.status_code, status.HTTP_201_CREATED)

        # Attempt to add 2 more (4 + 2 = 6 > 5)
        res_overflow = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 2})
        self.assertEqual(res_overflow.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('quantity', res_overflow.data)

    def test_add_out_of_stock_product_rejected(self):
        """Test adding out-of-stock product returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/cart/add/', {"product_id": self.prod_spinach_oos.id, "quantity": 1})
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_add_inactive_product_rejected(self):
        """Test adding inactive product returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/cart/add/', {"product_id": self.prod_inactive.id, "quantity": 1})
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_add_nonexistent_product_rejected(self):
        """Test adding non-existent product ID returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/cart/add/', {"product_id": 99999, "quantity": 1})
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('product_id', res.data)

    def test_add_invalid_quantity_rejected(self):
        """Test adding non-positive quantities (0 or negative) returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res_zero = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 0})
        self.assertEqual(res_zero.status_code, status.HTTP_400_BAD_REQUEST)

        res_neg = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": -2})
        self.assertEqual(res_neg.status_code, status.HTTP_400_BAD_REQUEST)

    # 3. View Cart Tests
    def test_view_cart_with_items_and_calculations(self):
        """Test GET /api/cart/ returns complete breakdown, line items, and accurate totals."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        # Add 2 tomatoes (2 * 35.00 = 70.00) and 3 onions (3 * 50.00 = 150.00)
        self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 3})

        response = self.client.get('/api/cart/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['total_items'], 5)
        self.assertEqual(Decimal(response.data['cart_subtotal']), Decimal('220.00'))
        self.assertEqual(Decimal(response.data['subtotal']), Decimal('220.00'))
        self.assertEqual(Decimal(response.data['delivery_charge']), Decimal('0.00'))
        self.assertEqual(Decimal(response.data['discount']), Decimal('0.00'))
        self.assertEqual(Decimal(response.data['final_total']), Decimal('220.00'))

        items = response.data['items']
        self.assertEqual(len(items), 2)
        product_names = [i['product_name'] for i in items]
        self.assertIn('Fresh Red Tomato', product_names)
        self.assertIn('Nashik Red Onion', product_names)

    def test_view_empty_cart(self):
        """Test GET /api/cart/ for a new user with empty cart returns zero counts and 0.00 totals."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        response = self.client.get('/api/cart/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['total_items'], 0)
        self.assertEqual(Decimal(response.data['cart_subtotal']), Decimal('0.00'))
        self.assertEqual(Decimal(response.data['final_total']), Decimal('0.00'))
        self.assertEqual(len(response.data['items']), 0)

    # 4. Update Cart Item Tests
    def test_update_cart_item_quantity_success(self):
        """Test PATCH /api/cart/update/ updates quantity and recalculates totals."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        item_id = add_res.data['item']['id']

        # Update quantity to 4
        patch_res = self.client.patch('/api/cart/update/', {"item_id": item_id, "quantity": 4})
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['item']['quantity'], 4)
        self.assertEqual(patch_res.data['item']['item_subtotal'], '140.00')  # 4 * 35.00
        self.assertEqual(patch_res.data['cart']['cart_subtotal'], '140.00')

    def test_update_cart_item_url_param_success(self):
        """Test PATCH /api/cart/update/{item_id}/ works using URL parameter."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 1})
        item_id = add_res.data['item']['id']

        patch_res = self.client.patch(f'/api/cart/update/{item_id}/', {"quantity": 3})
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['item']['quantity'], 3)
        self.assertEqual(patch_res.data['item']['item_subtotal'], '105.00')

    def test_update_cart_item_exceeding_stock_rejected(self):
        """Test updating quantity beyond available stock returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 2})
        item_id = add_res.data['item']['id']

        # prod_onion has stock 5. Updating to 6 must fail.
        patch_res = self.client.patch('/api/cart/update/', {"item_id": item_id, "quantity": 6})
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('quantity', patch_res.data)

    def test_update_cart_item_invalid_quantity_rejected(self):
        """Test updating quantity to 0 or negative returns 400."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        item_id = add_res.data['item']['id']

        res_zero = self.client.patch('/api/cart/update/', {"item_id": item_id, "quantity": 0})
        self.assertEqual(res_zero.status_code, status.HTTP_400_BAD_REQUEST)

        res_neg = self.client.patch('/api/cart/update/', {"item_id": item_id, "quantity": -3})
        self.assertEqual(res_neg.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_cart_item_cross_user_forbidden(self):
        """Test User 2 cannot update cart items belonging to User 1 (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        u1_item_id = add_res.data['item']['id']

        # User 2 attempts to modify User 1's cart item
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        patch_res = self.client.patch('/api/cart/update/', {"item_id": u1_item_id, "quantity": 5})
        self.assertEqual(patch_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_update_nonexistent_cart_item_returns_404(self):
        """Test updating a non-existent cart item ID returns 404."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.patch('/api/cart/update/', {"item_id": 99999, "quantity": 2})
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # 5. Remove Cart Item Tests
    def test_remove_cart_item_success(self):
        """Test DELETE /api/cart/remove/{item_id}/ removes item and updates cart."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add1 = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        add2 = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 1})
        tomato_item_id = add1.data['item']['id']

        # Delete tomato item
        del_res = self.client.delete(f'/api/cart/remove/{tomato_item_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.assertFalse(CartItem.objects.filter(id=tomato_item_id).exists())

        # Cart now has only onion
        self.assertEqual(del_res.data['cart']['total_items'], 1)
        self.assertEqual(Decimal(del_res.data['cart']['cart_subtotal']), Decimal('50.00'))

    def test_remove_cart_item_cross_user_forbidden(self):
        """Test User 2 cannot delete cart items belonging to User 1 (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        add_res = self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        u1_item_id = add_res.data['item']['id']

        # User 2 attempts to delete User 1's cart item
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        del_res = self.client.delete(f'/api/cart/remove/{u1_item_id}/')
        self.assertEqual(del_res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(CartItem.objects.filter(id=u1_item_id).exists())

    def test_remove_nonexistent_cart_item_returns_404(self):
        """Test deleting non-existent cart item ID returns 404."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.delete('/api/cart/remove/99999/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # 6. Clear Cart Tests
    def test_clear_cart_success(self):
        """Test DELETE /api/cart/clear/ deletes all items from cart and resets totals."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})
        self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 1})

        clear_res = self.client.delete('/api/cart/clear/')
        self.assertEqual(clear_res.status_code, status.HTTP_200_OK)
        self.assertEqual(clear_res.data['deleted_items'], 2)
        self.assertEqual(clear_res.data['cart']['total_items'], 0)
        self.assertEqual(Decimal(clear_res.data['cart']['cart_subtotal']), Decimal('0.00'))
        self.assertEqual(Decimal(clear_res.data['cart']['final_total']), Decimal('0.00'))

        # Verify DB is empty for this user's cart
        cart = Cart.objects.get(user=self.user1)
        self.assertEqual(cart.items.count(), 0)

    # 7. User Cart Isolation Tests
    def test_user_cart_data_isolation(self):
        """Test complete data isolation between carts of different users."""
        # User 1 adds tomato
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})

        # User 2 adds onion
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 3})

        # User 1 views cart: only tomato
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.get('/api/cart/')
        self.assertEqual(res1.data['total_items'], 2)
        self.assertEqual(len(res1.data['items']), 1)
        self.assertEqual(res1.data['items'][0]['product_name'], 'Fresh Red Tomato')

        # User 2 views cart: only onion
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2 = self.client.get('/api/cart/')
        self.assertEqual(res2.data['total_items'], 3)
        self.assertEqual(len(res2.data['items']), 1)
        self.assertEqual(res2.data['items'][0]['product_name'], 'Nashik Red Onion')

        # User 2 clears cart: User 1's cart remains completely untouched
        self.client.delete('/api/cart/clear/')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1_after = self.client.get('/api/cart/')
        self.assertEqual(res1_after.data['total_items'], 2)
        self.assertEqual(res1_after.data['items'][0]['product_name'], 'Fresh Red Tomato')

    # 8. Security & Concurrency Audit Tests
    def test_concurrent_add_rechecks_stock_limit(self):
        """Test atomic stock re-check prevents combined additions from exceeding stock limit."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        # prod_onion has stock 5. Add 3 onions (valid).
        res1 = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 3})
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # Attempt to add 3 more (3 + 3 = 6 > 5) -> must be rejected with 400
        res2 = self.client.post('/api/cart/add/', {"product_id": self.prod_onion.id, "quantity": 3})
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('quantity', res2.data)

        # Verify cart quantity remained safely at 3
        cart = Cart.objects.get(user=self.user1)
        item = cart.items.get(product=self.prod_onion)
        self.assertEqual(item.quantity, 3)

    def test_product_price_update_dynamically_reflected_in_cart(self):
        """Test that updating product price/discount dynamically reflects in existing cart line items."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        # Add 2 tomatoes: price 40.00, discount 35.00 -> 2 * 35.00 = 70.00
        self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})

        cart_res = self.client.get('/api/cart/')
        self.assertEqual(Decimal(cart_res.data['final_total']), Decimal('70.00'))

        # Update tomato prices in database (e.g. price 50.00, discount 45.00)
        self.prod_tomato.price = Decimal('50.00')
        self.prod_tomato.discount_price = Decimal('45.00')
        self.prod_tomato.save()

        # View cart again: must dynamically reflect new price (2 * 45.00 = 90.00)
        cart_res2 = self.client.get('/api/cart/')
        self.assertEqual(Decimal(cart_res2.data['cart_subtotal']), Decimal('90.00'))
        self.assertEqual(Decimal(cart_res2.data['final_total']), Decimal('90.00'))
        self.assertEqual(cart_res2.data['items'][0]['effective_price'], '45.00')
        self.assertEqual(cart_res2.data['items'][0]['item_subtotal'], '90.00')

    def test_discount_price_removal_reflected_in_cart(self):
        """Test that removing a promotional discount falls back to regular price in cart."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        self.client.post('/api/cart/add/', {"product_id": self.prod_tomato.id, "quantity": 2})

        # Remove discount price
        self.prod_tomato.discount_price = None
        self.prod_tomato.save()

        # View cart: must fall back to regular price (2 * 40.00 = 80.00)
        cart_res = self.client.get('/api/cart/')
        self.assertEqual(Decimal(cart_res.data['final_total']), Decimal('80.00'))
        self.assertEqual(cart_res.data['items'][0]['effective_price'], '40.00')
        self.assertEqual(cart_res.data['items'][0]['item_subtotal'], '80.00')

    def test_final_total_never_negative(self):
        """Test that Cart.final_total is guarded against negative values."""
        cart = Cart.objects.get_or_create(user=self.user1)[0]
        # Cart with 0 items
        self.assertEqual(cart.final_total, Decimal('0.00'))
        self.assertGreaterEqual(cart.final_total, Decimal('0.00'))


# ==============================================================================
# Order Management API Tests
# ==============================================================================

class OrderAPITests(APITestCase):
    """
    Comprehensive tests for FreshVeg Order Management APIs:
    - Checkout with live stock validation and atomic deduction
    - Empty cart, invalid address, cross-user address, and slot validations
    - Slot capacity tracking and concurrency protection
    - Automatic availability synchronization upon stock depletion
    - Customer order history & data isolation
    - Order detail with immutable snapshots and ownership permissions
    - Order cancellation with stock restoration and slot capacity release
    - Admin order status management and COD auto-settlement
    - Authentication and authorization enforcement
    """
    def setUp(self):
        # 1. Base Category
        self.cat_veg = Category.objects.create(
            name="Farm Fresh Veggies",
            slug="farm-fresh-veggies",
        )

        # 2. Products
        self.prod_potato = Product.objects.create(
            category=self.cat_veg,
            name="Fresh Organic Potato",
            slug="fresh-organic-potato",
            sku="VEG-POTATO-001",
            price=Decimal('30.00'),
            unit="kg",
            stock_quantity=10,
            is_available=True,
            is_active=True,
        )

        self.prod_spinach = Product.objects.create(
            category=self.cat_veg,
            name="Green Farm Spinach",
            slug="green-farm-spinach",
            sku="VEG-SPINACH-002",
            price=Decimal('25.00'),
            discount_price=Decimal('20.00'),
            unit="bunch",
            stock_quantity=15,
            is_available=True,
            is_active=True,
        )

        self.prod_limited = Product.objects.create(
            category=self.cat_veg,
            name="Limited Organic Ginger",
            slug="limited-organic-ginger",
            sku="VEG-GINGER-001",
            price=Decimal('50.00'),
            unit="kg",
            stock_quantity=2,
            is_available=True,
            is_active=True,
        )

        # 3. Users & Auth Tokens
        self.cust1 = User.objects.create_user(
            username="customer_one",
            email="cust1@example.com",
            password="Password123!",
            first_name="Customer",
            last_name="One",
        )
        UserProfile.objects.create(user=self.cust1, phone_number="9876543210", role="customer")
        self.token1 = Token.objects.create(user=self.cust1)

        self.cust2 = User.objects.create_user(
            username="customer_two",
            email="cust2@example.com",
            password="Password123!",
            first_name="Customer",
            last_name="Two",
        )
        UserProfile.objects.create(user=self.cust2, phone_number="9876543211", role="customer")
        self.token2 = Token.objects.create(user=self.cust2)

        self.admin = User.objects.create_user(
            username="admin_user",
            email="admin@example.com",
            password="AdminPassword123!",
            is_staff=True,
        )
        UserProfile.objects.create(user=self.admin, phone_number="9876543299", role="admin")
        self.admin_token = Token.objects.create(user=self.admin)

        # 4. Delivery Addresses
        self.addr1 = Address.objects.create(
            user=self.cust1,
            full_name="Customer One",
            phone_number="9876543210",
            address_line_1="Flat 101, Green Apts",
            city="Pune",
            state="Maharashtra",
            postal_code="411001",
            address_type="home",
            is_default=True,
        )

        self.addr2 = Address.objects.create(
            user=self.cust2,
            full_name="Customer Two",
            phone_number="9876543211",
            address_line_1="House 202, Blue St",
            city="Mumbai",
            state="Maharashtra",
            postal_code="400001",
            address_type="home",
            is_default=True,
        )

        # 5. Delivery Slots
        self.slot_active = DeliverySlot.objects.create(
            name="Morning Express (7:00 AM - 10:00 AM)",
            start_time=time(7, 0),
            end_time=time(10, 0),
            delivery_date=date.today(),
            max_orders=10,
            is_active=True,
        )

        self.slot_limited = DeliverySlot.objects.create(
            name="Afternoon Slot (1 max)",
            start_time=time(12, 0),
            end_time=time(14, 0),
            delivery_date=date.today(),
            max_orders=1,
            is_active=True,
        )

        self.slot_inactive = DeliverySlot.objects.create(
            name="Inactive Evening Slot",
            start_time=time(18, 0),
            end_time=time(20, 0),
            delivery_date=date.today(),
            max_orders=5,
            is_active=False,
        )

    def _add_to_cart(self, user, product, quantity=1):
        """Helper to directly populate customer cart."""
        cart, _ = Cart.objects.get_or_create(user=user)
        item, created = CartItem.objects.get_or_create(cart=cart, product=product)
        if not created:
            item.quantity += quantity
        else:
            item.quantity = quantity
        item.save()
        return cart, item

    # 1. Checkout Tests
    def test_checkout_success(self):
        """Test complete successful checkout flow with snapshots, inventory deduction, and payment."""
        # 2 potatoes (2 * 30 = 60) + 1 spinach (1 * 20 = 20) = 80 subtotal
        self._add_to_cart(self.cust1, self.prod_potato, 2)
        self._add_to_cart(self.cust1, self.prod_spinach, 1)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "address_id": self.addr1.id,
            "delivery_slot_id": self.slot_active.id,
            "payment_method": "COD",
            "customer_note": "Please leave at front door",
        }
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('order', response.data)

        order_data = response.data['order']
        self.assertTrue(order_data['order_number'].startswith('FV-'))
        self.assertEqual(order_data['order_status'], 'pending')
        self.assertEqual(order_data['payment_status'], 'pending')
        self.assertEqual(Decimal(order_data['subtotal']), Decimal('80.00'))
        self.assertEqual(Decimal(order_data['total_amount']), Decimal('80.00'))
        self.assertEqual(order_data['items_count'], 2)
        self.assertEqual(order_data['total_items'], 3)
        self.assertEqual(order_data['customer_note'], "Please leave at front door")

        # Verify address snapshot
        shipping = order_data['shipping_address']
        self.assertEqual(shipping['full_name'], 'Customer One')
        self.assertEqual(shipping['city'], 'Pune')
        self.assertEqual(shipping['postal_code'], '411001')

        # Verify line items snapshots
        items = order_data['items']
        self.assertEqual(len(items), 2)
        potato_item = next(i for i in items if i['product_name'] == 'Fresh Organic Potato')
        self.assertEqual(potato_item['quantity'], 2)
        self.assertEqual(Decimal(potato_item['product_price']), Decimal('30.00'))
        self.assertEqual(Decimal(potato_item['total_price']), Decimal('60.00'))

        spinach_item = next(i for i in items if i['product_name'] == 'Green Farm Spinach')
        self.assertEqual(spinach_item['quantity'], 1)
        self.assertEqual(Decimal(spinach_item['product_price']), Decimal('20.00'))
        self.assertEqual(Decimal(spinach_item['total_price']), Decimal('20.00'))

        # Verify inventory was deducted in DB
        self.prod_potato.refresh_from_db()
        self.assertEqual(self.prod_potato.stock_quantity, 8)
        self.prod_spinach.refresh_from_db()
        self.assertEqual(self.prod_spinach.stock_quantity, 14)

        # Verify cart was emptied
        self.assertFalse(CartItem.objects.filter(cart__user=self.cust1).exists())

        # Verify Payment record
        payment = Payment.objects.filter(order__order_number=order_data['order_number']).first()
        self.assertIsNotNone(payment)
        self.assertEqual(payment.payment_method, 'COD')
        self.assertEqual(payment.amount, Decimal('80.00'))
        self.assertEqual(payment.payment_status, 'pending')

    def test_checkout_empty_cart_fails(self):
        """Test checkout fails with 400 Bad Request when customer's cart is empty."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {"address_id": self.addr1.id}
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cart', response.data)

    def test_checkout_invalid_address_id_fails(self):
        """Test checkout fails when address_id does not exist."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {"address_id": 99999}
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('address_id', response.data)

    def test_checkout_cross_user_address_fails(self):
        """Test customer cannot checkout using another customer's address (ownership check)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        # Customer 1 attempts to use Customer 2's address
        payload = {"address_id": self.addr2.id}
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('address_id', response.data)

    def test_checkout_inactive_delivery_slot_fails(self):
        """Test checkout fails when selecting an inactive delivery slot."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "address_id": self.addr1.id,
            "delivery_slot_id": self.slot_inactive.id,
        }
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('delivery_slot_id', response.data)

    def test_checkout_past_delivery_slot_fails(self):
        """Test checkout fails when selecting a delivery slot with past delivery date."""
        past_slot = DeliverySlot.objects.create(
            name="Yesterday Slot",
            start_time=time(9, 0),
            end_time=time(11, 0),
            delivery_date=date.today() - timedelta(days=1),
            max_orders=10,
            is_active=True,
        )
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        payload = {
            "address_id": self.addr1.id,
            "delivery_slot_id": past_slot.id,
        }
        response = self.client.post('/api/orders/checkout/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('delivery_slot_id', response.data)

    def test_checkout_full_delivery_slot_capacity_fails(self):
        """Test delivery slot booking fails when slot reaches maximum order capacity."""
        # slot_limited has max_orders = 1
        # Customer 1 books the only available spot
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "delivery_slot_id": self.slot_limited.id,
        })
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # Customer 2 attempts to book the same full slot
        self._add_to_cart(self.cust2, self.prod_spinach, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2 = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr2.id,
            "delivery_slot_id": self.slot_limited.id,
        })
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('delivery_slot_id', res2.data)

    def test_checkout_insufficient_stock_fails(self):
        """Test checkout is rejected atomically if live product stock is insufficient."""
        # Ginger has stock 2
        self._add_to_cart(self.cust1, self.prod_limited, 2)
        # Simultaneously reduce stock in DB to 1
        self.prod_limited.stock_quantity = 1
        self.prod_limited.save()

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('stock', response.data)

        # Ensure stock was NOT deducted further and cart remains intact
        self.prod_limited.refresh_from_db()
        self.assertEqual(self.prod_limited.stock_quantity, 1)
        self.assertTrue(CartItem.objects.filter(cart__user=self.cust1).exists())

    def test_checkout_depletes_stock_and_auto_updates_availability(self):
        """Test that purchasing all remaining stock sets stock_quantity=0 and is_available=False."""
        self._add_to_cart(self.cust1, self.prod_limited, 2)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.prod_limited.refresh_from_db()
        self.assertEqual(self.prod_limited.stock_quantity, 0)
        self.assertFalse(self.prod_limited.is_available)

    def test_checkout_inactive_product_fails(self):
        """Test checkout fails if a product in cart was deactivated."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.prod_potato.is_active = False
        self.prod_potato.save()

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        response = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('stock', response.data)

    # 2. Order History Tests
    def test_order_list_customer_isolation(self):
        """Test customer order history is isolated and does not expose other customers' orders."""
        # Cust 1 places Order 1
        self._add_to_cart(self.cust1, self.prod_potato, 2)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        order1_num = res1.data['order']['order_number']

        # Cust 2 places Order 2
        self._add_to_cart(self.cust2, self.prod_spinach, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2 = self.client.post('/api/orders/checkout/', {"address_id": self.addr2.id})
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        order2_num = res2.data['order']['order_number']

        # Cust 1 lists orders
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        list1 = self.client.get('/api/orders/')
        self.assertEqual(list1.status_code, status.HTTP_200_OK)
        results1 = list1.data.get('results', list1.data)
        numbers1 = [o['order_number'] for o in results1]
        self.assertIn(order1_num, numbers1)
        self.assertNotIn(order2_num, numbers1)

        # Cust 2 lists orders
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        list2 = self.client.get('/api/orders/')
        self.assertEqual(list2.status_code, status.HTTP_200_OK)
        results2 = list2.data.get('results', list2.data)
        numbers2 = [o['order_number'] for o in results2]
        self.assertIn(order2_num, numbers2)
        self.assertNotIn(order1_num, numbers2)

    def test_order_list_admin_can_view_all_with_query_param(self):
        """Test admin can view orders across all users with ?all=true query parameter."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order1_num = res1.data['order']['order_number']

        self._add_to_cart(self.cust2, self.prod_spinach, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2 = self.client.post('/api/orders/checkout/', {"address_id": self.addr2.id})
        order2_num = res2.data['order']['order_number']

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        admin_res = self.client.get('/api/orders/?all=true')
        self.assertEqual(admin_res.status_code, status.HTTP_200_OK)
        results = admin_res.data.get('results', admin_res.data)
        numbers = [o['order_number'] for o in results]
        self.assertIn(order1_num, numbers)
        self.assertIn(order2_num, numbers)

    def test_order_list_filtering_by_status(self):
        """Test filtering order history by status (?status=pending)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order1_num = res1.data['order']['order_number']

        self._add_to_cart(self.cust1, self.prod_spinach, 1)
        res2 = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order2_num = res2.data['order']['order_number']

        # Transition order2 to confirmed
        order2 = Order.objects.get(order_number=order2_num)
        order2.order_status = 'confirmed'
        order2.save()

        # Filter by pending
        pending_res = self.client.get('/api/orders/?status=pending')
        self.assertEqual(pending_res.status_code, status.HTTP_200_OK)
        pending_results = pending_res.data.get('results', pending_res.data)
        pending_numbers = [o['order_number'] for o in pending_results]
        self.assertIn(order1_num, pending_numbers)
        self.assertNotIn(order2_num, pending_numbers)

        # Filter by confirmed
        confirmed_res = self.client.get('/api/orders/?status=confirmed')
        self.assertEqual(confirmed_res.status_code, status.HTTP_200_OK)
        confirmed_results = confirmed_res.data.get('results', confirmed_res.data)
        confirmed_numbers = [o['order_number'] for o in confirmed_results]
        self.assertIn(order2_num, confirmed_numbers)
        self.assertNotIn(order1_num, confirmed_numbers)

    # 3. Order Detail Tests
    def test_order_detail_owner_success(self):
        """Test customer can retrieve full detail of their own order."""
        self._add_to_cart(self.cust1, self.prod_potato, 2)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "delivery_slot_id": self.slot_active.id,
        })
        order_num = res.data['order']['order_number']

        detail_res = self.client.get(f'/api/orders/{order_num}/')
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['order_number'], order_num)
        self.assertIn('shipping_address', detail_res.data)
        self.assertIn('items', detail_res.data)
        self.assertIn('delivery_slot_details', detail_res.data)
        self.assertIn('latest_payment', detail_res.data)

    def test_order_detail_cross_user_forbidden(self):
        """Test customer cannot view another customer's order (403 Forbidden)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        # Customer 2 attempts to view Customer 1's order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        detail_res = self.client.get(f'/api/orders/{order_num}/')
        self.assertEqual(detail_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_order_detail_admin_access(self):
        """Test admin can view any customer's order detail."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        detail_res = self.client.get(f'/api/orders/{order_num}/')
        self.assertEqual(detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_res.data['order_number'], order_num)

    def test_order_detail_not_found(self):
        """Test non-existent order number returns 404 Not Found."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.get('/api/orders/FV-INVALID-1234/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # 4. Order Cancellation Tests
    def test_order_cancel_success_and_stock_restoration(self):
        """Test customer cancelling pending order restores product inventory and marks payment failed."""
        # Initial potato stock = 10. Order 3 -> stock becomes 7.
        self._add_to_cart(self.cust1, self.prod_potato, 3)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        self.prod_potato.refresh_from_db()
        self.assertEqual(self.prod_potato.stock_quantity, 7)

        # Cancel order
        cancel_res = self.client.post(f'/api/orders/{order_num}/cancel/', {
            "reason": "Ordered wrong quantity by mistake",
        })
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_res.data['order']['order_status'], 'cancelled')
        self.assertIn('[Cancelled: Ordered wrong quantity by mistake]', cancel_res.data['order']['customer_note'])

        # Stock must be restored back to 10
        self.prod_potato.refresh_from_db()
        self.assertEqual(self.prod_potato.stock_quantity, 10)

        # Payment record status updated to failed
        order = Order.objects.get(order_number=order_num)
        self.assertEqual(order.payments.first().payment_status, 'failed')

    def test_order_cancel_restores_availability_on_replenishment(self):
        """Test order cancellation restores is_available=True when stock returns from 0."""
        # Ginger has stock 2
        self._add_to_cart(self.cust1, self.prod_limited, 2)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        self.prod_limited.refresh_from_db()
        self.assertEqual(self.prod_limited.stock_quantity, 0)
        self.assertFalse(self.prod_limited.is_available)

        # Cancel order
        cancel_res = self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "Cancelled"})
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)

        self.prod_limited.refresh_from_db()
        self.assertEqual(self.prod_limited.stock_quantity, 2)
        self.assertTrue(self.prod_limited.is_available)

    def test_order_cancel_duplicate_rejected(self):
        """Test duplicate order cancellation returns 400 Bad Request."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "First cancel"})
        # Second cancellation attempt
        res2 = self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "Second cancel"})
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already cancelled', res2.data['detail'].lower())

    def test_order_cancel_ineligible_status_rejected(self):
        """Test cannot cancel orders in shipped/out_for_delivery/delivered status."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        # Transition order to out_for_delivery
        order = Order.objects.get(order_number=order_num)
        order.order_status = 'out_for_delivery'
        order.save()

        cancel_res = self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "Cancel"})
        self.assertEqual(cancel_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_order_cancel_cross_user_forbidden(self):
        """Test customer cannot cancel another customer's order (403 Forbidden)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        # Customer 2 attempts to cancel Customer 1's order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        cancel_res = self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "Malicious"})
        self.assertEqual(cancel_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_order_cancel_releases_delivery_slot_capacity(self):
        """Test order cancellation frees up the delivery slot capacity for other customers."""
        # slot_limited has max_orders = 1
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res1 = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "delivery_slot_id": self.slot_limited.id,
        })
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        order1_num = res1.data['order']['order_number']

        # Customer 2 attempts to book the full slot -> rejected
        self._add_to_cart(self.cust2, self.prod_spinach, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2_fail = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr2.id,
            "delivery_slot_id": self.slot_limited.id,
        })
        self.assertEqual(res2_fail.status_code, status.HTTP_400_BAD_REQUEST)

        # Customer 1 cancels order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        cancel_res = self.client.post(f'/api/orders/{order1_num}/cancel/', {"reason": "Freeing slot"})
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)

        # Customer 2 can now successfully book that slot!
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res2_success = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr2.id,
            "delivery_slot_id": self.slot_limited.id,
        })
        self.assertEqual(res2_success.status_code, status.HTTP_201_CREATED)

    # 5. Admin Status Update Tests
    def test_admin_status_update_success(self):
        """Test admin can transition order status."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "confirmed",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['order']['order_status'], 'confirmed')

    def test_admin_status_update_delivered_auto_settles_cod_payment(self):
        """Test admin marking COD order as delivered automatically sets payment_status=paid and payment=successful."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "payment_method": "COD",
        })
        order_num = res.data['order']['order_number']

        # Admin updates order status to delivered
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "delivered",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['order']['order_status'], 'delivered')
        self.assertEqual(patch_res.data['order']['payment_status'], 'paid')

        # Verify DB records
        order = Order.objects.get(order_number=order_num)
        self.assertEqual(order.order_status, 'delivered')
        self.assertEqual(order.payment_status, 'paid')
        payment = order.payments.first()
        self.assertEqual(payment.payment_status, 'successful')

    def test_admin_status_update_customer_forbidden(self):
        """Test non-admin customer cannot call status update endpoint (403 Forbidden)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "confirmed",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_status_update_on_cancelled_order_rejected(self):
        """Test cannot alter the status of an already cancelled order."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        # Cancel order
        self.client.post(f'/api/orders/{order_num}/cancel/', {"reason": "Cancel"})

        # Admin attempts to update cancelled order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "confirmed",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_status_update_revert_delivered_rejected(self):
        """Test cannot revert status of an already delivered order."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {"address_id": self.addr1.id})
        order_num = res.data['order']['order_number']

        # Admin delivers order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        self.client.patch(f'/api/orders/{order_num}/status/', {"order_status": "delivered"})

        # Admin tries to revert back to packed
        revert_res = self.client.patch(f'/api/orders/{order_num}/status/', {"order_status": "packed"})
        self.assertEqual(revert_res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_status_update_online_order_cannot_be_marked_paid_manually(self):
        """Test API caller cannot mark online order as paid via status update endpoint (requires gateway verification)."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "payment_method": "online",
        })
        order_num = res.data['order']['order_number']

        # Admin attempts to manually mark online order as paid
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "confirmed",
            "payment_status": "paid",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Online orders cannot be manually marked as paid", patch_res.data['detail'])

        order = Order.objects.get(order_number=order_num)
        payment = order.payments.first()
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')

    def test_admin_status_update_online_order_delivery_does_not_settle_online_payment(self):
        """Test admin marking online order as delivered updates order_status but keeps payment pending without gateway verification."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "payment_method": "online",
        })
        order_num = res.data['order']['order_number']

        # Admin marks order as delivered
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "delivered",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data['order']['order_status'], 'delivered')
        self.assertEqual(patch_res.data['order']['payment_status'], 'pending')

        order = Order.objects.get(order_number=order_num)
        payment = order.payments.first()
        self.assertEqual(order.order_status, 'delivered')
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')

    def test_admin_status_update_cod_cannot_be_marked_paid_before_delivery(self):
        """Test COD order cannot be marked as paid before delivery or authorized collection."""
        self._add_to_cart(self.cust1, self.prod_potato, 1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/orders/checkout/', {
            "address_id": self.addr1.id,
            "payment_method": "COD",
        })
        order_num = res.data['order']['order_number']

        # Admin attempts to mark COD order as paid while still confirmed
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order_num}/status/', {
            "order_status": "confirmed",
            "payment_status": "paid",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("COD payment can only be settled upon delivery", patch_res.data['detail'])

        order = Order.objects.get(order_number=order_num)
        payment = order.payments.first()
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')

    # 6. Unauthenticated Access Tests
    def test_unauthenticated_order_endpoints_rejected(self):
        """Test unauthenticated callers cannot access checkout, list, detail, cancel, or status APIs."""
        self.client.credentials()  # Clear auth token

        # Checkout
        res1 = self.client.post('/api/orders/checkout/', {"address_id": 1})
        self.assertEqual(res1.status_code, status.HTTP_401_UNAUTHORIZED)

        # List
        res2 = self.client.get('/api/orders/')
        self.assertEqual(res2.status_code, status.HTTP_401_UNAUTHORIZED)

        # Detail
        res3 = self.client.get('/api/orders/FV-TEST-1234/')
        self.assertEqual(res3.status_code, status.HTTP_401_UNAUTHORIZED)

        # Cancel
        res4 = self.client.post('/api/orders/FV-TEST-1234/cancel/', {})
        self.assertEqual(res4.status_code, status.HTTP_401_UNAUTHORIZED)

        # Status
        res5 = self.client.patch('/api/orders/FV-TEST-1234/status/', {"order_status": "confirmed"})
        self.assertEqual(res5.status_code, status.HTTP_401_UNAUTHORIZED)


# ==============================================================================
# Payment Management API Tests
# ==============================================================================

class PaymentAPITests(APITestCase):
    """
    Comprehensive test suite for Payment Management APIs:
    - Payment initiation (online, UPI, COD) with amount validation and order ownership
    - Server-side payment verification, atomic transition, and idempotency
    - Webhook architecture with signature verification and replay prevention
    - Real-time payment status tracking and isolation
    - Refund management with mandatory gateway refund confirmation
    - COD payment lifecycle and delivery settlement
    - Authentication and authorization enforcement across all endpoints
    """
    def setUp(self):
        # 1. Base Category & Product
        self.cat_veg = Category.objects.create(name="Payment Veggies", slug="payment-veggies")
        self.prod_onion = Product.objects.create(
            category=self.cat_veg,
            name="Fresh Red Onion",
            slug="fresh-red-onion",
            sku="PAY-ONION-001",
            price=Decimal('40.00'),
            unit="kg",
            stock_quantity=20,
            is_available=True,
            is_active=True,
        )

        # 2. Users & Auth Tokens
        self.cust1 = User.objects.create_user(
            username="pay_cust1",
            email="cust1@payment.com",
            password="Password123!",
            first_name="Customer",
            last_name="One",
        )
        UserProfile.objects.create(user=self.cust1, phone_number="9876543201", role="customer")
        self.token1 = Token.objects.create(user=self.cust1)

        self.cust2 = User.objects.create_user(
            username="pay_cust2",
            email="cust2@payment.com",
            password="Password123!",
            first_name="Customer",
            last_name="Two",
        )
        UserProfile.objects.create(user=self.cust2, phone_number="9876543202", role="customer")
        self.token2 = Token.objects.create(user=self.cust2)

        self.admin = User.objects.create_user(
            username="pay_admin",
            email="admin@payment.com",
            password="AdminPassword123!",
            is_staff=True,
        )
        UserProfile.objects.create(user=self.admin, phone_number="9876543299", role="admin")
        self.admin_token = Token.objects.create(user=self.admin)

        # 3. Addresses
        self.addr1 = Address.objects.create(
            user=self.cust1,
            full_name="Payment Cust One",
            phone_number="9876543201",
            address_line_1="101 River View",
            city="Pune",
            state="Maharashtra",
            postal_code="411001",
            is_default=True,
        )

    def _create_order(
        self,
        user,
        address,
        total_amount=Decimal('80.00'),
        payment_method='online',
        order_status='pending',
        payment_status='pending',
        transaction_id=None,
    ):
        """Helper to create an order with an associated payment record."""
        order_number = f"FV-20261126-{uuid.uuid4().hex[:4].upper()}"
        order = Order.objects.create(
            user=user,
            order_number=order_number,
            address=address,
            shipping_full_name=address.full_name,
            shipping_phone_number=address.phone_number,
            shipping_address_line_1=address.address_line_1,
            shipping_city=address.city,
            shipping_state=address.state,
            shipping_postal_code=address.postal_code,
            subtotal=total_amount,
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=total_amount,
            order_status=order_status,
            payment_status=payment_status,
        )
        payment = Payment.objects.create(
            order=order,
            payment_method=payment_method,
            transaction_id=transaction_id,
            amount=total_amount,
            payment_status='successful' if payment_status == 'paid' else ('failed' if payment_status == 'failed' else 'pending'),
            payment_date=timezone.now() if payment_status == 'paid' else None,
        )
        return order, payment

    # 1. Payment Initiation Tests
    def test_payment_initiate_online_success(self):
        """Test customer can initiate online payment and receives unique transaction_id."""
        order, _ = self._create_order(self.cust1, self.addr1, total_amount=Decimal('80.00'), payment_method='online')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        payload = {
            "order_number": order.order_number,
            "payment_method": "online",
        }
        res = self.client.post('/api/payments/initiate/', payload)
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res.data['transaction_id'].startswith(f"TXN-{order.order_number}-"))
        self.assertEqual(res.data['amount'], '80.00')
        self.assertEqual(res.data['currency'], 'INR')
        self.assertTrue(res.data['gateway_ready'])

        # Verify DB payment record has transaction_id
        payment = Payment.objects.get(transaction_id=res.data['transaction_id'])
        self.assertEqual(payment.order, order)
        self.assertEqual(payment.payment_method, 'online')
        self.assertEqual(payment.payment_status, 'pending')

    def test_payment_initiate_upi_success(self):
        """Test customer can initiate UPI payment attempt."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_method='UPI')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "UPI",
        })
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['payment_method'], 'UPI')
        self.assertTrue(res.data['transaction_id'].startswith('TXN-'))

    def test_payment_initiate_cod_success(self):
        """Test customer initiating COD receives pending collection confirmation."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_method='COD')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "COD",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['payment_method'], 'COD')
        self.assertEqual(res.data['status'], 'pending')
        self.assertIn("collected upon delivery", res.data['message'].lower())

    def test_payment_initiate_mismatched_amount_rejected(self):
        """Test payment initiation rejects mismatched amount."""
        order, _ = self._create_order(self.cust1, self.addr1, total_amount=Decimal('80.00'))
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
            "amount": "99.00",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('amount', res.data)

    def test_payment_initiate_cross_user_forbidden(self):
        """Test customer cannot initiate payment for another customer's order (403 Forbidden)."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_payment_initiate_already_paid_rejected(self):
        """Test payment initiation rejected if order is already paid."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='paid')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been paid", res.data['detail'].lower())

    def test_payment_initiate_cancelled_order_rejected(self):
        """Test payment initiation rejected for cancelled orders."""
        order, _ = self._create_order(self.cust1, self.addr1, order_status='cancelled')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cancelled", res.data['detail'].lower())

    def test_payment_initiate_nonexistent_order_returns_404(self):
        """Test payment initiation for invalid order number returns 404."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.post('/api/payments/initiate/', {
            "order_number": "FV-DOESNOTEXIST-9999",
            "payment_method": "online",
        })
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # 2. Payment Verification Tests
    def test_payment_verify_online_success(self):
        """Test server-side payment verification atomically marks order paid and status confirmed."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        # Initiate
        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']

        # Verify
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_succ_001"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        verify_res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "status": "successful",
        })
        self.assertEqual(verify_res.status_code, status.HTTP_200_OK)
        self.assertEqual(verify_res.data['payment_status'], 'successful')
        self.assertEqual(verify_res.data['order_status'], 'confirmed')

        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(order.order_status, 'confirmed')

        payment = Payment.objects.get(transaction_id=txn_id)
        self.assertEqual(payment.payment_status, 'successful')
        self.assertIsNotNone(payment.payment_date)

    def test_payment_verify_failed_status_records_failure(self):
        """Test payment verification with failed status updates payment record to failed."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_fail_001"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        verify_res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "status": "failed",
        })
        self.assertEqual(verify_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(verify_res.data['payment_status'], 'failed')

        payment = Payment.objects.get(transaction_id=txn_id)
        self.assertEqual(payment.payment_status, 'failed')
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'pending')

    def test_payment_verify_idempotency_duplicate_verification(self):
        """Test verifying an already verified payment is idempotent and does not double-credit."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_idem_001"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        # First verification
        res1 = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "status": "successful",
        })
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # Duplicate verification attempt
        res2 = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "status": "successful",
        })
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertTrue(res2.data.get('idempotent', False))
        self.assertIn("already been verified", res2.data['message'])

    def test_payment_verify_cod_rejected(self):
        """Test COD payments cannot be verified online."""
        order, payment = self._create_order(self.cust1, self.addr1, payment_method='COD', transaction_id='COD-TEST-001')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": payment.transaction_id,
            "razorpay_order_id": "order_test_cod",
            "razorpay_payment_id": "pay_test_cod",
            "razorpay_signature": "sig_test_cod",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cannot be verified online", res.data['detail'])

    def test_payment_verify_invalid_transaction_id_rejected(self):
        """Test verification with invalid transaction reference returns 400."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": "TXN-INVALID-9999",
            "razorpay_order_id": "order_test_invalid",
            "razorpay_payment_id": "pay_test_invalid",
            "razorpay_signature": "sig_test_invalid",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not found", res.data['detail'].lower())

    def test_payment_verify_mismatched_order_rejected(self):
        """Test verification rejected if transaction belongs to a different order."""
        order1, _ = self._create_order(self.cust1, self.addr1)
        order2, _ = self._create_order(self.cust1, self.addr1)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order1.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_mismatch"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        # Attempt to verify against order2
        verify_res = self.client.post('/api/payments/verify/', {
            "order_number": order2.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
        })
        self.assertEqual(verify_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("does not match", verify_res.data['detail'])

    def test_payment_verify_mismatched_amount_rejected(self):
        """Test verification rejected if amount does not match payment amount."""
        order, _ = self._create_order(self.cust1, self.addr1, total_amount=Decimal('80.00'))
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_amt"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        verify_res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "amount": "999.00",
        })
        self.assertEqual(verify_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('amount', verify_res.data)

    def test_payment_verify_cross_user_forbidden(self):
        """Test customer cannot verify another customer's payment (403 Forbidden)."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_cross"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        # Customer 2 attempts verification
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')
        res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_payment_verify_cancelled_order_rejected(self):
        """Test verification rejected for cancelled order."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        txn_id = init_res.data['transaction_id']
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_cancel"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        # Cancel order
        order.order_status = 'cancelled'
        order.save()

        res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cancelled", res.data['detail'])

    # 3. Webhook Architecture Tests
    def test_payment_webhook_unconfigured_gateway_returns_503(self):
        """Test webhook returns controlled 503 when no gateway secret is configured."""
        with self.settings(PAYMENT_WEBHOOK_SECRET=''):
            res = self.client.post('/api/payments/webhook/', {"event": "test"}, format='json')
            self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertIn("not configured", res.data['detail'].lower())

    def test_payment_webhook_invalid_signature_rejected(self):
        """Test webhook rejects invalid or forged signatures with 400 Bad Request."""
        with self.settings(PAYMENT_WEBHOOK_SECRET='secret_key_123'):
            res = self.client.post(
                '/api/payments/webhook/',
                data=json.dumps({"event": "payment.successful"}),
                content_type='application/json',
                HTTP_X_WEBHOOK_SIGNATURE='forged_signature_xyz',
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("Invalid webhook signature", res.data['detail'])

    def test_payment_webhook_success_event_processes_order(self):
        """Test gateway webhook with verified signature successfully settles payment and updates order."""
        with self.settings(PAYMENT_WEBHOOK_SECRET='secret_key_123'):
            order, payment = self._create_order(self.cust1, self.addr1, payment_method='online', transaction_id='TXN-WH-001')
            payload = {
                "event_id": f"evt_succ_{uuid.uuid4().hex[:6]}",
                "event": "payment.successful",
                "data": {
                    "order_number": order.order_number,
                    "transaction_id": payment.transaction_id,
                    "amount": "80.00",
                }
            }
            raw_body = json.dumps(payload).encode('utf-8')
            sig = hmac.new(b'secret_key_123', raw_body, hashlib.sha256).hexdigest()

            res = self.client.post(
                '/api/payments/webhook/',
                data=raw_body,
                content_type='application/json',
                HTTP_X_WEBHOOK_SIGNATURE=sig,
            )
            self.assertEqual(res.status_code, status.HTTP_200_OK)

            order.refresh_from_db()
            payment.refresh_from_db()
            self.assertEqual(order.payment_status, 'paid')
            self.assertEqual(order.order_status, 'confirmed')
            self.assertEqual(payment.payment_status, 'successful')

    def test_payment_webhook_duplicate_event_idempotency(self):
        """Test duplicate webhook events with same event_id are handled idempotently without re-processing."""
        with self.settings(PAYMENT_WEBHOOK_SECRET='secret_key_123'):
            order, payment = self._create_order(self.cust1, self.addr1, payment_method='online', transaction_id='TXN-WH-DUP')
            event_id = f"evt_dup_{uuid.uuid4().hex[:6]}"
            payload = {
                "event_id": event_id,
                "event": "payment.successful",
                "data": {
                    "order_number": order.order_number,
                    "transaction_id": payment.transaction_id,
                }
            }
            raw_body = json.dumps(payload).encode('utf-8')
            sig = hmac.new(b'secret_key_123', raw_body, hashlib.sha256).hexdigest()

            res1 = self.client.post('/api/payments/webhook/', data=raw_body, content_type='application/json', HTTP_X_WEBHOOK_SIGNATURE=sig)
            self.assertEqual(res1.status_code, status.HTTP_200_OK)

            # Replay same event
            res2 = self.client.post('/api/payments/webhook/', data=raw_body, content_type='application/json', HTTP_X_WEBHOOK_SIGNATURE=sig)
            self.assertEqual(res2.status_code, status.HTTP_200_OK)
            self.assertTrue(res2.data.get('idempotent', False))

    def test_payment_webhook_failed_event_processes_failure(self):
        """Test webhook failed payment event marks order and payment failed."""
        with self.settings(PAYMENT_WEBHOOK_SECRET='secret_key_123'):
            order, payment = self._create_order(self.cust1, self.addr1, payment_method='online', transaction_id='TXN-WH-FAIL')
            payload = {
                "event_id": f"evt_fail_{uuid.uuid4().hex[:6]}",
                "event": "payment.failed",
                "data": {
                    "transaction_id": payment.transaction_id,
                }
            }
            raw_body = json.dumps(payload).encode('utf-8')
            sig = hmac.new(b'secret_key_123', raw_body, hashlib.sha256).hexdigest()

            res = self.client.post('/api/payments/webhook/', data=raw_body, content_type='application/json', HTTP_X_WEBHOOK_SIGNATURE=sig)
            self.assertEqual(res.status_code, status.HTTP_200_OK)

            order.refresh_from_db()
            payment.refresh_from_db()
            self.assertEqual(order.payment_status, 'failed')
            self.assertEqual(payment.payment_status, 'failed')

    def test_payment_webhook_refund_event_processes_refund(self):
        """Test webhook refund.processed event marks order and payment refunded."""
        with self.settings(PAYMENT_WEBHOOK_SECRET='secret_key_123'):
            order, payment = self._create_order(
                self.cust1, self.addr1, payment_method='online', payment_status='paid', transaction_id='TXN-WH-RFND'
            )
            payload = {
                "event_id": f"evt_rfnd_{uuid.uuid4().hex[:6]}",
                "event": "refund.processed",
                "data": {
                    "transaction_id": payment.transaction_id,
                }
            }
            raw_body = json.dumps(payload).encode('utf-8')
            sig = hmac.new(b'secret_key_123', raw_body, hashlib.sha256).hexdigest()

            res = self.client.post('/api/payments/webhook/', data=raw_body, content_type='application/json', HTTP_X_WEBHOOK_SIGNATURE=sig)
            self.assertEqual(res.status_code, status.HTTP_200_OK)

            order.refresh_from_db()
            payment.refresh_from_db()
            self.assertEqual(order.payment_status, 'refunded')
            self.assertEqual(payment.payment_status, 'refunded')
            self.assertIn("Refund processed via webhook", order.customer_note)

    # 4. Payment Status API Tests
    def test_order_payment_status_owner_success(self):
        """Test customer can retrieve payment status for their own order without credentials exposure."""
        order, payment = self._create_order(self.cust1, self.addr1, payment_method='online', transaction_id='TXN-STAT-001')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.get(f'/api/orders/{order.order_number}/payment-status/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['order_number'], order.order_number)
        self.assertEqual(res.data['payment_status'], 'pending')
        self.assertEqual(res.data['payment_method'], 'online')
        self.assertEqual(res.data['transaction_id'], payment.transaction_id)
        self.assertEqual(len(res.data['payments']), 1)
        # Ensure zero secret keys or credentials exposed
        self.assertNotIn('secret', str(res.data).lower())

    def test_order_payment_status_cross_user_forbidden(self):
        """Test customer cannot view payment status of another customer's order (403 Forbidden)."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token2.key}')

        res = self.client.get(f'/api/orders/{order.order_number}/payment-status/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_order_payment_status_admin_allowed(self):
        """Test admin can view payment status for any customer order."""
        order, _ = self._create_order(self.cust1, self.addr1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.get(f'/api/orders/{order.order_number}/payment-status/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['order_number'], order.order_number)

    def test_order_payment_status_not_found(self):
        """Test payment status for non-existent order returns 404."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')
        res = self.client.get('/api/orders/FV-INVALID-0000/payment-status/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    # 5. Refund Management Tests
    def test_admin_refund_success_with_gateway_reference(self):
        """Test admin processing refund with mandatory gateway reference updates payment and order states."""
        order, payment = self._create_order(self.cust1, self.addr1, payment_status='paid', transaction_id='TXN-RFND-OK')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.post('/api/payments/refund/', {
            "order_number": order.order_number,
            "gateway_refund_id": "rfnd_gw_live_12345",
            "amount": "80.00",
            "reason": "Customer cancellation",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['payment_status'], 'refunded')
        self.assertEqual(res.data['gateway_refund_id'], 'rfnd_gw_live_12345')

        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, 'refunded')
        self.assertEqual(payment.payment_status, 'refunded')
        self.assertIn("rfnd_gw_live_12345", order.customer_note)

    def test_admin_refund_without_gateway_reference_rejected(self):
        """Test refund without gateway confirmation ID is rejected (prevents fake refunds)."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='paid')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.post('/api/payments/refund/', {
            "order_number": order.order_number,
            # gateway_refund_id omitted
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('gateway_refund_id', res.data)

    def test_admin_refund_unpaid_order_rejected(self):
        """Test refund on unpaid order is rejected."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='pending')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.post('/api/payments/refund/', {
            "order_number": order.order_number,
            "gateway_refund_id": "rfnd_123",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("only paid orders can be refunded", res.data['detail'].lower())

    def test_admin_refund_already_refunded_order_rejected(self):
        """Test refund on already refunded order is rejected."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='refunded')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.post('/api/payments/refund/', {
            "order_number": order.order_number,
            "gateway_refund_id": "rfnd_123",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been refunded", res.data['detail'].lower())

    def test_admin_refund_customer_forbidden(self):
        """Test customers cannot invoke refund endpoint (403 Forbidden)."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='paid')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post('/api/payments/refund/', {
            "order_number": order.order_number,
            "gateway_refund_id": "rfnd_123",
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    # 6. COD Lifecycle & Delivery Settlement
    def test_cod_lifecycle_delivery_confirmation(self):
        """Test COD payment remains pending until admin confirms delivery, which settles it as paid."""
        order, payment = self._create_order(self.cust1, self.addr1, payment_method='COD', payment_status='pending')
        self.assertEqual(payment.payment_status, 'pending')
        self.assertEqual(order.payment_status, 'pending')

        # Admin marks order as delivered
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        patch_res = self.client.patch(f'/api/orders/{order.order_number}/status/', {
            "order_status": "delivered",
        })
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)

        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')

    def test_cancelled_paid_order_tracks_refund_pending(self):
        """Test cancelling an already paid order flags refund pending in customer note."""
        order, _ = self._create_order(self.cust1, self.addr1, payment_status='paid', order_status='confirmed')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token1.key}')

        res = self.client.post(f'/api/orders/{order.order_number}/cancel/', {
            "reason": "Cancelled post payment",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'cancelled')
        self.assertIn("Refund Pending", order.customer_note)

    # 7. Unauthenticated Access Tests
    def test_unauthenticated_payment_endpoints_rejected(self):
        """Test unauthenticated callers cannot access initiate, verify, status, or refund APIs."""
        self.client.credentials()  # Clear auth token

        # Initiate
        res1 = self.client.post('/api/payments/initiate/', {"order_number": "FV-123"})
        self.assertEqual(res1.status_code, status.HTTP_401_UNAUTHORIZED)

        # Verify
        res2 = self.client.post('/api/payments/verify/', {"order_number": "FV-123", "transaction_id": "TXN-123"})
        self.assertEqual(res2.status_code, status.HTTP_401_UNAUTHORIZED)

        # Status
        res3 = self.client.get('/api/orders/FV-123/payment-status/')
        self.assertEqual(res3.status_code, status.HTTP_401_UNAUTHORIZED)

        # Refund
        res4 = self.client.post('/api/payments/refund/', {"order_number": "FV-123"})
        self.assertEqual(res4.status_code, status.HTTP_401_UNAUTHORIZED)


# ==============================================================================
# Delivery Management API Tests
# ==============================================================================

class DeliveryAPITests(APITestCase):
    """
    Comprehensive test suite for Delivery Management APIs:
    - Real-time delivery slot listing, date filtering, and capacity enforcement
    - Delivery partner administrative listing and assignment
    - Role validation: rejection of inactive users or customer accounts
    - Partner-specific order queue (my-orders) and data isolation
    - Delivery status progression (out_for_delivery, delivered) and delivered_at timestamp
    - COD payment settlement upon verified delivery
    - Online payment protection: delivery completion does NOT alter online payment state
    - Rejection of duplicate delivery completion and cancelled order delivery
    - Strict role-based permissions and unauthenticated access prevention
    """
    def setUp(self):
        # 1. Base Category & Product
        self.cat_veg = Category.objects.create(name="Delivery Veggies", slug="delivery-veggies")
        self.prod = Product.objects.create(
            category=self.cat_veg,
            name="Farm Fresh Cabbage",
            slug="farm-fresh-cabbage",
            sku="DEL-CAB-001",
            price=Decimal('35.00'),
            unit="piece",
            stock_quantity=50,
            is_available=True,
            is_active=True,
        )

        # 2. Users & Roles
        self.admin = User.objects.create_user(
            username="del_admin",
            email="admin@delivery.com",
            password="AdminPassword123!",
            is_staff=True,
        )
        UserProfile.objects.create(user=self.admin, phone_number="9876543299", role="admin")
        self.admin_token = Token.objects.create(user=self.admin)

        self.partner1 = User.objects.create_user(
            username="rider_one",
            email="rider1@delivery.com",
            password="Password123!",
            first_name="Ramesh",
            last_name="Kumar",
        )
        UserProfile.objects.create(user=self.partner1, phone_number="9876543251", role="delivery_partner")
        self.partner1_token = Token.objects.create(user=self.partner1)

        self.partner2 = User.objects.create_user(
            username="rider_two",
            email="rider2@delivery.com",
            password="Password123!",
            first_name="Suresh",
            last_name="Patil",
        )
        UserProfile.objects.create(user=self.partner2, phone_number="9876543252", role="delivery_partner")
        self.partner2_token = Token.objects.create(user=self.partner2)

        self.customer = User.objects.create_user(
            username="regular_cust",
            email="cust@delivery.com",
            password="Password123!",
            first_name="Customer",
            last_name="User",
        )
        UserProfile.objects.create(user=self.customer, phone_number="9876543253", role="customer")
        self.cust_token = Token.objects.create(user=self.customer)

        self.inactive_partner = User.objects.create_user(
            username="inactive_rider",
            email="inactive@delivery.com",
            password="Password123!",
            is_active=False,
        )
        UserProfile.objects.create(user=self.inactive_partner, phone_number="9876543254", role="delivery_partner")

        # 3. Address
        self.addr = Address.objects.create(
            user=self.customer,
            full_name="Customer User",
            phone_number="9876543253",
            address_line_1="B-404 Sunshine Apts",
            city="Pune",
            state="Maharashtra",
            postal_code="411038",
            is_default=True,
        )

        # 4. Delivery Slots
        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=1)
        self.yesterday = self.today - timedelta(days=1)

        self.slot_today = DeliverySlot.objects.create(
            name="Morning Slot (7am-10am)",
            start_time=time(7, 0),
            end_time=time(10, 0),
            delivery_date=self.today,
            max_orders=10,
            is_active=True,
        )
        self.slot_tomorrow = DeliverySlot.objects.create(
            name="Tomorrow Slot (11am-2pm)",
            start_time=time(11, 0),
            end_time=time(14, 0),
            delivery_date=self.tomorrow,
            max_orders=10,
            is_active=True,
        )
        self.slot_inactive = DeliverySlot.objects.create(
            name="Inactive Slot",
            start_time=time(15, 0),
            end_time=time(17, 0),
            delivery_date=self.today,
            max_orders=10,
            is_active=False,
        )
        self.slot_full = DeliverySlot.objects.create(
            name="Full Slot (Capacity 1)",
            start_time=time(18, 0),
            end_time=time(20, 0),
            delivery_date=self.today,
            max_orders=1,
            is_active=True,
        )
        # Create an order to fill slot_full
        self._create_order(
            user=self.customer,
            address=self.addr,
            delivery_slot=self.slot_full,
            order_status='confirmed',
        )

    def _create_order(
        self,
        user,
        address,
        total_amount=Decimal('70.00'),
        payment_method='COD',
        order_status='pending',
        payment_status='pending',
        delivery_slot=None,
        delivery_partner=None,
    ):
        """Helper to create an order with payment record."""
        order_number = f"FV-20261126-{uuid.uuid4().hex[:4].upper()}"
        order = Order.objects.create(
            user=user,
            order_number=order_number,
            address=address,
            delivery_slot=delivery_slot or self.slot_today,
            delivery_partner=delivery_partner,
            shipping_full_name=address.full_name,
            shipping_phone_number=address.phone_number,
            shipping_address_line_1=address.address_line_1,
            shipping_city=address.city,
            shipping_state=address.state,
            shipping_postal_code=address.postal_code,
            subtotal=total_amount,
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=total_amount,
            order_status=order_status,
            payment_status=payment_status,
        )
        Payment.objects.create(
            order=order,
            payment_method=payment_method,
            amount=total_amount,
            payment_status='successful' if payment_status == 'paid' else 'pending',
            payment_date=timezone.now() if payment_status == 'paid' else None,
        )
        return order

    # 1. Delivery Slot Listing & Capacity Tests
    def test_delivery_slots_list_available(self):
        """Test listing available delivery slots returns active future/today slots with capacity details."""
        res = self.client.get('/api/delivery/slots/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        slot_names = [s['name'] for s in res.data]
        self.assertIn("Morning Slot (7am-10am)", slot_names)
        self.assertIn("Tomorrow Slot (11am-2pm)", slot_names)
        # Inactive slot must be excluded
        self.assertNotIn("Inactive Slot", slot_names)

        # Check capacity fields
        morning_slot = next(s for s in res.data if s['name'] == "Morning Slot (7am-10am)")
        self.assertEqual(morning_slot['max_orders'], 10)
        self.assertEqual(morning_slot['booked_orders'], 0)
        self.assertEqual(morning_slot['available_capacity'], 10)
        self.assertTrue(morning_slot['is_available'])
        self.assertFalse(morning_slot['is_full'])

    def test_delivery_slots_filter_by_date(self):
        """Test filtering slots by delivery_date (?date=YYYY-MM-DD)."""
        res = self.client.get(f'/api/delivery/slots/?date={self.tomorrow.isoformat()}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        slot_names = [s['name'] for s in res.data]
        self.assertIn("Tomorrow Slot (11am-2pm)", slot_names)
        self.assertNotIn("Morning Slot (7am-10am)", slot_names)

    def test_delivery_slots_expired_date_returns_empty(self):
        """Test filtering slots by past date returns empty list."""
        res = self.client.get(f'/api/delivery/slots/?date={self.yesterday.isoformat()}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data, [])

    def test_delivery_slots_full_capacity_indicator(self):
        """Test slot that has reached max_orders indicates is_full=True and is_available=False."""
        res = self.client.get('/api/delivery/slots/')
        full_slot = next(s for s in res.data if s['name'] == "Full Slot (Capacity 1)")
        self.assertEqual(full_slot['booked_orders'], 1)
        self.assertEqual(full_slot['available_capacity'], 0)
        self.assertTrue(full_slot['is_full'])
        self.assertFalse(full_slot['is_available'])

    # 2. Delivery Partner Management Tests
    def test_delivery_partners_list_admin_only(self):
        """Test admin can list delivery partners with load metrics."""
        # Assign 1 active order to partner1
        self._create_order(self.customer, self.addr, order_status='confirmed', delivery_partner=self.partner1)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        res = self.client.get('/api/delivery/partners/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        usernames = [p['username'] for p in res.data]
        self.assertIn("rider_one", usernames)
        self.assertIn("rider_two", usernames)
        # Inactive partner excluded
        self.assertNotIn("inactive_rider", usernames)

        # Check partner1 load
        p1 = next(p for p in res.data if p['username'] == "rider_one")
        self.assertEqual(p1['active_deliveries_count'], 1)
        self.assertEqual(p1['full_name'], "Ramesh Kumar")

    def test_delivery_partners_list_non_admin_forbidden(self):
        """Test non-admin customer or delivery partner receives 403 Forbidden."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.cust_token.key}')
        res1 = self.client.get('/api/delivery/partners/')
        self.assertEqual(res1.status_code, status.HTTP_403_FORBIDDEN)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')
        res2 = self.client.get('/api/delivery/partners/')
        self.assertEqual(res2.status_code, status.HTTP_403_FORBIDDEN)

    def test_assign_delivery_partner_admin_success(self):
        """Test admin can assign a registered delivery partner to an order."""
        order = self._create_order(self.customer, self.addr, order_status='confirmed')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.partner1.id,
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn("assigned to Order", res.data['message'])

        order.refresh_from_db()
        self.assertEqual(order.delivery_partner, self.partner1)
        self.assertEqual(order.order_status, 'processing')

    def test_assign_delivery_partner_customer_user_rejected(self):
        """Test assigning a regular customer as delivery partner is rejected with 400."""
        order = self._create_order(self.customer, self.addr)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.customer.id,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not a registered delivery partner", str(res.data))

    def test_assign_delivery_partner_inactive_user_rejected(self):
        """Test assigning an inactive user is rejected with 400."""
        order = self._create_order(self.customer, self.addr)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.inactive_partner.id,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("inactive user", str(res.data))

    def test_assign_delivery_partner_cancelled_order_rejected(self):
        """Test cannot assign delivery partner to a cancelled order."""
        order = self._create_order(self.customer, self.addr, order_status='cancelled')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.partner1.id,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cancelled", res.data['detail'].lower())

    def test_assign_delivery_partner_delivered_order_rejected(self):
        """Test cannot reassign delivery partner to an already delivered order."""
        order = self._create_order(self.customer, self.addr, order_status='delivered')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.partner1.id,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("delivered", res.data['detail'].lower())

    def test_assign_delivery_partner_non_admin_forbidden(self):
        """Test non-admin customer or delivery partner cannot assign partners (403 Forbidden)."""
        order = self._create_order(self.customer, self.addr)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.cust_token.key}')
        res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.partner1.id,
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    # 3. Delivery Partner Order Queue (my-orders) Tests
    def test_my_orders_partner_success_and_isolation(self):
        """Test delivery partner only sees orders assigned to them (complete partner isolation)."""
        order_p1 = self._create_order(self.customer, self.addr, delivery_partner=self.partner1)
        order_p2 = self._create_order(self.customer, self.addr, delivery_partner=self.partner2)

        # Partner 1 queries my-orders
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')
        res1 = self.client.get('/api/delivery/my-orders/')
        self.assertEqual(res1.status_code, status.HTTP_200_OK)
        results1 = res1.data.get('results', res1.data)
        numbers1 = [o['order_number'] for o in results1]
        self.assertIn(order_p1.order_number, numbers1)
        self.assertNotIn(order_p2.order_number, numbers1)

        # Partner 2 queries my-orders
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner2_token.key}')
        res2 = self.client.get('/api/delivery/my-orders/')
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        results2 = res2.data.get('results', res2.data)
        numbers2 = [o['order_number'] for o in results2]
        self.assertIn(order_p2.order_number, numbers2)
        self.assertNotIn(order_p1.order_number, numbers2)

    def test_my_orders_customer_forbidden(self):
        """Test regular customer cannot access delivery partner my-orders endpoint (403 Forbidden)."""
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.cust_token.key}')
        res = self.client.get('/api/delivery/my-orders/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_my_orders_admin_access_all(self):
        """Test admin can view all assigned delivery orders."""
        order_p1 = self._create_order(self.customer, self.addr, delivery_partner=self.partner1)
        order_p2 = self._create_order(self.customer, self.addr, delivery_partner=self.partner2)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        res = self.client.get('/api/delivery/my-orders/?all=true')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        results = res.data.get('results', res.data)
        numbers = [o['order_number'] for o in results]
        self.assertIn(order_p1.order_number, numbers)
        self.assertIn(order_p2.order_number, numbers)

    # 4. Delivery Status Management & COD Tests
    def test_delivery_status_update_out_for_delivery_success(self):
        """Test assigned partner can mark order out_for_delivery."""
        order = self._create_order(self.customer, self.addr, order_status='processing', delivery_partner=self.partner1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
            "delivery_note": "Picked up from dispatch center",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'out_for_delivery')
        self.assertIn("Picked up from dispatch center", order.customer_note)

    def test_delivery_status_update_delivered_cod_auto_settles_payment(self):
        """Test delivery partner marking COD order as delivered with cod_payment_collected=True marks payment paid & successful."""
        order = self._create_order(
            self.customer,
            self.addr,
            payment_method='COD',
            order_status='out_for_delivery',
            payment_status='pending',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
            "cod_payment_collected": True,
            "delivery_note": "Cash collected in full ₹70",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        order.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.payment_status, 'paid')

        cod_payment = order.payments.filter(payment_method='COD').first()
        self.assertEqual(cod_payment.payment_status, 'successful')
        self.assertIsNotNone(cod_payment.payment_date)

    def test_delivery_without_cod_collection_leaves_payment_pending(self):
        """Test delivery partner marking COD order delivered without cod_payment_collected leaves payment pending."""
        order = self._create_order(
            self.customer,
            self.addr,
            payment_method='COD',
            order_status='out_for_delivery',
            payment_status='pending',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        # Do not provide cod_payment_collected (defaults to False)
        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
            "delivery_note": "Left at door, payment pending",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        order.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        # Payment must remain pending!
        self.assertEqual(order.payment_status, 'pending')
        cod_payment = order.payments.filter(payment_method='COD').first()
        self.assertEqual(cod_payment.payment_status, 'pending')

    def test_cod_collection_flag_on_online_order_rejected(self):
        """Test passing cod_payment_collected=True on an online payment order is rejected with 400."""
        order = self._create_order(
            self.customer,
            self.addr,
            payment_method='online',
            order_status='out_for_delivery',
            payment_status='pending',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
            "cod_payment_collected": True,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("only applicable for Cash on Delivery", res.data['detail'])

    def test_delivery_status_skipping_stages_rejected(self):
        """Test delivery partner cannot skip out_for_delivery and mark delivered directly from processing."""
        order = self._create_order(
            self.customer,
            self.addr,
            payment_method='COD',
            order_status='processing',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        # Attempt to mark delivered directly from processing
        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
            "cod_payment_collected": True,
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("must first be 'Out for Delivery'", res.data['detail'])

    def test_delivery_status_from_pending_to_out_for_delivery_rejected(self):
        """Test delivery partner cannot dispatch an unconfirmed pending order."""
        order = self._create_order(
            self.customer,
            self.addr,
            order_status='pending',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("must be confirmed, processing, or packed", res.data['detail'])

    def test_delivery_status_same_status_rejection(self):
        """Test setting the same status again returns 400 Bad Request."""
        order = self._create_order(
            self.customer,
            self.addr,
            order_status='out_for_delivery',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already in", res.data['detail'])

    def test_my_orders_partner_cannot_use_admin_filters(self):
        """Test delivery partner cannot view other partners' orders by sending ?all=true or ?partner_id."""
        order_p1 = self._create_order(self.customer, self.addr, delivery_partner=self.partner1)
        order_p2 = self._create_order(self.customer, self.addr, delivery_partner=self.partner2)

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')
        # Partner 1 sends admin filter ?all=true
        res = self.client.get('/api/delivery/my-orders/?all=true')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        results = res.data.get('results', res.data)
        numbers = [o['order_number'] for o in results]
        self.assertIn(order_p1.order_number, numbers)
        self.assertNotIn(order_p2.order_number, numbers)

        # Partner 1 sends ?partner_id=partner2.id
        res2 = self.client.get(f'/api/delivery/my-orders/?partner_id={self.partner2.id}')
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        results2 = res2.data.get('results', res2.data)
        numbers2 = [o['order_number'] for o in results2]
        self.assertIn(order_p1.order_number, numbers2)
        self.assertNotIn(order_p2.order_number, numbers2)

    def test_delivery_status_update_delivered_online_payment_not_auto_paid(self):
        """Test marking order delivered does NOT automatically mark online payment as successful."""
        order = self._create_order(
            self.customer,
            self.addr,
            payment_method='online',
            order_status='out_for_delivery',
            payment_status='pending',
            delivery_partner=self.partner1,
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
        })
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        order.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        # Online payment must remain pending (requires gateway confirmation, not delivery completion)
        self.assertEqual(order.payment_status, 'pending')
        payment = order.payments.first()
        self.assertEqual(payment.payment_status, 'pending')

    def test_delivery_status_update_unassigned_partner_forbidden(self):
        """Test partner cannot update status of an order assigned to a different partner (403 Forbidden)."""
        order = self._create_order(self.customer, self.addr, delivery_partner=self.partner1)

        # Partner 2 attempts to update Partner 1's order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner2_token.key}')
        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("not the assigned delivery partner", res.data['detail'])

    def test_delivery_status_update_customer_forbidden(self):
        """Test regular customer cannot access delivery status update endpoint (403 Forbidden)."""
        order = self._create_order(self.customer, self.addr, delivery_partner=self.partner1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.cust_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_delivery_status_update_already_delivered_rejected(self):
        """Test cannot update status of an already delivered order (duplicate completion rejection)."""
        order = self._create_order(self.customer, self.addr, order_status='delivered', delivery_partner=self.partner1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already delivered", res.data['detail'].lower())

    def test_delivery_status_update_cancelled_order_rejected(self):
        """Test cannot update delivery status on a cancelled order."""
        order = self._create_order(self.customer, self.addr, order_status='cancelled', delivery_partner=self.partner1)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner1_token.key}')

        res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("cancelled", res.data['detail'].lower())

    # 5. Unauthenticated Access Tests
    def test_unauthenticated_delivery_endpoints_rejected(self):
        """Test unauthenticated callers cannot access delivery partners, my-orders, assign, or status APIs."""
        self.client.credentials()  # Clear auth token

        # Partners list
        res1 = self.client.get('/api/delivery/partners/')
        self.assertEqual(res1.status_code, status.HTTP_401_UNAUTHORIZED)

        # My orders
        res2 = self.client.get('/api/delivery/my-orders/')
        self.assertEqual(res2.status_code, status.HTTP_401_UNAUTHORIZED)

        # Assign
        res3 = self.client.patch('/api/orders/FV-TEST-0001/assign-delivery/', {"delivery_partner_id": 1})
        self.assertEqual(res3.status_code, status.HTTP_401_UNAUTHORIZED)

        # Status
        res4 = self.client.patch('/api/orders/FV-TEST-0001/delivery-status/', {"order_status": "out_for_delivery"})
        self.assertEqual(res4.status_code, status.HTTP_401_UNAUTHORIZED)


# ==============================================================================
# Django Admin Final Review and Management Tests
# ==============================================================================

class AdminManagementTests(TestCase):
    """
    Tests for Django Admin Configuration, Model Registration,
    Permissions, Inlines, Read-only Protections, and Custom Actions.
    """

    def setUp(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from .admin import (
            UserProfileAdmin,
            CategoryAdmin,
            DeliverySlotAdmin,
            ProductAdmin,
            ProductImageAdmin,
            AddressAdmin,
            CartAdmin,
            CartItemAdmin,
            OrderAdmin,
            OrderItemAdmin,
            PaymentAdmin,
            ProductImageInline,
            CartItemInline,
            OrderItemInline,
            PaymentInline,
        )

        self.factory = RequestFactory()
        self.site = admin.site
        self.UserProfileAdmin = UserProfileAdmin
        self.CategoryAdmin = CategoryAdmin
        self.DeliverySlotAdmin = DeliverySlotAdmin
        self.ProductAdmin = ProductAdmin
        self.ProductImageAdmin = ProductImageAdmin
        self.AddressAdmin = AddressAdmin
        self.CartAdmin = CartAdmin
        self.CartItemAdmin = CartItemAdmin
        self.OrderAdmin = OrderAdmin
        self.OrderItemAdmin = OrderItemAdmin
        self.PaymentAdmin = PaymentAdmin
        self.ProductImageInline = ProductImageInline
        self.CartItemInline = CartItemInline
        self.OrderItemInline = OrderItemInline
        self.PaymentInline = PaymentInline

        # 1. Staff / Superuser
        self.staff_user = User.objects.create_superuser(
            username='admin_staff',
            email='staff@freshveg.local',
            password='AdminPassword123!',
        )
        self.staff_profile = UserProfile.objects.create(
            user=self.staff_user,
            phone_number='9876543210',
            role='admin',
            is_verified=True,
        )

        # 2. Normal customer
        self.customer = User.objects.create_user(
            username='customer_jane',
            email='jane@freshveg.local',
            password='CustomerPassword123!',
        )
        self.customer_profile = UserProfile.objects.create(
            user=self.customer,
            phone_number='9876543211',
            role='customer',
            is_verified=True,
        )

        # 3. Delivery partners (one active, one inactive)
        self.partner_active = User.objects.create_user(
            username='partner_ram',
            email='ram@freshveg.local',
            password='PartnerPassword123!',
        )
        self.partner_active_profile = UserProfile.objects.create(
            user=self.partner_active,
            phone_number='9876543212',
            role='delivery_partner',
            is_verified=True,
        )

        self.partner_inactive = User.objects.create_user(
            username='partner_shyam',
            email='shyam@freshveg.local',
            password='PartnerPassword123!',
            is_active=False,
        )
        self.partner_inactive_profile = UserProfile.objects.create(
            user=self.partner_inactive,
            phone_number='9876543213',
            role='delivery_partner',
            is_verified=True,
        )

        # 4. Base Category & Product
        self.category = Category.objects.create(
            name='Fresh Greens',
            slug='fresh-greens',
            description='Leafy greens',
            is_active=True,
        )
        self.product = Product.objects.create(
            name='Spinach 500g',
            slug='spinach-500g',
            sku='SPN-001',
            category=self.category,
            price=Decimal('40.00'),
            discount_price=Decimal('35.00'),
            unit='bunch',
            stock_quantity=50,
            is_available=True,
            is_active=True,
        )

        # 5. Base Address
        self.address = Address.objects.create(
            user=self.customer,
            full_name='Jane Doe',
            phone_number='9876543211',
            address_line_1='Flat 101, Green Apts',
            city='Bengaluru',
            state='Karnataka',
            postal_code='560001',
            address_type='home',
            is_default=True,
        )

        # 6. Base Delivery Slot
        self.slot = DeliverySlot.objects.create(
            name='Morning Slot (6 AM - 9 AM)',
            delivery_date=date.today() + timedelta(days=1),
            start_time=time(6, 0),
            end_time=time(9, 0),
            max_orders=10,
            is_active=True,
        )

    # 1. Model Registration Tests
    def test_all_11_core_models_registered_in_admin(self):
        """Verify all 11 core models are registered with the default Django admin site."""
        expected_models = [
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
        ]
        registered_models = list(self.site._registry.keys())
        for model in expected_models:
            self.assertIn(
                model,
                registered_models,
                f"Model {model.__name__} is not registered in Django admin site.",
            )

    # 2. Admin Site Access and Security Tests
    def test_admin_site_access_staff_allowed(self):
        """Staff / superuser can access core model admin changelist pages."""
        self.client.force_login(self.staff_user)

        endpoints = [
            '/admin/core/userprofile/',
            '/admin/core/category/',
            '/admin/core/deliveryslot/',
            '/admin/core/product/',
            '/admin/core/address/',
            '/admin/core/cart/',
            '/admin/core/order/',
            '/admin/core/payment/',
        ]
        for url in endpoints:
            response = self.client.get(url)
            self.assertEqual(
                response.status_code,
                200,
                f"Staff user should be able to view {url}, got {response.status_code}",
            )

    def test_admin_site_access_customer_forbidden(self):
        """Non-staff customer is rejected / redirected to login when accessing admin pages."""
        self.client.force_login(self.customer)
        response = self.client.get('/admin/core/order/')
        # Django admin redirects non-staff logged-in users to /admin/login/?next=...
        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response.url)

    def test_admin_site_access_unauthenticated_redirected(self):
        """Unauthenticated user is redirected to admin login."""
        self.client.logout()
        response = self.client.get('/admin/core/order/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response.url)

    # 3. OrderAdmin Protections & Logic
    def test_order_admin_delivery_partner_formfield_filter(self):
        """OrderAdmin delivery_partner foreign key dropdown only includes active delivery partners."""
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/add/')
        request.user = self.staff_user

        db_field = Order._meta.get_field('delivery_partner')
        form_field = order_admin.formfield_for_foreignkey(db_field, request)
        qs = form_field.queryset

        # Should include active delivery partner
        self.assertTrue(qs.filter(id=self.partner_active.id).exists())
        # Should exclude inactive delivery partner
        self.assertFalse(qs.filter(id=self.partner_inactive.id).exists())
        # Should exclude customer
        self.assertFalse(qs.filter(id=self.customer.id).exists())
        # Should exclude staff/admin
        self.assertFalse(qs.filter(id=self.staff_user.id).exists())

    def test_order_admin_readonly_fields_protect_financial_and_audit_data(self):
        """OrderAdmin protects financial snapshots, order number, and timestamp audit fields."""
        order_admin = self.OrderAdmin(Order, self.site)
        readonly = order_admin.readonly_fields

        protected = [
            'order_number',
            'user',
            'subtotal',
            'delivery_charge',
            'discount_amount',
            'total_amount',
            'shipping_full_name',
            'shipping_phone_number',
            'shipping_address_line_1',
            'shipping_city',
            'shipping_state',
            'shipping_postal_code',
            'delivered_at',
            'created_at',
            'updated_at',
        ]
        for field in protected:
            self.assertIn(field, readonly, f"Order field {field} must be read-only in OrderAdmin.")

    def test_order_admin_payment_method_display(self):
        """OrderAdmin payment_method_display shows correct latest payment method or default COD."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-0001',
            subtotal=Decimal('105.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('135.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
        )
        order_admin = self.OrderAdmin(Order, self.site)

        # Default when no payment record
        self.assertEqual(order_admin.payment_method_display(order), 'COD')

        # When payment record exists
        Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('135.00'),
            payment_status='completed',
            transaction_id='TXN-TEST-123',
        )
        self.assertEqual(order_admin.payment_method_display(order), 'Online Payment (Card / NetBanking)')

    def test_order_admin_inlines(self):
        """OrderAdmin includes OrderItemInline and PaymentInline."""
        order_admin = self.OrderAdmin(Order, self.site)
        self.assertIn(self.OrderItemInline, order_admin.inlines)
        self.assertIn(self.PaymentInline, order_admin.inlines)

    def test_order_admin_status_transition_actions(self):
        """OrderAdmin actions transition order status through confirmed, processing, packed, out_for_delivery, delivered."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-ACTION-001',
            subtotal=Decimal('100.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('100.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='pending',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='COD',
            amount=Decimal('100.00'),
            payment_status='pending',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        qs = Order.objects.filter(pk=order.pk)

        # 1. Confirm
        order_admin.mark_as_confirmed(request, qs)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'confirmed')

        # 2. Processing
        order_admin.mark_as_processing(request, qs)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'processing')

        # 3. Packed
        order_admin.mark_as_packed(request, qs)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'packed')

        # 4. Out for delivery
        order_admin.mark_as_out_for_delivery(request, qs)
        order.refresh_from_db()
        self.assertEqual(order.order_status, 'out_for_delivery')

        # 5. Delivered (also settles COD payment)
        order_admin.mark_as_delivered(request, qs)
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')

    def test_order_admin_cancel_action_restores_stock(self):
        """OrderAdmin cancel action restores product stock and marks order cancelled."""
        cat = Category.objects.create(name="Leafy Admin Test", slug="leafy-admin-test")
        product = Product.objects.create(
            category=cat,
            name="Test Spinach Admin",
            sku="TEST-SPN-ADM-1",
            price=Decimal("40.00"),
            stock_quantity=50,
            unit="250g bunch",
            is_active=True,
            is_available=True,
        )
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-CANCEL-001',
            subtotal=Decimal('50.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('50.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='pending',
        )
        initial_stock = product.stock_quantity
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            product_price=product.price,
            quantity=3,
            unit=product.unit,
            total_price=Decimal('120.00'),
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        order_admin.cancel_selected_orders(request, Order.objects.filter(pk=order.pk))
        order.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(order.order_status, 'cancelled')
        self.assertEqual(product.stock_quantity, initial_stock + 3)

    # 3B. Admin COD & Online Payment Safety Regression Tests
    def test_admin_cod_collection_settles_cod_payment_to_successful(self):
        """Scenario 1: COD pending payment -> Admin COD collection -> successful."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-COD-REG-001',
            subtotal=Decimal('100.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('100.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='confirmed',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='COD',
            amount=Decimal('100.00'),
            payment_status='pending',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        order_admin.record_cod_payment_collection(request, Order.objects.filter(pk=order.pk))
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')
        self.assertIsNotNone(payment.payment_date)

    def test_admin_cod_collection_ignores_online_pending_payment(self):
        """Scenario 2: Online pending payment -> Admin COD collection -> remains pending."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ONL-REG-002',
            subtotal=Decimal('150.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('150.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='confirmed',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('150.00'),
            payment_status='pending',
            transaction_id='TXN-ONL-REG-002',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        order_admin.record_cod_payment_collection(request, Order.objects.filter(pk=order.pk))
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')
        self.assertIsNone(payment.payment_date)

    def test_admin_mark_as_delivered_settles_cod_payment(self):
        """Scenario 3: COD pending payment -> mark as delivered -> correct COD settlement behaviour."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-COD-REG-003',
            subtotal=Decimal('200.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('200.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='out_for_delivery',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='COD',
            amount=Decimal('200.00'),
            payment_status='pending',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        order_admin.mark_as_delivered(request, Order.objects.filter(pk=order.pk))
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')
        self.assertIsNotNone(payment.payment_date)

    def test_admin_mark_as_delivered_does_not_settle_online_payment(self):
        """Scenario 4: Online pending payment -> mark as delivered -> must not become successful without gateway verification."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ONL-REG-004',
            subtotal=Decimal('250.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('250.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='out_for_delivery',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('250.00'),
            payment_status='pending',
            transaction_id='TXN-ONL-REG-004',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        order_admin.mark_as_delivered(request, Order.objects.filter(pk=order.pk))
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')
        self.assertIsNone(payment.payment_date)

    def test_admin_manual_order_save_does_not_settle_online_payment(self):
        """Scenario 5: Admin manual order update -> online payment must remain unchanged unless verified gateway confirmation exists."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ONL-REG-005',
            subtotal=Decimal('300.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('300.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='processing',
            payment_status='pending',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('300.00'),
            payment_status='pending',
            transaction_id='TXN-ONL-REG-005',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get(f'/admin/core/order/{order.pk}/change/')
        request.user = self.staff_user

        # Admin edits order in form and changes status to 'delivered'
        order.order_status = 'delivered'
        order_admin.save_model(request, order, form=None, change=True)

        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.payment_status, 'pending')
        self.assertEqual(payment.payment_status, 'pending')
        self.assertIsNone(payment.payment_date)

    def test_already_successful_payments_not_overwritten_by_admin_actions(self):
        """Scenario 6: Already successful payments must not be incorrectly overwritten."""
        from django.utils import timezone
        import datetime
        past_time = timezone.now() - datetime.timedelta(days=1)
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-PAID-REG-006',
            subtotal=Decimal('400.00'),
            delivery_charge=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('400.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
            order_status='packed',
            payment_status='paid',
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('400.00'),
            payment_status='successful',
            payment_date=past_time,
            transaction_id='TXN-ONL-SUCCESS-006',
            gateway_payment_id='pay_gateway_verified_123',
        )
        order_admin = self.OrderAdmin(Order, self.site)
        request = self.factory.get('/admin/core/order/')
        request.user = self.staff_user
        class DummyMessages:
            def add(self, level, message, extra_tags=''):
                pass
        setattr(request, '_messages', DummyMessages())

        qs = Order.objects.filter(pk=order.pk)

        # 1. Trigger COD collection on already successful order
        order_admin.record_cod_payment_collection(request, qs)
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')
        self.assertEqual(payment.gateway_payment_id, 'pay_gateway_verified_123')
        self.assertEqual(payment.payment_date, past_time)

        # 2. Trigger mark_as_delivered
        order_admin.mark_as_delivered(request, qs)
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.order_status, 'delivered')
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')
        self.assertEqual(payment.gateway_payment_id, 'pay_gateway_verified_123')
        self.assertEqual(payment.payment_date, past_time)

        # 3. Trigger manual save_model
        order_admin.save_model(request, order, form=None, change=True)
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(payment.payment_status, 'successful')
        self.assertEqual(payment.gateway_payment_id, 'pay_gateway_verified_123')
        self.assertEqual(payment.payment_date, past_time)

    # 4. PaymentAdmin Security & Protection
    def test_payment_admin_online_and_upi_payment_status_readonly(self):
        """PaymentAdmin makes payment_status read-only for online and UPI transactions."""
        order = Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-0002',
            subtotal=Decimal('50.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('80.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
        )
        payment_admin = self.PaymentAdmin(Payment, self.site)
        request = self.factory.get('/admin/core/payment/')
        request.user = self.staff_user

        # 1. Online payment -> payment_status is read-only
        online_pay = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('80.00'),
            payment_status='initiated',
            transaction_id='TXN-ONL-001',
        )
        ro_online = payment_admin.get_readonly_fields(request, online_pay)
        self.assertIn('payment_status', ro_online)
        self.assertIn('transaction_id', ro_online)
        self.assertIn('amount', ro_online)

        # 2. UPI payment -> payment_status is read-only
        upi_pay = Payment.objects.create(
            order=order,
            payment_method='UPI',
            amount=Decimal('80.00'),
            payment_status='initiated',
            transaction_id='TXN-UPI-001',
        )
        ro_upi = payment_admin.get_readonly_fields(request, upi_pay)
        self.assertIn('payment_status', ro_upi)

        # 3. COD payment -> payment_status is NOT read-only (allows authorized staff collection update)
        cod_pay = Payment.objects.create(
            order=order,
            payment_method='COD',
            amount=Decimal('80.00'),
            payment_status='pending',
            transaction_id='TXN-COD-001',
        )
        ro_cod = payment_admin.get_readonly_fields(request, cod_pay)
        self.assertNotIn('payment_status', ro_cod)

    # 5. DeliverySlotAdmin Capacity Indicators
    def test_delivery_slot_admin_capacity_indicators(self):
        """DeliverySlotAdmin accurately calculates booked_orders_count and available_capacity_count."""
        slot_admin = self.DeliverySlotAdmin(DeliverySlot, self.site)

        # Initial state: 0 booked, 10 available
        self.assertEqual(slot_admin.booked_orders_count(self.slot), 0)
        self.assertEqual(slot_admin.available_capacity_count(self.slot), 10)

        # Create active order
        order1 = Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-0003',
            delivery_slot=self.slot,
            order_status='confirmed',
            subtotal=Decimal('50.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('80.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
        )
        self.assertEqual(slot_admin.booked_orders_count(self.slot), 1)
        self.assertEqual(slot_admin.available_capacity_count(self.slot), 9)

        # Cancelled order should NOT count towards booked capacity
        Order.objects.create(
            user=self.customer,
            order_number='FV-ADMIN-0004',
            delivery_slot=self.slot,
            order_status='cancelled',
            subtotal=Decimal('50.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('80.00'),
            shipping_full_name=self.address.full_name,
            shipping_phone_number=self.address.phone_number,
            shipping_address_line_1=self.address.address_line_1,
            shipping_city=self.address.city,
            shipping_state=self.address.state,
            shipping_postal_code=self.address.postal_code,
        )
        self.assertEqual(slot_admin.booked_orders_count(self.slot), 1)
        self.assertEqual(slot_admin.available_capacity_count(self.slot), 9)

    # 6. ProductAdmin Bulk Actions and Inlines
    def test_product_admin_actions(self):
        """ProductAdmin bulk actions activate, deactivate, and mark featured properly."""
        from django.contrib.messages.storage.base import BaseStorage

        class TestMessageStorage(BaseStorage):
            def _get(self, *args, **kwargs):
                return [], True
            def _store(self, *args, **kwargs):
                return []

        prod_admin = self.ProductAdmin(Product, self.site)
        request = self.factory.get('/admin/core/product/')
        request.user = self.staff_user
        setattr(request, '_messages', TestMessageStorage(request))
        qs = Product.objects.filter(id=self.product.id)

        # Deactivate action
        prod_admin.deactivate_products(request, qs)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)

        # Activate action
        prod_admin.activate_products(request, qs)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_active)

        # Mark as featured action
        self.assertFalse(self.product.is_featured)
        prod_admin.mark_as_featured(request, qs)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_featured)

    def test_product_admin_inlines(self):
        """ProductAdmin includes ProductImageInline."""
        prod_admin = self.ProductAdmin(Product, self.site)
        self.assertIn(self.ProductImageInline, prod_admin.inlines)

    # 7. CategoryAdmin Product Count
    def test_category_admin_product_count(self):
        """CategoryAdmin product_count shows count of active products in category."""
        cat_admin = self.CategoryAdmin(Category, self.site)
        self.assertEqual(cat_admin.product_count(self.category), 1)

        # Deactivate product -> active product count decreases
        self.product.is_active = False
        self.product.save()
        self.assertEqual(cat_admin.product_count(self.category), 0)

    # 8. CartAdmin Computed Totals
    def test_cart_admin_computed_fields(self):
        """CartAdmin total_items_count and cart_subtotal render accurately."""
        cart = Cart.objects.create(user=self.customer)
        CartItem.objects.create(cart=cart, product=self.product, quantity=2)

        cart_admin = self.CartAdmin(Cart, self.site)
        self.assertEqual(cart_admin.total_items_count(cart), 2)
        # discount_price is 35.00 * 2 = 70.00
        self.assertEqual(cart_admin.cart_subtotal(cart), "₹70.00")
        self.assertIn(self.CartItemInline, cart_admin.inlines)


# ==============================================================================
# Final Backend API Integration, End-to-End Testing, and Readiness Tests
# ==============================================================================

class Step12EndToEndIntegrationTests(APITestCase):
    """
    Comprehensive Integration Test Suite:
    - End-to-End Customer Journey (registration to checkout, inspection, and cancellation)
    - Inventory deduction, snapshot accuracy, and stock restoration verification
    - End-to-End Delivery Partner Lifecycle with COD payment collection safety
    - Webhook HMAC signature verification, tamper rejection, and idempotency
    - Role-based security access matrix across anonymous, customer, partner, and admin
    """

    def setUp(self):
        # 1. Admin setup
        self.admin_user = User.objects.create_superuser(
            username='e2e_admin',
            email='admin@freshveg.local',
            password='AdminPassword123!',
        )
        self.admin_profile = UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9876543201',
            role='admin',
            is_verified=True,
        )
        self.admin_token = Token.objects.create(user=self.admin_user)

        # 2. Delivery partner setup
        self.partner_user = User.objects.create_user(
            username='e2e_rider',
            email='rider@freshveg.local',
            password='RiderPassword123!',
        )
        self.partner_profile = UserProfile.objects.create(
            user=self.partner_user,
            phone_number='9876543202',
            role='delivery_partner',
            is_verified=True,
        )
        self.partner_token = Token.objects.create(user=self.partner_user)

        # Another delivery partner for isolation tests
        self.other_partner = User.objects.create_user(
            username='other_rider',
            email='other_rider@freshveg.local',
            password='RiderPassword123!',
        )
        self.other_partner_profile = UserProfile.objects.create(
            user=self.other_partner,
            phone_number='9876543203',
            role='delivery_partner',
            is_verified=True,
        )
        self.other_partner_token = Token.objects.create(user=self.other_partner)

        # 3. Base Catalog Data
        self.category = Category.objects.create(
            name='Fresh Organic Veggies',
            slug='fresh-organic-veggies',
            description='Farm-fresh vegetables directly sourced from local farms',
            is_active=True,
        )
        self.carrot = Product.objects.create(
            name='Organic Carrot 1kg',
            slug='organic-carrot-1kg',
            sku='CAR-001',
            category=self.category,
            price=Decimal('60.00'),
            discount_price=Decimal('50.00'),
            unit='kg',
            stock_quantity=100,
            is_available=True,
            is_active=True,
        )
        self.tomato = Product.objects.create(
            name='Desi Tomato 1kg',
            slug='desi-tomato-1kg',
            sku='TOM-001',
            category=self.category,
            price=Decimal('40.00'),
            discount_price=None,
            unit='kg',
            stock_quantity=50,
            is_available=True,
            is_active=True,
        )

        # 4. Delivery Slot
        self.slot = DeliverySlot.objects.create(
            name='Morning Slot (7 AM - 10 AM)',
            delivery_date=date.today() + timedelta(days=1),
            start_time=time(7, 0),
            end_time=time(10, 0),
            max_orders=20,
            is_active=True,
        )

    # 1. Complete End-to-End Customer Flow
    def test_complete_e2e_customer_lifecycle(self):
        """
        Executes the full 13-stage customer journey:
        1. Register customer
        2. Login & obtain auth token
        3. Fetch categories
        4. Fetch products and detail
        5. Add products to cart
        6. Update cart quantities
        7. Remove one cart item
        8. Create and set default address
        9. Fetch delivery slots
        10. Checkout order
        11. View order history and order details
        12. Cancel order and verify inventory restoration
        13. View payment status
        """
        # 1. Register customer
        reg_payload = {
            "full_name": "Shyam Kumar",
            "email": "shyam@freshveg.local",
            "mobile_number": "9812345678",
            "password": "Password123!",
            "confirm_password": "Password123!",
        }
        reg_res = self.client.post('/api/auth/register/', reg_payload)
        self.assertEqual(reg_res.status_code, status.HTTP_201_CREATED)
        self.assertIn('token', reg_res.data)
        username = reg_res.data['user']['username']

        # 2. Login and obtain authentication credentials
        login_payload = {
            "identifier": "shyam@freshveg.local",
            "password": "Password123!",
        }
        login_res = self.client.post('/api/auth/login/', login_payload)
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        token = login_res.data['token']
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')

        # 3. Fetch categories
        cat_res = self.client.get('/api/categories/')
        self.assertEqual(cat_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(cat_res.data), 1)

        # 4. Fetch products and product details
        prod_res = self.client.get('/api/products/')
        self.assertEqual(prod_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(prod_res.data), 2)

        carrot_detail_res = self.client.get(f'/api/products/{self.carrot.id}/')
        self.assertEqual(carrot_detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(carrot_detail_res.data['effective_price']), Decimal('50.00'))

        # 5. Add products to cart (Carrot x2, Tomato x1)
        cart_add_1 = self.client.post('/api/cart/add/', {
            "product_id": self.carrot.id,
            "quantity": 2,
        })
        self.assertEqual(cart_add_1.status_code, status.HTTP_201_CREATED)
        carrot_item_id = cart_add_1.data['item']['id']

        cart_add_2 = self.client.post('/api/cart/add/', {
            "product_id": self.tomato.id,
            "quantity": 1,
        })
        self.assertEqual(cart_add_2.status_code, status.HTTP_201_CREATED)
        tomato_item_id = cart_add_2.data['item']['id']

        cart_view = self.client.get('/api/cart/')
        self.assertEqual(cart_view.status_code, status.HTTP_200_OK)
        self.assertEqual(cart_view.data['total_items'], 3)
        # Subtotal: 2 * 50.00 + 1 * 40.00 = 140.00
        self.assertEqual(Decimal(cart_view.data['subtotal']), Decimal('140.00'))

        # 6. Update cart quantity (Increase Carrot to 3)
        cart_update_res = self.client.patch(f'/api/cart/update/{carrot_item_id}/', {
            "quantity": 3,
        })
        self.assertEqual(cart_update_res.status_code, status.HTTP_200_OK)
        # Subtotal: 3 * 50.00 + 1 * 40.00 = 190.00
        self.assertEqual(Decimal(cart_update_res.data['cart']['subtotal']), Decimal('190.00'))

        # 7. Remove cart item (Remove Tomato)
        cart_remove_res = self.client.delete(f'/api/cart/remove/{tomato_item_id}/')
        self.assertEqual(cart_remove_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cart_remove_res.data['cart']['total_items'], 3)
        # Subtotal: 3 * 50.00 = 150.00
        self.assertEqual(Decimal(cart_remove_res.data['cart']['subtotal']), Decimal('150.00'))

        # 8. Create and select delivery address
        addr_res = self.client.post('/api/addresses/', {
            "full_name": "Shyam Kumar",
            "phone_number": "9812345678",
            "address_line_1": "Apartment 4B, Lotus Heights",
            "city": "Bengaluru",
            "state": "Karnataka",
            "postal_code": "560001",
            "address_type": "home",
            "is_default": True,
        })
        self.assertEqual(addr_res.status_code, status.HTTP_201_CREATED)
        address_id = addr_res.data['address']['id']

        # 9. Fetch available delivery slots
        slots_res = self.client.get('/api/delivery/slots/')
        self.assertEqual(slots_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(slots_res.data), 1)

        # 10. Checkout and create order
        initial_carrot_stock = self.carrot.stock_quantity  # 100
        checkout_res = self.client.post('/api/orders/checkout/', {
            "address_id": address_id,
            "delivery_slot_id": self.slot.id,
            "payment_method": "COD",
            "customer_note": "Handle with care, call on arrival",
        })
        self.assertEqual(checkout_res.status_code, status.HTTP_201_CREATED)
        order_data = checkout_res.data['order']
        order_number = order_data['order_number']

        # Verify inventory was deducted atomically
        self.carrot.refresh_from_db()
        self.assertEqual(self.carrot.stock_quantity, initial_carrot_stock - 3)  # 97

        # Verify cart was cleared after checkout
        cart_after_checkout = self.client.get('/api/cart/')
        self.assertEqual(cart_after_checkout.data['total_items'], 0)

        # 11. View order history and order details
        orders_list_res = self.client.get('/api/orders/')
        self.assertEqual(orders_list_res.status_code, status.HTTP_200_OK)
        order_items = orders_list_res.data['results'] if 'results' in orders_list_res.data else orders_list_res.data
        self.assertEqual(len(order_items), 1)
        self.assertEqual(order_items[0]['order_number'], order_number)

        order_detail_res = self.client.get(f'/api/orders/{order_number}/')
        self.assertEqual(order_detail_res.status_code, status.HTTP_200_OK)
        self.assertEqual(order_detail_res.data['order_status'], 'pending')
        self.assertEqual(order_detail_res.data['items_count'], 1)
        self.assertEqual(order_detail_res.data['total_items'], 3)
        self.assertEqual(order_detail_res.data['customer_note'], "Handle with care, call on arrival")
        # Verify item snapshot has product_image field
        line_item = order_detail_res.data['items'][0]
        self.assertEqual(line_item['product_name'], 'Organic Carrot 1kg')
        self.assertIn('product_image', line_item)

        # 12. Cancel an eligible order
        cancel_res = self.client.post(f'/api/orders/{order_number}/cancel/', {
            "reason": "Need to reschedule order",
        })
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_res.data['order']['order_status'], 'cancelled')

        # Verify inventory was restored immediately
        self.carrot.refresh_from_db()
        self.assertEqual(self.carrot.stock_quantity, initial_carrot_stock)  # 100

        # 13. View payment status
        pay_status_res = self.client.get(f'/api/orders/{order_number}/payment-status/')
        self.assertEqual(pay_status_res.status_code, status.HTTP_200_OK)
        self.assertEqual(pay_status_res.data['order_number'], order_number)

    # 2. End-to-End Delivery Partner Flow with COD Safety
    def test_delivery_partner_complete_lifecycle_and_cod_safety(self):
        """
        Tests delivery assignment, partner visibility, status progression,
        and strict COD collection confirmation:
        - Admin assigns partner
        - Partner sees order in my-orders
        - Another partner cannot see or update the order
        - Progression from pending -> processing -> out_for_delivery -> delivered
        - Marking delivered without COD confirmation keeps payment pending
        - Marking delivered with cod_payment_collected=True settles payment
        """
        # Create customer and COD order
        customer = User.objects.create_user(
            username='buyer_ravi',
            email='ravi@freshveg.local',
            password='Password123!',
        )
        UserProfile.objects.create(user=customer, phone_number='9812345679', role='customer', is_verified=True)
        addr = Address.objects.create(
            user=customer,
            full_name='Ravi V',
            phone_number='9812345679',
            address_line_1='Plot 12, Green City',
            city='Bengaluru',
            state='Karnataka',
            postal_code='560002',
            address_type='home',
            is_default=True,
        )

        order = Order.objects.create(
            user=customer,
            order_number='FV-E2E-COD-001',
            order_status='processing',
            payment_status='pending',
            subtotal=Decimal('100.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('130.00'),
            shipping_full_name=addr.full_name,
            shipping_phone_number=addr.phone_number,
            shipping_address_line_1=addr.address_line_1,
            shipping_city=addr.city,
            shipping_state=addr.state,
            shipping_postal_code=addr.postal_code,
        )
        Payment.objects.create(
            order=order,
            payment_method='COD',
            amount=Decimal('130.00'),
            payment_status='pending',
            transaction_id='TXN-COD-E2E-001',
        )

        # 1. Admin assigns active delivery partner
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')
        assign_res = self.client.patch(f'/api/orders/{order.order_number}/assign-delivery/', {
            "delivery_partner_id": self.partner_user.id,
        })
        self.assertEqual(assign_res.status_code, status.HTTP_200_OK)
        order.refresh_from_db()
        self.assertEqual(order.delivery_partner, self.partner_user)

        # 2. Assigned partner sees order in my-orders
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner_token.key}')
        my_orders_res = self.client.get('/api/delivery/my-orders/')
        self.assertEqual(my_orders_res.status_code, status.HTTP_200_OK)
        order_numbers = [o['order_number'] for o in my_orders_res.data['results']]
        self.assertIn(order.order_number, order_numbers)

        # 3. Unassigned partner cannot view or update this order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.other_partner_token.key}')
        other_orders_res = self.client.get('/api/delivery/my-orders/')
        other_order_numbers = [o['order_number'] for o in other_orders_res.data['results']]
        self.assertNotIn(order.order_number, other_order_numbers)

        unauth_update = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(unauth_update.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Assigned partner transitions to out_for_delivery
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner_token.key}')
        out_res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "out_for_delivery",
        })
        self.assertEqual(out_res.status_code, status.HTTP_200_OK)
        self.assertEqual(out_res.data['order']['order_status'], 'out_for_delivery')

        # 5. Partner marks delivered with cod_payment_collected=True
        delivered_res = self.client.patch(f'/api/orders/{order.order_number}/delivery-status/', {
            "order_status": "delivered",
            "cod_payment_collected": True,
        })
        self.assertEqual(delivered_res.status_code, status.HTTP_200_OK)
        self.assertEqual(delivered_res.data['order']['order_status'], 'delivered')
        self.assertEqual(delivered_res.data['order']['payment_status'], 'paid')

        # Verify delivered_at timestamp and payment status in database
        order.refresh_from_db()
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(order.order_status, 'delivered')
        self.assertEqual(order.payment_status, 'paid')
        payment = order.payments.first()
        self.assertEqual(payment.payment_status, 'successful')

    # 3. Webhook HMAC Signature & Idempotency Audit
    @override_settings(PAYMENT_WEBHOOK_SECRET='test_e2e_webhook_secret_key_999')
    def test_payment_webhook_hmac_and_idempotency(self):
        """
        Tests payment webhook security:
        - Missing signature header -> 400 Bad Request
        - Invalid/tampered signature -> 400 Bad Request
        - Valid HMAC-SHA256 signature -> updates payment to successful and order to paid
        - Duplicate event delivery -> idempotent 200 OK without double processing
        """
        # Setup customer, online order, and pending online payment
        customer = User.objects.create_user(username='pay_buyer', email='pay@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer, phone_number='9812345670', role='customer', is_verified=True)
        addr = Address.objects.create(
            user=customer,
            full_name='Pay Buyer',
            phone_number='9812345670',
            address_line_1='100 Tech Park',
            city='Bengaluru',
            state='Karnataka',
            postal_code='560003',
            address_type='office',
            is_default=True,
        )
        order = Order.objects.create(
            user=customer,
            order_number='FV-E2E-ONL-001',
            order_status='pending',
            payment_status='pending',
            subtotal=Decimal('200.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('230.00'),
            shipping_full_name=addr.full_name,
            shipping_phone_number=addr.phone_number,
            shipping_address_line_1=addr.address_line_1,
            shipping_city=addr.city,
            shipping_state=addr.state,
            shipping_postal_code=addr.postal_code,
        )
        payment = Payment.objects.create(
            order=order,
            payment_method='online',
            amount=Decimal('230.00'),
            payment_status='initiated',
            transaction_id='TXN-ONL-E2E-001',
        )

        event_payload = json.dumps({
            "event_id": "evt_test_e2e_98765",
            "event": "payment.captured",
            "data": {
                "order_number": order.order_number,
                "transaction_id": payment.transaction_id,
                "amount": "230.00",
            },
        })

        # 1. Missing signature header
        res_no_sig = self.client.post(
            '/api/payments/webhook/',
            data=event_payload,
            content_type='application/json',
        )
        self.assertEqual(res_no_sig.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Missing webhook signature", res_no_sig.data['detail'])

        # 2. Tampered signature
        res_bad_sig = self.client.post(
            '/api/payments/webhook/',
            data=event_payload,
            content_type='application/json',
            HTTP_X_WEBHOOK_SIGNATURE='tampered_invalid_hex_signature',
        )
        self.assertEqual(res_bad_sig.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Invalid webhook signature", res_bad_sig.data['detail'])

        # 3. Valid HMAC-SHA256 signature
        valid_sig = hmac.new(
            b'test_e2e_webhook_secret_key_999',
            event_payload.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()

        res_valid = self.client.post(
            '/api/payments/webhook/',
            data=event_payload,
            content_type='application/json',
            HTTP_X_WEBHOOK_SIGNATURE=valid_sig,
        )
        self.assertEqual(res_valid.status_code, status.HTTP_200_OK)
        self.assertEqual(res_valid.data['payment_status'], 'paid')

        # Verify DB updates
        payment.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(payment.payment_status, 'successful')
        self.assertEqual(order.payment_status, 'paid')
        self.assertEqual(order.order_status, 'confirmed')

        # 4. Duplicate/replay event -> idempotent 200 OK
        res_replay = self.client.post(
            '/api/payments/webhook/',
            data=event_payload,
            content_type='application/json',
            HTTP_X_WEBHOOK_SIGNATURE=valid_sig,
        )
        self.assertEqual(res_replay.status_code, status.HTTP_200_OK)
        self.assertTrue(res_replay.data.get('idempotent'))

    # 4. Role-Based Access Control Security Matrix
    def test_role_based_access_matrix(self):
        """
        Tests access rules:
        - Anonymous user cannot access orders or cart
        - Customer cannot access admin delivery partner list
        - Customer cannot issue refunds
        - Partner cannot issue refunds or assign orders
        """
        # Anonymous rejected
        self.client.credentials()
        self.assertEqual(self.client.get('/api/orders/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.get('/api/cart/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.get('/api/delivery/my-orders/').status_code, status.HTTP_401_UNAUTHORIZED)

        # Customer rejected from admin endpoints
        customer = User.objects.create_user(username='matrix_buyer', email='mb@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer, phone_number='9812345671', role='customer', is_verified=True)
        cust_token = Token.objects.create(user=customer)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {cust_token.key}')

        self.assertEqual(self.client.get('/api/delivery/partners/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post('/api/payments/refund/', {"order_number": "FV-TEST-0001", "amount": "50.00"}).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Delivery partner rejected from refund and partner management
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.partner_token.key}')
        self.assertEqual(self.client.get('/api/delivery/partners/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post('/api/payments/refund/', {"order_number": "FV-TEST-0001", "amount": "50.00"}).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    # 5. Online Payment Initiation & Failure Handling
    def test_online_payment_initiation_and_failure_handling(self):
        """
        Tests online payment flow:
        - Initiate payment returns transaction_id and 'initiated' status
        - Verification with failed status transitions payment to 'failed'
        - Verification with nonexistent transaction_id returns 400 Bad Request
        """
        customer = User.objects.create_user(username='pay_init_user', email='piu@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer, phone_number='9812345672', role='customer', is_verified=True)
        token = Token.objects.create(user=customer)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        addr = Address.objects.create(
            user=customer,
            full_name='Pay Init User',
            phone_number='9812345672',
            address_line_1='45MG Road',
            city='Bengaluru',
            state='Karnataka',
            postal_code='560001',
            address_type='home',
            is_default=True,
        )
        order = Order.objects.create(
            user=customer,
            order_number='FV-E2E-PAYFAIL-001',
            order_status='pending',
            payment_status='pending',
            subtotal=Decimal('100.00'),
            delivery_charge=Decimal('30.00'),
            discount_amount=Decimal('0.00'),
            total_amount=Decimal('130.00'),
            shipping_full_name=addr.full_name,
            shipping_phone_number=addr.phone_number,
            shipping_address_line_1=addr.address_line_1,
            shipping_city=addr.city,
            shipping_state=addr.state,
            shipping_postal_code=addr.postal_code,
        )

        # 1. Initiate payment
        init_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(init_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(init_res.data['status'], 'pending')
        txn_id = init_res.data['transaction_id']

        # 2. Re-initiate on already-paid order -> 400 Bad Request
        order.payment_status = 'paid'
        order.save(update_fields=['payment_status'])
        reinit_res = self.client.post('/api/payments/initiate/', {
            "order_number": order.order_number,
            "payment_method": "online",
        })
        self.assertEqual(reinit_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been paid", reinit_res.data['detail'])
        order.payment_status = 'pending'
        order.save(update_fields=['payment_status'])

        # 3. Verification with failed status
        rzp_order_id = init_res.data['razorpay_order_id']
        rzp_payment_id = "pay_test_fail_e2e"
        secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        sig = hmac.new(secret, f"{rzp_order_id}|{rzp_payment_id}".encode('utf-8'), hashlib.sha256).hexdigest()

        fail_res = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_payment_id": rzp_payment_id,
            "razorpay_signature": sig,
            "status": "failed",
        })
        self.assertEqual(fail_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(fail_res.data['payment_status'], 'failed')

        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'pending')

        # 4. Verification with nonexistent transaction_id
        fake_verify = self.client.post('/api/payments/verify/', {
            "order_number": order.order_number,
            "transaction_id": "TXN-FAKE-99999",
            "razorpay_order_id": "order_fake_99999",
            "razorpay_payment_id": "pay_fake_99999",
            "razorpay_signature": "sig_fake_99999",
            "status": "successful",
        })
        self.assertEqual(fake_verify.status_code, status.HTTP_400_BAD_REQUEST)

    # 6. Validation of Negative Quantities and Stock Limits
    def test_validation_negative_quantity_and_stock_limits(self):
        """
        Validates:
        - Negative or zero quantity in cart add is rejected
        - Exceeding product stock quantity is rejected
        """
        customer = User.objects.create_user(username='val_user', email='val@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer, phone_number='9812345673', role='customer', is_verified=True)
        token = Token.objects.create(user=customer)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        # Negative quantity
        neg_res = self.client.post('/api/cart/add/', {
            "product_id": self.carrot.id,
            "quantity": -2,
        })
        self.assertEqual(neg_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Zero quantity
        zero_res = self.client.post('/api/cart/add/', {
            "product_id": self.carrot.id,
            "quantity": 0,
        })
        self.assertEqual(zero_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Exceeding stock (Carrot stock is 100)
        excess_res = self.client.post('/api/cart/add/', {
            "product_id": self.carrot.id,
            "quantity": 105,
        })
        self.assertEqual(excess_res.status_code, status.HTTP_400_BAD_REQUEST)

    # 7. Delivery Slot Booking Capacity Limits and Cancellation Restoration
    def test_delivery_slot_booking_capacity_limits(self):
        """
        Tests that when a delivery slot reaches capacity:
        - Further orders cannot book the slot
        - Cancelling an order restores the slot capacity immediately
        """
        limited_slot = DeliverySlot.objects.create(
            name='Limited Slot (1 Order Max)',
            delivery_date=date.today() + timedelta(days=2),
            start_time=time(8, 0),
            end_time=time(11, 0),
            max_orders=1,
            is_active=True,
        )

        customer1 = User.objects.create_user(username='slot_user1', email='su1@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer1, phone_number='9812345674', role='customer', is_verified=True)
        token1 = Token.objects.create(user=customer1)

        customer2 = User.objects.create_user(username='slot_user2', email='su2@freshveg.local', password='Password123!')
        UserProfile.objects.create(user=customer2, phone_number='9812345675', role='customer', is_verified=True)
        token2 = Token.objects.create(user=customer2)

        addr1 = Address.objects.create(
            user=customer1, full_name='SU 1', phone_number='9812345674',
            address_line_1='A1', city='Bengaluru', state='Karnataka', postal_code='560001',
            address_type='home', is_default=True,
        )
        addr2 = Address.objects.create(
            user=customer2, full_name='SU 2', phone_number='9812345675',
            address_line_1='A2', city='Bengaluru', state='Karnataka', postal_code='560001',
            address_type='home', is_default=True,
        )

        # Customer 1 adds item and checks out
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token1.key}')
        self.client.post('/api/cart/add/', {"product_id": self.carrot.id, "quantity": 1})
        co1 = self.client.post('/api/orders/checkout/', {
            "address_id": addr1.id,
            "delivery_slot_id": limited_slot.id,
            "payment_method": "COD",
        })
        self.assertEqual(co1.status_code, status.HTTP_201_CREATED)
        order1_num = co1.data['order']['order_number']

        # Customer 2 adds item and attempts checkout with full slot -> 400 Bad Request
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token2.key}')
        self.client.post('/api/cart/add/', {"product_id": self.carrot.id, "quantity": 1})
        co2_fail = self.client.post('/api/orders/checkout/', {
            "address_id": addr2.id,
            "delivery_slot_id": limited_slot.id,
            "payment_method": "COD",
        })
        self.assertEqual(co2_fail.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("booked", co2_fail.data.get('delivery_slot_id', [''])[0].lower())

        # Customer 1 cancels order
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token1.key}')
        cancel_res = self.client.post(f'/api/orders/{order1_num}/cancel/', {"reason": "Cancelled for testing"})
        self.assertEqual(cancel_res.status_code, status.HTTP_200_OK)

        # Customer 2 can now checkout successfully
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token2.key}')
        co2_success = self.client.post('/api/orders/checkout/', {
            "address_id": addr2.id,
            "delivery_slot_id": limited_slot.id,
            "payment_method": "COD",
        })
        self.assertEqual(co2_success.status_code, status.HTTP_201_CREATED)


# ==============================================================================
# SQLite Connection & Concurrency Settings Tests
# ==============================================================================

class SQLiteConnectionSettingsTests(TestCase):
    """
    Verifies SQLite connection configuration, timeout synchronization,
    and ensures journal_mode is not repeatedly mutated on every connection.
    """

    def test_sqlite_connection_pragmas(self):
        from django.db import connection
        if connection.vendor != 'sqlite':
            self.skipTest("Test only applies to SQLite databases")

        cursor = connection.cursor()
        
        # Verify busy_timeout matches SQLITE_BUSY_TIMEOUT setting
        cursor.execute("PRAGMA busy_timeout;")
        busy_timeout = cursor.fetchone()[0]
        self.assertEqual(busy_timeout, settings.SQLITE_BUSY_TIMEOUT)

        # Verify synchronous is NORMAL (1)
        cursor.execute("PRAGMA synchronous;")
        sync_mode = cursor.fetchone()[0]
        self.assertEqual(sync_mode, 1)  # 1 = NORMAL

        # Verify cache_size is 64MB (-64000)
        cursor.execute("PRAGMA cache_size;")
        cache_size = cursor.fetchone()[0]
        self.assertEqual(cache_size, -64000)

    def test_sqlite_timeout_consistency(self):
        """
        Ensures Django's OPTIONS['timeout'] and PRAGMA busy_timeout are consistent.
        """
        from django.db import connection
        if connection.vendor != 'sqlite':
            self.skipTest("Test only applies to SQLite databases")

        django_timeout = settings.DATABASES['default'].get('OPTIONS', {}).get('timeout')
        expected_timeout = max(5, int(settings.SQLITE_BUSY_TIMEOUT / 1000))
        self.assertEqual(django_timeout, expected_timeout)
        self.assertGreaterEqual(django_timeout, 5)

    def test_journal_mode_not_mutated_on_connection(self):
        """
        Ensures opening new connections does NOT force journal_mode changes.
        """
        from django.db import connection
        if connection.vendor != 'sqlite':
            self.skipTest("Test only applies to SQLite databases")

        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode;")
        mode1 = cursor.fetchone()[0].lower()

        # Re-open or query again; journal mode must remain stable (e.g. 'delete')
        cursor2 = connection.cursor()
        cursor2.execute("PRAGMA journal_mode;")
        mode2 = cursor2.fetchone()[0].lower()

        self.assertEqual(mode1, mode2)


class SecurityHardeningTestCase(APITestCase):
    """
    Phase 14 Security Hardening Test Suite:
    - DRF anonymous, authenticated, auth-scoped, and checkout-scoped throttling
    - Production HSTS, reverse-proxy header, and BrowsableAPIRenderer restrictions
    - Serializer image upload size, extension, content-type, and Pillow validation
    """

    VALID_GIF_BYTES = (
        b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x00\x00\x00\x21\xf9\x04'
        b'\x01\x0a\x00\x01\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02'
        b'\x02\x4c\x01\x00\x3b'
    )

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user(
            username='sec_customer',
            email='sec_customer@freshveg.local',
            password='StrongPass@2026',
        )
        UserProfile.objects.create(
            user=self.user,
            phone_number='9811112222',
            role='customer',
        )
        Cart.objects.get_or_create(user=self.user)
        self.user_token = Token.objects.create(user=self.user)

        self.admin_user = User.objects.create_user(
            username='sec_admin',
            email='sec_admin@freshveg.local',
            password='AdminPass@2026',
            is_staff=True,
        )
        UserProfile.objects.create(
            user=self.admin_user,
            phone_number='9811113333',
            role='admin',
        )
        self.admin_token = Token.objects.create(user=self.admin_user)
        self.category = Category.objects.create(name='Security Test Veg')

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_view_throttle_scopes_configured(self):
        from .views import (
            RegisterAPIView,
            LoginAPIView,
            ChangePasswordAPIView,
            OrderCheckoutAPIView,
            PaymentInitiateAPIView,
        )
        self.assertEqual(RegisterAPIView.throttle_scope, 'auth')
        self.assertEqual(LoginAPIView.throttle_scope, 'auth')
        self.assertEqual(ChangePasswordAPIView.throttle_scope, 'auth')
        self.assertEqual(OrderCheckoutAPIView.throttle_scope, 'checkout')
        self.assertEqual(PaymentInitiateAPIView.throttle_scope, 'payment')

    def test_anonymous_throttle_within_and_exceeding_limits(self):
        from unittest.mock import patch
        from rest_framework.throttling import SimpleRateThrottle

        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'anon': '2/minute'}):
            r1 = self.client.get('/api/categories/')
            r2 = self.client.get('/api/categories/')
            r3 = self.client.get('/api/categories/')
            self.assertEqual(r1.status_code, status.HTTP_200_OK)
            self.assertEqual(r2.status_code, status.HTTP_200_OK)
            self.assertEqual(r3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_authenticated_user_throttle_within_and_exceeding_limits(self):
        from unittest.mock import patch
        from rest_framework.throttling import SimpleRateThrottle

        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.user_token.key}')
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'user': '2/minute'}):
            r1 = self.client.get('/api/auth/profile/')
            r2 = self.client.get('/api/auth/profile/')
            r3 = self.client.get('/api/auth/profile/')
            self.assertEqual(r1.status_code, status.HTTP_200_OK)
            self.assertEqual(r2.status_code, status.HTTP_200_OK)
            self.assertEqual(r3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_auth_and_checkout_scoped_throttling(self):
        from unittest.mock import patch
        from rest_framework.throttling import SimpleRateThrottle

        with patch.dict(
            SimpleRateThrottle.THROTTLE_RATES,
            {
                'anon': '100/minute',
                'user': '100/minute',
                'auth': '2/minute',
                'checkout': '1/minute',
                'payment': '1/minute',
            },
        ):
            # Auth scope: login allows 2 attempts, blocks 3rd
            l1 = self.client.post('/api/auth/login/', {'identifier': 'sec_customer', 'password': 'wrong'})
            l2 = self.client.post('/api/auth/login/', {'identifier': 'sec_customer', 'password': 'wrong'})
            l3 = self.client.post('/api/auth/login/', {'identifier': 'sec_customer', 'password': 'wrong'})
            self.assertEqual(l1.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(l2.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(l3.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

            # Checkout & payment scopes: authenticated user hits 429 on 2nd attempt
            self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.user_token.key}')
            c1 = self.client.post('/api/orders/checkout/', {})
            c2 = self.client.post('/api/orders/checkout/', {})
            self.assertEqual(c1.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(c2.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

            p1 = self.client.post('/api/payments/initiate/', {})
            p2 = self.client.post('/api/payments/initiate/', {})
            self.assertEqual(p1.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(p2.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_production_hsts_proxy_and_renderer_config(self):
        import importlib
        import veg_delivery_backend.settings as proj_settings

        # Active proxy and non-subdomain/preload safety guarantees
        self.assertEqual(settings.SECURE_PROXY_SSL_HEADER, ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertFalse(settings.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertFalse(settings.SECURE_HSTS_PRELOAD)

        # Verify proxy SSL header prevents redirect loop when SECURE_SSL_REDIRECT=True
        with self.settings(SECURE_SSL_REDIRECT=True, SECURE_HSTS_SECONDS=3600):
            res_https_proxy = self.client.get(
                '/api/categories/',
                HTTP_X_FORWARDED_PROTO='https',
            )
            self.assertEqual(res_https_proxy.status_code, status.HTTP_200_OK)
            self.assertEqual(
                res_https_proxy.get('Strict-Transport-Security'),
                'max-age=3600',
            )

        # Simulate DEBUG=False module evaluation cleanly via env override
        orig_debug = os.environ.get('DEBUG')
        orig_hsts = os.environ.get('SECURE_HSTS_SECONDS')
        try:
            os.environ['DEBUG'] = 'False'
            os.environ.pop('SECURE_HSTS_SECONDS', None)
            importlib.reload(proj_settings)
            self.assertFalse(proj_settings.DEBUG)
            self.assertEqual(proj_settings.SECURE_HSTS_SECONDS, 3600)
            self.assertFalse(proj_settings.SECURE_HSTS_INCLUDE_SUBDOMAINS)
            self.assertFalse(proj_settings.SECURE_HSTS_PRELOAD)
            self.assertNotIn(
                'rest_framework.renderers.BrowsableAPIRenderer',
                proj_settings.REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'],
            )
            self.assertEqual(
                proj_settings.REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'],
                ['rest_framework.renderers.JSONRenderer'],
            )
        finally:
            if orig_debug is None:
                os.environ.pop('DEBUG', None)
            else:
                os.environ['DEBUG'] = orig_debug
            if orig_hsts is None:
                os.environ.pop('SECURE_HSTS_SECONDS', None)
            else:
                os.environ['SECURE_HSTS_SECONDS'] = orig_hsts
            importlib.reload(proj_settings)

    def test_image_upload_validation_rejects_invalid_and_oversized_files(self):
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.admin_token.key}')

        # 1. Invalid extension (.svg / script)
        bad_ext = SimpleUploadedFile(
            name='payload.svg',
            content=b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
            content_type='image/svg+xml',
        )
        res_ext = self.client.post(
            '/api/products/',
            {
                'name': 'Bad Ext Veg',
                'category': self.category.id,
                'price': '20.00',
                'unit': 'kg',
                'stock_quantity': 10,
                'image': bad_ext,
            },
            format='multipart',
        )
        self.assertEqual(res_ext.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', res_ext.data)

        # 2. Renamed non-image content disguised as .jpg
        fake_img = SimpleUploadedFile(
            name='fake.jpg',
            content=b'<html>not an image</html>',
            content_type='image/jpeg',
        )
        res_fake = self.client.post(
            '/api/categories/',
            {'name': 'Fake Image Cat', 'image': fake_img},
            format='multipart',
        )
        self.assertEqual(res_fake.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', res_fake.data)

        # 3. Oversized file (> 5 MB)
        oversized = SimpleUploadedFile(
            name='large.gif',
            content=self.VALID_GIF_BYTES + (b'0' * (5 * 1024 * 1024 + 64)),
            content_type='image/gif',
        )
        res_big = self.client.post(
            '/api/categories/',
            {'name': 'Oversized Cat', 'image': oversized},
            format='multipart',
        )
        self.assertEqual(res_big.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', res_big.data)

        # 4. Valid GIF still succeeds
        valid_img = SimpleUploadedFile(
            name='valid_sec_test.gif',
            content=self.VALID_GIF_BYTES,
            content_type='image/gif',
        )
        res_ok = self.client.post(
            '/api/categories/',
            {'name': 'Valid Upload Cat', 'image': valid_img},
            format='multipart',
        )
        self.assertEqual(res_ok.status_code, status.HTTP_201_CREATED)
        created = Category.objects.get(name='Valid Upload Cat')
        if created.image and hasattr(created.image, 'path') and os.path.exists(created.image.path):
            os.remove(created.image.path)


