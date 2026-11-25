"""
Unit Tests for FreshVeg Database Models, Constraints, and Authentication APIs.
"""

import os
from decimal import Decimal
from datetime import time, date
from django.test import TestCase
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
# Model Tests (Step 2)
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
# Authentication & User Management API Tests (Step 3)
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
# Category API Tests (Step 4)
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

