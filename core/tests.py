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


# ==============================================================================
# Product API Tests (Step 5)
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
# Address API Tests (Step 6)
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
# 7. Cart API Tests (Step 7)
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






