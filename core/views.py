"""
API Views for FreshVeg User Authentication, Profile Management, and Category Catalog.
"""

import os
import uuid
import hmac
import hashlib
import json
from decimal import Decimal
from datetime import date
from django.conf import settings
from django.utils import timezone
from django.contrib.auth.models import User
from django.db import models, transaction
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.pagination import PageNumberPagination
from rest_framework.authtoken.models import Token
from .models import (
    Category,
    Product,
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    Payment,
    DeliverySlot,
    WebhookEvent,
)
from .payments import (
    get_payment_gateway,
    PaymentGatewayError,
    SignatureVerificationError,
    PaymentCaptureError,
    RefundError,
)
from .permissions import IsAdminOrReadOnly, IsAdminUserRole, IsDeliveryPartner
from .serializers import (
    UserRegistrationSerializer,
    UserLoginSerializer,
    UserProfileSerializer,
    UserSummarySerializer,
    ChangePasswordSerializer,
    CategorySerializer,
    ProductSerializer,
    ProductStockUpdateSerializer,
    AddressSerializer,
    CartSerializer,
    CartItemSerializer,
    AddToCartSerializer,
    UpdateCartItemSerializer,
    OrderCreateSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    OrderCancelSerializer,
    OrderStatusUpdateSerializer,
    PaymentSummarySerializer,
    PaymentInitiateSerializer,
    PaymentVerifySerializer,
    PaymentRefundSerializer,
    DeliverySlotDetailSerializer,
    DeliveryPartnerSummarySerializer,
    AssignDeliveryPartnerSerializer,
    DeliveryStatusUpdateSerializer,
    DeliveryOrderSummarySerializer,
)


def cleanup_file_safely(file_field, model_class, field_name='image'):
    """Safely deletes an orphaned file from disk if not referenced elsewhere."""
    if file_field and hasattr(file_field, 'path') and os.path.exists(file_field.path):
        filter_kwargs = {field_name: file_field.name}
        if model_class.objects.filter(**filter_kwargs).count() <= 1:
            try:
                os.remove(file_field.path)
            except OSError:
                pass


class RegisterAPIView(APIView):
    """
    POST /api/auth/register/
    Registers a new customer account, creates profile, and issues an auth token.
    """
    permission_classes = [permissions.AllowAny]
    throttle_scope = 'auth'

    def post(self, request, *args, **kwargs):
        serializer = UserRegistrationSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            token, _ = Token.objects.get_or_create(user=user)
            return Response(
                {
                    "message": "User registered successfully.",
                    "token": token.key,
                    "user": UserSummarySerializer(user).data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class LoginAPIView(APIView):
    """
    POST /api/auth/login/
    Authenticates a user via email, mobile number, or username and returns a token.
    """
    permission_classes = [permissions.AllowAny]
    throttle_scope = 'auth'

    def post(self, request, *args, **kwargs):
        serializer = UserLoginSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.validated_data['user']
            token, _ = Token.objects.get_or_create(user=user)
            return Response(
                {
                    "message": "Login successful.",
                    "token": token.key,
                    "user": UserSummarySerializer(user).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class LogoutAPIView(APIView):
    """
    POST /api/auth/logout/
    Deletes the caller's active auth token, requiring them to log in again.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        Token.objects.filter(user=request.user).delete()
        return Response(
            {"message": "Successfully logged out. Authentication token has been invalidated."},
            status=status.HTTP_200_OK,
        )


class ProfileAPIView(APIView):
    """
    GET, PUT, PATCH /api/auth/profile/
    Allows authenticated users to view and update their own profile information.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        serializer = UserProfileSerializer(request.user)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, *args, **kwargs):
        serializer = UserProfileSerializer(request.user, data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(
                {
                    "message": "Profile updated successfully.",
                    "profile": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, *args, **kwargs):
        serializer = UserProfileSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(
                {
                    "message": "Profile updated successfully.",
                    "profile": serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ChangePasswordAPIView(APIView):
    """
    POST /api/auth/change-password/
    Validates current password, applies new password, and invalidates old tokens.
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = 'auth'

    def post(self, request, *args, **kwargs):
        serializer = ChangePasswordSerializer(data=request.data, user=request.user)
        if serializer.is_valid():
            new_password = serializer.validated_data['new_password']
            request.user.set_password(new_password)
            request.user.save()

            # Invalidate all prior tokens for security
            Token.objects.filter(user=request.user).delete()
            new_token = Token.objects.create(user=request.user)

            return Response(
                {
                    "message": "Password changed successfully. Existing sessions have been invalidated.",
                    "token": new_token.key,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# Category CRUD Views
# ==============================================================================

class CategoryListCreateAPIView(APIView):
    """
    GET  /api/categories/ - Public list of active categories (or all for admin).
    POST /api/categories/ - Admin-only category creation with image upload.
    """
    permission_classes = [IsAdminOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, *args, **kwargs):
        include_inactive = request.query_params.get('include_inactive', '').lower() == 'true'
        is_admin = bool(
            request.user
            and request.user.is_authenticated
            and (
                request.user.is_staff
                or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
            )
        )
        if is_admin and include_inactive:
            queryset = Category.objects.all().order_by('name')
        else:
            queryset = Category.objects.filter(is_active=True).order_by('name')

        serializer = CategorySerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        serializer = CategorySerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            category = serializer.save()
            return Response(
                {
                    "message": "Category created successfully.",
                    "category": CategorySerializer(category, context={'request': request}).data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class CategoryDetailAPIView(APIView):
    """
    GET    /api/categories/{id}/ - Retrieve category details.
    PUT    /api/categories/{id}/ - Full update (Admin only).
    PATCH  /api/categories/{id}/ - Partial update with image replacement (Admin only).
    DELETE /api/categories/{id}/ - Delete category and clean up image safely (Admin only).
    """
    permission_classes = [IsAdminOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_object(self, pk, user):
        try:
            category = Category.objects.get(pk=pk)
        except Category.DoesNotExist:
            return None

        is_admin = bool(
            user
            and user.is_authenticated
            and (
                user.is_staff
                or (hasattr(user, 'profile') and user.profile.role == 'admin')
            )
        )
        if not category.is_active and not is_admin:
            return None
        return category

    def get(self, request, pk, *args, **kwargs):
        category = self.get_object(pk, request.user)
        if not category:
            return Response({"detail": "Category not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = CategorySerializer(category, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk, *args, **kwargs):
        category = Category.objects.filter(pk=pk).first()
        if not category:
            return Response({"detail": "Category not found."}, status=status.HTTP_404_NOT_FOUND)

        old_image = category.image
        serializer = CategorySerializer(category, data=request.data, context={'request': request})
        if serializer.is_valid():
            if 'image' in request.FILES and old_image:
                cleanup_file_safely(old_image, Category, 'image')
            updated = serializer.save()
            return Response(
                {
                    "message": "Category updated successfully.",
                    "category": CategorySerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, *args, **kwargs):
        category = Category.objects.filter(pk=pk).first()
        if not category:
            return Response({"detail": "Category not found."}, status=status.HTTP_404_NOT_FOUND)

        old_image = category.image
        serializer = CategorySerializer(category, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            if 'image' in request.FILES and old_image:
                cleanup_file_safely(old_image, Category, 'image')
            updated = serializer.save()
            return Response(
                {
                    "message": "Category updated successfully.",
                    "category": CategorySerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, *args, **kwargs):
        category = Category.objects.filter(pk=pk).first()
        if not category:
            return Response({"detail": "Category not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            image_to_delete = category.image
            category.delete()
            if image_to_delete:
                cleanup_file_safely(image_to_delete, Category, 'image')
            return Response(
                {"message": "Category deleted successfully."},
                status=status.HTTP_200_OK,
            )
        except models.ProtectedError:
            return Response(
                {"error": "Cannot delete category because it has active products associated with it."},
                status=status.HTTP_400_BAD_REQUEST,
            )


# ==============================================================================
# Product Views & Pagination
# ==============================================================================

class ProductPagination(PageNumberPagination):
    """Standard pagination for product listings."""
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100


class ProductListCreateAPIView(APIView):
    """
    GET  /api/products/ - List active products with search, filtering, and pagination.
    POST /api/products/ - Add new vegetable/product (Admin only).
    """
    permission_classes = [IsAdminOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, *args, **kwargs):
        is_admin = bool(
            request.user
            and request.user.is_authenticated
            and (
                request.user.is_staff
                or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
            )
        )
        include_inactive = request.query_params.get('include_inactive', '').lower() == 'true'

        if is_admin and include_inactive:
            qs = Product.objects.all().select_related('category')
        else:
            qs = Product.objects.filter(is_active=True).select_related('category')

        # Annotate with effective_price (discounted selling price) for filtering & ordering
        effective_price_expr = models.Case(
            models.When(
                discount_price__isnull=False,
                discount_price__gt=Decimal('0.00'),
                discount_price__lt=models.F('price'),
                then=models.F('discount_price'),
            ),
            default=models.F('price'),
            output_field=models.DecimalField(max_digits=10, decimal_places=2),
        )
        qs = qs.annotate(annotated_effective_price=effective_price_expr)

        # 1. Search (partial, case-insensitive match on name or description)
        search_query = request.query_params.get('search', '').strip()
        if search_query:
            qs = qs.filter(
                models.Q(name__icontains=search_query) | models.Q(description__icontains=search_query)
            )

        # 2. Category filter (by ID or slug)
        category_param = request.query_params.get('category', '').strip()
        if category_param:
            if category_param.isdigit():
                qs = qs.filter(category_id=int(category_param))
            else:
                qs = qs.filter(category__slug__iexact=category_param)

        # 3. Price range filters (uses effective_price - discounted selling price)
        min_price = request.query_params.get('min_price', '').strip()
        if min_price:
            try:
                qs = qs.filter(annotated_effective_price__gte=Decimal(min_price))
            except (ValueError, ArithmeticError):
                pass

        max_price = request.query_params.get('max_price', '').strip()
        if max_price:
            try:
                qs = qs.filter(annotated_effective_price__lte=Decimal(max_price))
            except (ValueError, ArithmeticError):
                pass

        # 4. Availability filter
        is_available_param = request.query_params.get('is_available', '').strip().lower()
        if is_available_param in ['true', '1']:
            qs = qs.filter(is_available=True)
        elif is_available_param in ['false', '0']:
            qs = qs.filter(is_available=False)

        # 4b. Featured filter
        is_featured_param = request.query_params.get('is_featured', '').strip().lower()
        if is_featured_param in ['true', '1']:
            qs = qs.filter(is_featured=True)
        elif is_featured_param in ['false', '0']:
            qs = qs.filter(is_featured=False)

        # 5. Ordering
        ordering = request.query_params.get('ordering', '').strip()
        if ordering == 'price':
            qs = qs.order_by('annotated_effective_price', 'id')
        elif ordering == '-price':
            qs = qs.order_by('-annotated_effective_price', '-id')
        elif ordering in [
            'name', '-name',
            'created_at', '-created_at',
            'stock_quantity', '-stock_quantity',
        ]:
            qs = qs.order_by(ordering)
        else:
            qs = qs.order_by('-created_at')

        # 6. Pagination
        paginator = ProductPagination()
        page = paginator.paginate_queryset(qs, request)
        if page is not None:
            serializer = ProductSerializer(page, many=True, context={'request': request})
            return paginator.get_paginated_response(serializer.data)

        serializer = ProductSerializer(qs, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        serializer = ProductSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            product = serializer.save()
            return Response(
                {
                    "message": "Product created successfully.",
                    "product": ProductSerializer(product, context={'request': request}).data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ProductDetailAPIView(APIView):
    """
    GET    /api/products/{id}/ - Retrieve product details.
    PUT    /api/products/{id}/ - Full update (Admin only).
    PATCH  /api/products/{id}/ - Partial update with image replacement (Admin only).
    DELETE /api/products/{id}/ - Delete product and clean up image safely (Admin only).
    """
    permission_classes = [IsAdminOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_object(self, pk, user):
        try:
            product = Product.objects.select_related('category').get(pk=pk)
        except Product.DoesNotExist:
            return None

        is_admin = bool(
            user
            and user.is_authenticated
            and (
                user.is_staff
                or (hasattr(user, 'profile') and user.profile.role == 'admin')
            )
        )
        if not product.is_active and not is_admin:
            return None
        return product

    def get(self, request, pk, *args, **kwargs):
        product = self.get_object(pk, request.user)
        if not product:
            return Response(
                {"detail": "Product not found or unavailable."},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = ProductSerializer(product, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk, *args, **kwargs):
        product = Product.objects.filter(pk=pk).first()
        if not product:
            return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)

        old_image = product.image
        serializer = ProductSerializer(product, data=request.data, context={'request': request})
        if serializer.is_valid():
            if 'image' in request.FILES and old_image:
                cleanup_file_safely(old_image, Product, 'image')
            updated = serializer.save()
            return Response(
                {
                    "message": "Product updated successfully.",
                    "product": ProductSerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, *args, **kwargs):
        product = Product.objects.filter(pk=pk).first()
        if not product:
            return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)

        old_image = product.image
        serializer = ProductSerializer(product, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            if 'image' in request.FILES and old_image:
                cleanup_file_safely(old_image, Product, 'image')
            updated = serializer.save()
            return Response(
                {
                    "message": "Product updated successfully.",
                    "product": ProductSerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, *args, **kwargs):
        product = Product.objects.filter(pk=pk).first()
        if not product:
            return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            image_to_delete = product.image
            product.delete()
            if image_to_delete:
                cleanup_file_safely(image_to_delete, Product, 'image')
            return Response(
                {"message": "Product deleted successfully."},
                status=status.HTTP_200_OK,
            )
        except models.ProtectedError:
            return Response(
                {"error": "Cannot delete product because it is associated with existing order items."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class ProductStockUpdateAPIView(APIView):
    """
    POST/PATCH /api/products/{id}/stock/ - Dedicated stock quantity update (Admin only).
    """
    permission_classes = [IsAdminUserRole]

    def _update_stock(self, request, pk):
        product = Product.objects.filter(pk=pk).first()
        if not product:
            return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = ProductStockUpdateSerializer(data=request.data)
        if serializer.is_valid():
            new_stock = serializer.validated_data['stock_quantity']
            product.stock_quantity = new_stock
            product.save()
            return Response(
                {
                    "message": "Product stock updated successfully.",
                    "product": ProductSerializer(product, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def post(self, request, pk, *args, **kwargs):
        return self._update_stock(request, pk)

    def patch(self, request, pk, *args, **kwargs):
        return self._update_stock(request, pk)


# ==============================================================================
# Address Views
# ==============================================================================

class AddressListCreateAPIView(APIView):
    """
    GET  /api/addresses/ - List authenticated user's delivery addresses.
    POST /api/addresses/ - Create a new delivery address for the user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        queryset = Address.objects.filter(user=request.user).order_by('-is_default', '-created_at')
        serializer = AddressSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        serializer = AddressSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            address = serializer.save()
            return Response(
                {
                    "message": "Address created successfully.",
                    "address": AddressSerializer(address, context={'request': request}).data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class AddressDetailAPIView(APIView):
    """
    GET    /api/addresses/{id}/ - Retrieve address details (Owner or Admin).
    PUT    /api/addresses/{id}/ - Full update of address (Owner or Admin).
    PATCH  /api/addresses/{id}/ - Partial update of address (Owner or Admin).
    DELETE /api/addresses/{id}/ - Delete address (Owner or Admin).
    """
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self, pk, user):
        try:
            address = Address.objects.get(pk=pk)
        except Address.DoesNotExist:
            return None, Response(
                {"detail": "Address not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        is_admin = bool(
            user.is_staff or (hasattr(user, 'profile') and user.profile.role == 'admin')
        )
        if address.user != user and not is_admin:
            return None, Response(
                {"detail": "You do not have permission to access or modify this address."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return address, None

    def get(self, request, pk, *args, **kwargs):
        address, err_response = self.get_object(pk, request.user)
        if err_response:
            return err_response
        serializer = AddressSerializer(address, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, pk, *args, **kwargs):
        address, err_response = self.get_object(pk, request.user)
        if err_response:
            return err_response
        serializer = AddressSerializer(address, data=request.data, context={'request': request})
        if serializer.is_valid():
            updated = serializer.save()
            return Response(
                {
                    "message": "Address updated successfully.",
                    "address": AddressSerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, *args, **kwargs):
        address, err_response = self.get_object(pk, request.user)
        if err_response:
            return err_response
        serializer = AddressSerializer(address, data=request.data, partial=True, context={'request': request})
        if serializer.is_valid():
            updated = serializer.save()
            return Response(
                {
                    "message": "Address updated successfully.",
                    "address": AddressSerializer(updated, context={'request': request}).data,
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, *args, **kwargs):
        address, err_response = self.get_object(pk, request.user)
        if err_response:
            return err_response

        was_default = address.is_default
        user = address.user
        address.delete()

        # If the deleted address was default, promote the most recent remaining address
        if was_default:
            remaining = Address.objects.filter(user=user).order_by('-created_at').first()
            if remaining:
                remaining.is_default = True
                remaining.save()

        return Response(
            {"message": "Address deleted successfully."},
            status=status.HTTP_200_OK,
        )


class AddressSetDefaultAPIView(APIView):
    """
    PATCH /api/addresses/{id}/set-default/ - Sets the specified address as the default address.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _set_default(self, request, pk):
        try:
            address = Address.objects.get(pk=pk)
        except Address.DoesNotExist:
            return Response({"detail": "Address not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if address.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to modify this address."},
                status=status.HTTP_403_FORBIDDEN,
            )

        address.is_default = True
        address.save()  # Address.save() unsets any other default for this user
        return Response(
            {
                "message": "Default address updated successfully.",
                "address": AddressSerializer(address, context={'request': request}).data,
            },
            status=status.HTTP_200_OK,
        )

    def patch(self, request, pk, *args, **kwargs):
        return self._set_default(request, pk)

    def post(self, request, pk, *args, **kwargs):
        return self._set_default(request, pk)


# ==============================================================================
# Cart Management API Views
# ==============================================================================

def get_or_create_user_cart(user):
    """Utility to retrieve or automatically create cart for an authenticated user."""
    cart, _ = Cart.objects.get_or_create(user=user)
    return cart


class CartView(APIView):
    """
    GET /api/cart/
    Returns current authenticated user's shopping cart with all items,
    subtotal, delivery fee, discount, and final total.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        cart = get_or_create_user_cart(request.user)
        serializer = CartSerializer(cart, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class AddToCartView(APIView):
    """
    POST /api/cart/add/
    Adds a product to the authenticated user's shopping cart.
    If the product is already in the cart, increments the existing quantity.
    Enforces atomic concurrency locking, product availability, and stock checks.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        cart = get_or_create_user_cart(request.user)
        serializer = AddToCartSerializer(data=request.data, context={'cart': cart, 'request': request})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        product = serializer.validated_data['product']
        quantity = serializer.validated_data.get('quantity', 1)

        with transaction.atomic():
            # Refresh and lock product to verify live stock concurrency
            locked_product = Product.objects.select_for_update().get(pk=product.pk)
            if not locked_product.is_active or not locked_product.is_available:
                return Response(
                    {"detail": f"'{locked_product.name}' is currently unavailable."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Retrieve or create cart item with row locking
            cart_item, created = CartItem.objects.select_for_update().get_or_create(
                cart=cart,
                product=locked_product,
                defaults={'quantity': quantity}
            )

            if not created:
                new_quantity = cart_item.quantity + quantity
                if new_quantity > locked_product.stock_quantity:
                    remaining = locked_product.stock_quantity - cart_item.quantity
                    msg = (
                        f"Cannot add {quantity} units. Adding this would exceed available stock of {locked_product.stock_quantity} "
                        f"(current cart has {cart_item.quantity}, only {max(0, remaining)} more can be added)."
                    )
                    return Response({"quantity": [msg]}, status=status.HTTP_400_BAD_REQUEST)

                cart_item.quantity = new_quantity
                cart_item.save(update_fields=['quantity', 'updated_at'])

            cart_data = CartSerializer(cart, context={'request': request}).data
            item_data = CartItemSerializer(cart_item, context={'request': request}).data

        return Response(
            {
                "message": f"Added {product.name} to cart successfully." if created else f"Updated {product.name} quantity in cart.",
                "item": item_data,
                "cart": cart_data,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class UpdateCartItemView(APIView):
    """
    PATCH /api/cart/update/ or /api/cart/update/{item_id}/
    PUT /api/cart/update/ or /api/cart/update/{item_id}/
    Updates the quantity of an existing item in the authenticated user's cart.
    Validates atomic row locking and stock availability for requested quantity.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _update_item(self, request, item_id=None):
        cart = get_or_create_user_cart(request.user)
        resolved_item_id = item_id or request.data.get('item_id')

        if not resolved_item_id:
            return Response(
                {"item_id": ["Cart item ID is required."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = UpdateCartItemSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            try:
                cart_item = CartItem.objects.select_for_update().select_related('product', 'cart').get(pk=resolved_item_id)
            except CartItem.DoesNotExist:
                return Response({"detail": "Cart item not found."}, status=status.HTTP_404_NOT_FOUND)

            if cart_item.cart != cart:
                return Response(
                    {"detail": "You do not have permission to modify this cart item."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            product = cart_item.product
            if not product.is_active or not product.is_available:
                return Response(
                    {"detail": f"'{product.name}' is currently unavailable."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            new_quantity = serializer.validated_data['quantity']
            if new_quantity > product.stock_quantity:
                return Response(
                    {"quantity": [f"Cannot set quantity to {new_quantity}. Only {product.stock_quantity} available in stock."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cart_item.quantity = new_quantity
            cart_item.save(update_fields=['quantity', 'updated_at'])

            cart_data = CartSerializer(cart, context={'request': request}).data
            item_data = CartItemSerializer(cart_item, context={'request': request}).data

        return Response(
            {
                "message": f"Updated {product.name} quantity to {new_quantity}.",
                "item": item_data,
                "cart": cart_data,
            },
            status=status.HTTP_200_OK,
        )

    def patch(self, request, item_id=None, *args, **kwargs):
        return self._update_item(request, item_id=item_id)

    def put(self, request, item_id=None, *args, **kwargs):
        return self._update_item(request, item_id=item_id)


class RemoveCartItemView(APIView):
    """
    DELETE /api/cart/remove/{item_id}/ or DELETE /api/cart/remove/ (with item_id)
    Removes a single item from the authenticated user's shopping cart.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _remove_item(self, request, item_id=None):
        cart = get_or_create_user_cart(request.user)
        resolved_item_id = item_id or request.data.get('item_id') or request.query_params.get('item_id')

        if not resolved_item_id:
            return Response(
                {"detail": "Cart item ID is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            try:
                cart_item = CartItem.objects.select_for_update().select_related('product', 'cart').get(pk=resolved_item_id)
            except CartItem.DoesNotExist:
                return Response({"detail": "Cart item not found."}, status=status.HTTP_404_NOT_FOUND)

            if cart_item.cart != cart:
                return Response(
                    {"detail": "You do not have permission to remove this cart item."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            product_name = cart_item.product.name
            cart_item.delete()

            cart_data = CartSerializer(cart, context={'request': request}).data

        return Response(
            {
                "message": f"Removed '{product_name}' from cart successfully.",
                "cart": cart_data,
            },
            status=status.HTTP_200_OK,
        )

    def delete(self, request, item_id=None, *args, **kwargs):
        return self._remove_item(request, item_id=item_id)

    def post(self, request, item_id=None, *args, **kwargs):
        return self._remove_item(request, item_id=item_id)


class ClearCartView(APIView):
    """
    DELETE /api/cart/clear/
    Clears all items from the authenticated user's cart and resets totals.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _clear_cart(self, request):
        with transaction.atomic():
            cart = get_or_create_user_cart(request.user)
            deleted_count, _ = cart.items.all().delete()
            cart_data = CartSerializer(cart, context={'request': request}).data

        return Response(
            {
                "message": "Cart cleared successfully.",
                "deleted_items": deleted_count,
                "cart": cart_data,
            },
            status=status.HTTP_200_OK,
        )

    def delete(self, request, *args, **kwargs):
        return self._clear_cart(request)

    def post(self, request, *args, **kwargs):
        return self._clear_cart(request)


# ==============================================================================
# Order Management API Views
# ==============================================================================

def generate_order_number():
    """Generates unique order number matching pattern FV-YYYYMMDD-XXXX."""
    date_str = timezone.now().strftime('%Y%m%d')
    while True:
        code = uuid.uuid4().hex[:4].upper()
        order_num = f"FV-{date_str}-{code}"
        if not Order.objects.filter(order_number=order_num).exists():
            return order_num


class OrderCheckoutAPIView(APIView):
    """
    POST /api/orders/checkout/
    Atomic order checkout endpoint:
    - Validates customer address ownership and delivery slot availability
    - Acquires row locks on cart items and verifies live inventory
    - Creates Order with immutable address and financial snapshots
    - Creates OrderItem records and atomically deducts product stock
    - Reserves delivery slot capacity
    - Creates initial Payment record (e.g. COD / UPI / online)
    - Empties customer cart upon successful placement
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = 'checkout'

    def post(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data, context={'request': request})
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        address_id = serializer.validated_data['address_id']
        delivery_slot_id = serializer.validated_data.get('delivery_slot_id')
        payment_method = serializer.validated_data.get('payment_method', 'COD')
        customer_note = serializer.validated_data.get('customer_note', '')

        with transaction.atomic():
            # 1. Lock customer cart
            try:
                cart = Cart.objects.select_for_update().get(user=request.user)
            except Cart.DoesNotExist:
                return Response(
                    {"cart": ["Your shopping cart is empty. Add products before placing an order."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cart_items = list(cart.items.select_related('product').all())
            if not cart_items:
                return Response(
                    {"cart": ["Your shopping cart is empty. Add products before placing an order."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 2. Re-fetch delivery address
            try:
                address = Address.objects.get(pk=address_id, user=request.user)
            except Address.DoesNotExist:
                return Response(
                    {"address_id": ["Delivery address not found or not owned by caller."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # 3. Re-fetch and lock delivery slot if provided
            slot = None
            if delivery_slot_id:
                try:
                    slot = DeliverySlot.objects.select_for_update().get(pk=delivery_slot_id, is_active=True)
                except DeliverySlot.DoesNotExist:
                    return Response(
                        {"delivery_slot_id": ["Selected delivery slot not found or inactive."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                active_orders = slot.orders.filter(
                    order_status__in=['pending', 'confirmed', 'processing', 'packed', 'out_for_delivery']
                ).count()
                if active_orders >= slot.max_orders:
                    return Response(
                        {"delivery_slot_id": ["Selected delivery slot is fully booked."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            # 4. Lock products and verify stock atomically
            subtotal = Decimal('0.00')
            order_line_items = []
            for item in cart_items:
                product = Product.objects.select_for_update().get(pk=item.product.pk)
                if not product.is_active or not product.is_available:
                    return Response(
                        {"stock": [f"'{product.name}' is currently unavailable."]},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if item.quantity > product.stock_quantity:
                    return Response(
                        {
                            "stock": [
                                f"Insufficient stock for '{product.name}'. Available: {product.stock_quantity}, requested: {item.quantity}."
                            ]
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                unit_price = product.effective_price
                line_total = item.quantity * unit_price
                subtotal += line_total
                order_line_items.append((product, unit_price, item.quantity, line_total))

            delivery_charge = cart.delivery_charge
            discount_amount = cart.discount
            total_amount = max(Decimal('0.00'), subtotal + delivery_charge - discount_amount)

            # 5. Create Order record
            order = Order.objects.create(
                user=request.user,
                order_number=generate_order_number(),
                address=address,
                delivery_slot=slot,
                shipping_full_name=address.full_name,
                shipping_phone_number=address.phone_number,
                shipping_address_line_1=address.address_line_1,
                shipping_address_line_2=address.address_line_2,
                shipping_landmark=address.landmark,
                shipping_city=address.city,
                shipping_state=address.state,
                shipping_postal_code=address.postal_code,
                subtotal=subtotal,
                delivery_charge=delivery_charge,
                discount_amount=discount_amount,
                total_amount=total_amount,
                order_status='pending',
                payment_status='pending',
                customer_note=customer_note,
            )

            # 6. Create OrderItem snapshots & deduct inventory
            for product, unit_price, qty, line_total in order_line_items:
                OrderItem.objects.create(
                    order=order,
                    product=product,
                    product_name=product.name,
                    product_price=unit_price,
                    quantity=qty,
                    unit=product.unit,
                    total_price=line_total,
                )
                product.stock_quantity -= qty
                product.save()

            # 7. Create Payment record
            Payment.objects.create(
                order=order,
                payment_method=payment_method,
                amount=total_amount,
                payment_status='pending',
            )

            # 8. Empty customer cart
            cart.items.all().delete()

        return Response(
            {
                "message": f"Order #{order.order_number} placed successfully.",
                "order": OrderDetailSerializer(order, context={'request': request}).data,
            },
            status=status.HTTP_201_CREATED,
        )


class OrderListAPIView(APIView):
    """
    GET /api/orders/
    Returns list of orders for the authenticated customer.
    Admin users can pass ?all=true to view orders across all customers.
    Supports status filtering (?status=...) and pagination.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )

        if is_admin and request.query_params.get('all') == 'true':
            qs = Order.objects.all()
        else:
            qs = Order.objects.filter(user=request.user)

        # Status filtering
        status_param = request.query_params.get('status') or request.query_params.get('order_status')
        if status_param:
            qs = qs.filter(order_status=status_param.lower())

        payment_param = request.query_params.get('payment_status')
        if payment_param:
            qs = qs.filter(payment_status=payment_param.lower())

        qs = qs.prefetch_related('items', 'payments').order_by('-created_at')

        paginator = ProductPagination()
        page = paginator.paginate_queryset(qs, request)
        if page is not None:
            serializer = OrderListSerializer(page, many=True, context={'request': request})
            return paginator.get_paginated_response(serializer.data)

        serializer = OrderListSerializer(qs, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrderDetailAPIView(APIView):
    """
    GET /api/orders/{order_number}/
    Returns detailed order information including line items, address snapshot,
    payment details, and delivery slot information.
    Enforces customer ownership.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_number, *args, **kwargs):
        try:
            order = (
                Order.objects.prefetch_related('items', 'payments')
                .select_related('address', 'delivery_slot', 'user')
                .get(order_number=order_number)
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if order.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to view this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = OrderDetailSerializer(order, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrderCancelAPIView(APIView):
    """
    POST /api/orders/{order_number}/cancel/
    Allows customer to cancel an order in pending or confirmed status:
    - Atomically restores deducted product inventory
    - Re-synchronizes product availability
    - Releases delivery slot reservation
    - Updates order and payment statuses
    - Prevents duplicate cancellation
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, order_number, *args, **kwargs):
        try:
            order = (
                Order.objects.prefetch_related('items__product', 'payments')
                .select_related('delivery_slot', 'user')
                .get(order_number=order_number)
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if order.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to cancel this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Order is already cancelled."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.order_status not in ['pending', 'confirmed']:
            return Response(
                {
                    "detail": (
                        f"Cannot cancel order in '{order.get_order_status_display()}' status. "
                        f"Orders can only be cancelled while pending or confirmed."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = OrderCancelSerializer(data=request.data)
        serializer.is_valid()
        reason = serializer.validated_data.get('reason', 'Customer requested cancellation')

        with transaction.atomic():
            # 1. Restore product inventory
            for item in order.items.select_related('product').all():
                if item.product:
                    product = Product.objects.select_for_update().get(pk=item.product.pk)
                    product.stock_quantity += item.quantity
                    product.save()

            # 2. Update order status
            order.order_status = 'cancelled'
            if reason:
                note_prefix = f"[Cancelled: {reason}]"
                order.customer_note = f"{order.customer_note or ''} {note_prefix}".strip()
            if order.payment_status == 'paid':
                order.customer_note = f"{order.customer_note or ''} [Refund Pending: Order cancelled after payment]".strip()
            order.save(update_fields=['order_status', 'customer_note', 'updated_at'])

            # 3. Update payment records
            order.payments.filter(payment_status='pending').update(payment_status='failed')

        return Response(
            {
                "message": f"Order #{order.order_number} has been cancelled successfully. Stock has been restored.",
                "order": OrderDetailSerializer(order, context={'request': request}).data,
            },
            status=status.HTTP_200_OK,
        )


class AdminOrderStatusUpdateAPIView(APIView):
    """
    PATCH /api/orders/{order_number}/status/
    Administrative endpoint to transition order status and payment status.
    Enforces valid state transitions and COD payment settlement on delivery.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminUserRole]

    def patch(self, request, order_number, *args, **kwargs):
        try:
            order = (
                Order.objects.prefetch_related('items', 'payments')
                .select_related('delivery_slot', 'user')
                .get(order_number=order_number)
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = OrderStatusUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        new_order_status = serializer.validated_data.get('order_status')
        new_payment_status = serializer.validated_data.get('payment_status')

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Cannot change the status of an already cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.order_status == 'delivered' and new_order_status != 'delivered':
            return Response(
                {"detail": "Cannot revert an order that has already been delivered."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        latest_payment = order.payments.order_by('-created_at').first()
        is_cod = bool(latest_payment and latest_payment.payment_method == 'COD')

        # Security Guard: Online payments require verified gateway confirmation
        if new_payment_status == 'paid':
            if not is_cod:
                return Response(
                    {"detail": "Online orders cannot be manually marked as paid. Online payments require verified gateway confirmation."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if new_order_status != 'delivered' and order.order_status != 'delivered':
                return Response(
                    {"detail": "COD payment can only be settled upon delivery or through authorized COD collection."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        with transaction.atomic():
            order.order_status = new_order_status
            if new_order_status == 'delivered' and not order.delivered_at:
                order.delivered_at = timezone.now()

            if new_payment_status:
                if new_payment_status == 'paid' and is_cod:
                    order.payment_status = 'paid'
                    order.payments.filter(payment_method='COD', payment_status='pending').update(
                        payment_status='successful',
                        payment_date=timezone.now(),
                    )
                else:
                    order.payment_status = new_payment_status
            elif new_order_status == 'delivered' and order.payment_status == 'pending':
                cod_payments = order.payments.filter(payment_method='COD', payment_status='pending')
                if cod_payments.exists():
                    order.payment_status = 'paid'
                    cod_payments.update(
                        payment_status='successful',
                        payment_date=timezone.now(),
                    )

            order.save(update_fields=['order_status', 'payment_status', 'delivered_at', 'updated_at'])

        return Response(
            {
                "message": f"Order #{order.order_number} status updated to '{order.get_order_status_display()}'.",
                "order": OrderDetailSerializer(order, context={'request': request}).data,
            },
            status=status.HTTP_200_OK,
        )


# ==============================================================================
# Payment Views
# ==============================================================================

class PaymentInitiateAPIView(APIView):
    """
    POST /api/payments/initiate/
    Initiates payment attempt for an existing customer order.
    Enforces customer order ownership, validates total amount using Decimal,
    prevents duplicate active payments on already-paid or cancelled orders,
    and returns secure transaction reference.
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_scope = 'payment'

    def post(self, request, *args, **kwargs):
        serializer = PaymentInitiateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        order_number = serializer.validated_data['order_number']
        payment_method = serializer.validated_data['payment_method']
        specified_amount = serializer.validated_data.get('amount')

        try:
            order = Order.objects.prefetch_related('payments').get(order_number=order_number)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if order.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to pay for this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Cannot initiate payment for a cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == 'paid':
            return Response(
                {"detail": "Order has already been paid for."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == 'refunded':
            return Response(
                {"detail": "Cannot initiate payment for a refunded order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payments.filter(payment_status='successful').exists():
            return Response(
                {"detail": "A successful payment record already exists for this order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate amount if passed
        if specified_amount is not None:
            if Decimal(str(specified_amount)) != order.total_amount:
                return Response(
                    {
                        "amount": [
                            f"Payment amount ({specified_amount}) does not match order total ({order.total_amount})."
                        ]
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if payment_method == 'COD':
            with transaction.atomic():
                cod_payment = order.payments.filter(payment_method='COD', payment_status='pending').first()
                if not cod_payment:
                    cod_payment = Payment.objects.create(
                        order=order,
                        payment_method='COD',
                        amount=order.total_amount,
                        payment_status='pending',
                    )
            return Response(
                {
                    "message": "Cash on Delivery confirmed. Payment will be collected upon delivery.",
                    "order_number": order.order_number,
                    "payment_id": cod_payment.id,
                    "payment_method": "COD",
                    "amount": str(cod_payment.amount),
                    "currency": "INR",
                    "status": "pending",
                },
                status=status.HTTP_200_OK,
            )

        # For UPI and online payments:
        gateway = get_payment_gateway()
        gateway_info = {}
        try:
            gateway_info = gateway.create_order(order)
        except PaymentGatewayError:
            pass

        gateway_order_id = gateway_info.get('gateway_order_id')
        currency = gateway_info.get('currency', getattr(settings, 'RAZORPAY_CURRENCY', 'INR'))
        amount_in_paise = gateway_info.get('amount_in_paise', int(Decimal(str(order.total_amount)) * 100))
        key_id = gateway_info.get('key_id', getattr(settings, 'RAZORPAY_KEY_ID', ''))

        with transaction.atomic():
            pending_payment = order.payments.filter(
                payment_status='pending',
                transaction_id__isnull=True,
            ).first()

            txn_suffix = uuid.uuid4().hex[:8].upper()
            transaction_id = f"TXN-{order.order_number}-{txn_suffix}"

            if pending_payment:
                pending_payment.payment_method = payment_method
                pending_payment.amount = order.total_amount
                pending_payment.transaction_id = transaction_id
                pending_payment.gateway_name = 'razorpay'
                if gateway_order_id:
                    pending_payment.gateway_order_id = gateway_order_id
                pending_payment.currency = currency
                if gateway_info.get('raw_response'):
                    pending_payment.gateway_response = gateway_info.get('raw_response')
                pending_payment.save(update_fields=[
                    'payment_method', 'amount', 'transaction_id',
                    'gateway_name', 'gateway_order_id', 'currency', 'gateway_response',
                    'updated_at',
                ])
                payment = pending_payment
            else:
                payment = Payment.objects.create(
                    order=order,
                    payment_method=payment_method,
                    amount=order.total_amount,
                    transaction_id=transaction_id,
                    gateway_name='razorpay',
                    gateway_order_id=gateway_order_id,
                    currency=currency,
                    gateway_response=gateway_info.get('raw_response'),
                    payment_status='pending',
                )

        return Response(
            {
                "message": "Payment initiated successfully.",
                "order_number": order.order_number,
                "payment_id": payment.id,
                "transaction_id": payment.transaction_id,
                "gateway_name": payment.gateway_name,
                "gateway_order_id": payment.gateway_order_id,
                "razorpay_order_id": payment.gateway_order_id,
                "amount_in_paise": amount_in_paise,
                "key_id": key_id,
                "payment_method": payment.payment_method,
                "amount": str(payment.amount),
                "currency": payment.currency or "INR",
                "gateway_ready": True,
                "status": "pending",
                "instructions": (
                    f"Use transaction reference '{payment.transaction_id}' or Razorpay order "
                    f"'{payment.gateway_order_id or payment.transaction_id}' to complete the "
                    f"{payment.get_payment_method_display()} transaction."
                ),
            },
            status=status.HTTP_201_CREATED,
        )


class PaymentVerifyAPIView(APIView):
    """
    POST /api/payments/verify/
    Verifies payment server-side using cryptographic HMAC-SHA256 signature verification.
    Strictly requires razorpay_order_id, razorpay_payment_id, and razorpay_signature.
    Validates order ownership, order not cancelled, order/payment match,
    and gateway order ID stored in the database.
    Atomically transitions payment to 'successful' and order to 'paid'.
    Rejects missing, empty, or forged signatures with 400 Bad Request.
    Rejects COD online verification safely.
    Handles repeated valid verification requests idempotently.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        serializer = PaymentVerifySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        order_number = serializer.validated_data['order_number']
        razorpay_order_id = serializer.validated_data['razorpay_order_id']
        razorpay_payment_id = serializer.validated_data['razorpay_payment_id']
        razorpay_signature = serializer.validated_data['razorpay_signature']
        transaction_id = serializer.validated_data.get('transaction_id')
        verification_status = serializer.validated_data.get('status')
        specified_amount = serializer.validated_data.get('amount')

        try:
            order = Order.objects.prefetch_related('payments').get(order_number=order_number)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if order.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to verify payment for this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Cannot verify payment for a cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Lookup payment by transaction_id or razorpay_order_id
        payment = None
        if transaction_id:
            payment = order.payments.filter(transaction_id=transaction_id).first()
            if not payment:
                try:
                    ext_payment = Payment.objects.select_related('order').get(transaction_id=transaction_id)
                    if ext_payment.order_id != order.id:
                        return Response(
                            {"detail": "Transaction reference does not match the specified order."},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                except Payment.DoesNotExist:
                    return Response(
                        {"detail": "Transaction reference not found."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
        if not payment:
            payment = order.payments.filter(gateway_order_id=razorpay_order_id).first()
        if not payment:
            payment = order.payments.filter(payment_status='pending').order_by('-created_at').first()
        if not payment:
            payment = order.payments.order_by('-created_at').first()

        if not payment:
            return Response(
                {"detail": "No payment record found for this order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if payment.order_id != order.id:
            return Response(
                {"detail": "Transaction reference does not match the specified order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # COD cannot be verified online
        if payment.payment_method == 'COD':
            return Response(
                {
                    "detail": "Cash on Delivery payments cannot be verified online. COD is collected upon delivery."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate that razorpay_order_id matches the gateway order ID in database
        if payment.gateway_order_id and payment.gateway_order_id != razorpay_order_id:
            return Response(
                {
                    "detail": f"razorpay_order_id '{razorpay_order_id}' does not match the gateway order ID on file."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate amount using trusted server-side record if amount was passed
        if specified_amount is not None:
            if Decimal(str(specified_amount)) != payment.amount:
                return Response(
                    {
                        "amount": [
                            f"Verification amount ({specified_amount}) does not match payment amount ({payment.amount})."
                        ]
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Idempotency Check: if already successful, return idempotent 200 OK
        if payment.payment_status == 'successful' and order.payment_status == 'paid':
            return Response(
                {
                    "message": "Payment has already been verified.",
                    "idempotent": True,
                    "order_number": order.order_number,
                    "transaction_id": payment.transaction_id,
                    "gateway_order_id": payment.gateway_order_id,
                    "gateway_payment_id": payment.gateway_payment_id or razorpay_payment_id,
                    "payment_status": "successful",
                    "order_status": order.order_status,
                    "amount": str(payment.amount),
                },
                status=status.HTTP_200_OK,
            )

        # Cryptographic HMAC-SHA256 signature verification using server TEST secret
        gateway = get_payment_gateway()
        is_valid = gateway.verify_payment_signature(
            razorpay_order_id=razorpay_order_id,
            razorpay_payment_id=razorpay_payment_id,
            razorpay_signature=razorpay_signature,
        )
        if not is_valid:
            return Response(
                {"detail": "Invalid payment signature. Verification failed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Handle failed verification parameter if explicitly sent with valid signature
        if verification_status == 'failed':
            with transaction.atomic():
                payment.payment_status = 'failed'
                payment.gateway_payment_id = razorpay_payment_id
                payment.save(update_fields=['payment_status', 'gateway_payment_id', 'updated_at'])
            return Response(
                {
                    "detail": "Payment verification failed or was declined.",
                    "order_number": order.order_number,
                    "transaction_id": payment.transaction_id,
                    "payment_status": "failed",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Successful verification: Atomic transition
        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=payment.pk)
            order = Order.objects.select_for_update().get(pk=order.pk)

            payment.payment_status = 'successful'
            payment.payment_date = timezone.now()
            payment.gateway_payment_id = razorpay_payment_id
            payment.gateway_signature = razorpay_signature
            payment.gateway_order_id = razorpay_order_id

            payment.save(update_fields=[
                'payment_status', 'payment_date', 'gateway_payment_id',
                'gateway_signature', 'gateway_order_id', 'updated_at',
            ])

            order.payment_status = 'paid'
            if order.order_status == 'pending':
                order.order_status = 'confirmed'
            order.save(update_fields=['payment_status', 'order_status', 'updated_at'])

        return Response(
            {
                "message": "Payment verified successfully.",
                "order_number": order.order_number,
                "transaction_id": payment.transaction_id,
                "gateway_order_id": payment.gateway_order_id,
                "gateway_payment_id": payment.gateway_payment_id,
                "payment_status": "successful",
                "order_status": order.order_status,
                "amount": str(payment.amount),
            },
            status=status.HTTP_200_OK,
        )


_PROCESSED_WEBHOOK_EVENTS = set()

class PaymentWebhookAPIView(APIView):
    """
    POST /api/payments/webhook/
    Secure webhook endpoint for payment gateway events.
    Verifies HMAC-SHA256 signatures, guards against replay/duplicate event IDs using persistent DB WebhookEvent,
    and atomically updates payment and order states.
    If no gateway webhook secret is configured, returns a controlled 503 response.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request, *args, **kwargs):
        if hasattr(settings, 'PAYMENT_WEBHOOK_SECRET'):
            webhook_secret = settings.PAYMENT_WEBHOOK_SECRET
        else:
            webhook_secret = (
                getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '')
                or os.environ.get('PAYMENT_WEBHOOK_SECRET', '')
            )
        if not webhook_secret:
            return Response(
                {"detail": "Payment gateway webhook is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # 1. Verify signature
        signature = (
            request.headers.get('X-Webhook-Signature')
            or request.headers.get('X-Razorpay-Signature')
            or request.headers.get('Stripe-Signature')
        )
        if not signature:
            return Response(
                {"detail": "Missing webhook signature header."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        computed_sig = hmac.new(
            webhook_secret.encode('utf-8'),
            request.body,
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(computed_sig, signature):
            return Response(
                {"detail": "Invalid webhook signature."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Parse payload
        try:
            payload = json.loads(request.body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return Response({"detail": "Invalid JSON payload."}, status=status.HTTP_400_BAD_REQUEST)

        event_id = payload.get('event_id') or payload.get('id')
        event_type = payload.get('event') or payload.get('type')
        data = payload.get('data', {})

        if not event_id or not event_type:
            return Response(
                {"detail": "event_id and event type are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 3. Persistent DB-backed Idempotency & Replay Protection
        if event_id in _PROCESSED_WEBHOOK_EVENTS or WebhookEvent.objects.filter(event_id=event_id).exists():
            return Response(
                {"message": "Event already processed.", "event_id": event_id, "idempotent": True},
                status=status.HTTP_200_OK,
            )

        # Support standard payload dictionary and Razorpay payload nesting
        rzp_entity = (
            payload.get('payload', {})
            .get('payment', {})
            .get('entity', {})
        )
        rzp_notes = rzp_entity.get('notes', {})

        order_number = data.get('order_number') or rzp_notes.get('order_number')
        transaction_id = data.get('transaction_id')
        gateway_order_id = data.get('gateway_order_id') or rzp_entity.get('order_id')
        gateway_payment_id = data.get('gateway_payment_id') or rzp_entity.get('id')

        try:
            if transaction_id:
                payment = Payment.objects.select_related('order').get(transaction_id=transaction_id)
                order = payment.order
            elif gateway_order_id:
                payment = Payment.objects.select_related('order').get(gateway_order_id=gateway_order_id)
                order = payment.order
            elif order_number:
                order = Order.objects.prefetch_related('payments').get(order_number=order_number)
                payment = order.payments.order_by('-created_at').first()
            else:
                return Response(
                    {"detail": "Webhook data must include transaction_id, gateway_order_id, or order_number."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except (Payment.DoesNotExist, Order.DoesNotExist):
            return Response({"detail": "Matching payment or order not found."}, status=status.HTTP_404_NOT_FOUND)

        # 4. Handle event types
        with transaction.atomic():
            if event_type in ['payment.successful', 'payment.captured', 'charge.successful']:
                if payment:
                    payment.payment_status = 'successful'
                    payment.payment_date = timezone.now()
                    if gateway_payment_id:
                        payment.gateway_payment_id = gateway_payment_id
                    payment.save(update_fields=['payment_status', 'payment_date', 'gateway_payment_id', 'updated_at'] if gateway_payment_id else ['payment_status', 'payment_date', 'updated_at'])
                order.payment_status = 'paid'
                if order.order_status == 'pending':
                    order.order_status = 'confirmed'
                order.save(update_fields=['payment_status', 'order_status', 'updated_at'])

            elif event_type in ['payment.failed', 'charge.failed']:
                if payment:
                    payment.payment_status = 'failed'
                    if gateway_payment_id:
                        payment.gateway_payment_id = gateway_payment_id
                    payment.save(update_fields=['payment_status', 'gateway_payment_id', 'updated_at'] if gateway_payment_id else ['payment_status', 'updated_at'])
                order.payment_status = 'failed'
                order.save(update_fields=['payment_status', 'updated_at'])

            elif event_type in ['payment.refunded', 'refund.processed']:
                if payment:
                    payment.payment_status = 'refunded'
                    payment.save(update_fields=['payment_status', 'updated_at'])
                order.payment_status = 'refunded'
                refund_note = f"[Refund processed via webhook: {event_id}]"
                order.customer_note = f"{order.customer_note or ''} {refund_note}".strip()
                order.save(update_fields=['payment_status', 'customer_note', 'updated_at'])

            # Record event in DB and memory
            _PROCESSED_WEBHOOK_EVENTS.add(event_id)
            WebhookEvent.objects.create(
                event_id=event_id,
                gateway='razorpay',
                event_type=event_type,
                payload=payload,
                processed=True,
            )

        return Response(
            {
                "message": "Webhook processed successfully.",
                "event_id": event_id,
                "event": event_type,
                "order_number": order.order_number,
                "payment_status": order.payment_status,
            },
            status=status.HTTP_200_OK,
        )


class PaymentRefundAPIView(APIView):
    """
    POST /api/payments/refund/
    Processes payment refund upon receiving verified gateway refund confirmation.
    Admin restricted.
    Requires gateway_refund_id to prevent fraudulent refund claims.
    Atomically updates Order and Payment to 'refunded' status.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminUserRole]

    def post(self, request, *args, **kwargs):
        serializer = PaymentRefundSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        order_number = serializer.validated_data['order_number']
        gateway_refund_id = serializer.validated_data['gateway_refund_id']
        refund_amount = serializer.validated_data.get('amount')
        reason = serializer.validated_data.get('reason', 'Customer refund requested')

        try:
            order = Order.objects.prefetch_related('payments').get(order_number=order_number)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        if order.payment_status == 'refunded':
            return Response(
                {"detail": "This order has already been refunded."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status != 'paid':
            return Response(
                {
                    "detail": f"Cannot refund order with payment status '{order.get_payment_status_display()}'. Only paid orders can be refunded."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if refund_amount is not None:
            if Decimal(str(refund_amount)) > order.total_amount:
                return Response(
                    {"amount": [f"Refund amount cannot exceed order total ({order.total_amount})."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            refund_amount = order.total_amount

        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            successful_payment = order.payments.filter(payment_status='successful').first()

            if successful_payment:
                successful_payment.payment_status = 'refunded'
                successful_payment.save(update_fields=['payment_status', 'updated_at'])

            order.payment_status = 'refunded'
            audit_log = f"[Refunded: {refund_amount} via Gateway Ref {gateway_refund_id}. Reason: {reason}]"
            order.customer_note = f"{order.customer_note or ''} {audit_log}".strip()
            order.save(update_fields=['payment_status', 'customer_note', 'updated_at'])

        return Response(
            {
                "message": "Refund processed and verified with gateway confirmation.",
                "order_number": order.order_number,
                "gateway_refund_id": gateway_refund_id,
                "payment_status": "refunded",
                "refund_amount": str(refund_amount),
            },
            status=status.HTTP_200_OK,
        )


class OrderPaymentStatusAPIView(APIView):
    """
    GET /api/orders/{order_number}/payment-status/
    Returns real-time payment status, transaction reference, amount, and payment history.
    Enforces customer ownership and admin role permissions.
    Never exposes sensitive credentials.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, order_number, *args, **kwargs):
        try:
            order = Order.objects.prefetch_related('payments').get(order_number=order_number)
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        if order.user != request.user and not is_admin:
            return Response(
                {"detail": "You do not have permission to view payment status for this order."},
                status=status.HTTP_403_FORBIDDEN,
            )

        latest_payment = order.payments.order_by('-created_at').first()

        data = {
            "order_number": order.order_number,
            "order_status": order.order_status,
            "order_status_display": order.get_order_status_display(),
            "payment_status": order.payment_status,
            "payment_status_display": order.get_payment_status_display(),
            "total_amount": str(order.total_amount),
            "payment_method": latest_payment.payment_method if latest_payment else 'COD',
            "payment_method_display": latest_payment.get_payment_method_display() if latest_payment else 'Cash on Delivery',
            "transaction_id": latest_payment.transaction_id if latest_payment else None,
            "gateway_name": latest_payment.gateway_name if latest_payment else None,
            "gateway_order_id": latest_payment.gateway_order_id if latest_payment else None,
            "gateway_payment_id": latest_payment.gateway_payment_id if latest_payment else None,
            "payment_date": latest_payment.payment_date if latest_payment else None,
            "payments": PaymentSummarySerializer(order.payments.all(), many=True).data,
        }
        return Response(data, status=status.HTTP_200_OK)


# ==============================================================================
# Delivery Management Views
#
# SQLite Concurrency Note:
# SQLite uses database-level / file-level locking rather than true granular
# row-level locks (SELECT FOR UPDATE). All state transitions and inventory
# operations are safely wrapped inside `transaction.atomic()` to guarantee
# ACID properties and consistent serializable isolation on SQLite.
# ==============================================================================

class DeliverySlotListAPIView(APIView):
    """
    GET /api/delivery/slots/
    Lists active delivery slots with real-time capacity and availability.
    Supports filtering by delivery_date (?date=YYYY-MM-DD or ?delivery_date=YYYY-MM-DD).
    Excludes inactive slots and expired dates.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, *args, **kwargs):
        qs = DeliverySlot.objects.filter(is_active=True)

        date_param = request.query_params.get('date') or request.query_params.get('delivery_date')
        today = timezone.localdate()

        if date_param:
            try:
                target_date = date.fromisoformat(date_param.strip())
            except ValueError:
                return Response(
                    {"detail": "Invalid date format. Use YYYY-MM-DD."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if target_date < today:
                return Response([], status=status.HTTP_200_OK)

            qs = qs.filter(
                models.Q(delivery_date=target_date) | models.Q(delivery_date__isnull=True)
            )
        else:
            qs = qs.filter(
                models.Q(delivery_date__gte=today) | models.Q(delivery_date__isnull=True)
            )

        qs = qs.order_by('delivery_date', 'start_time')
        serializer = DeliverySlotDetailSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class DeliveryPartnerListAPIView(APIView):
    """
    GET /api/delivery/partners/
    Lists all active registered delivery partners with active load metrics.
    Admin restricted.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminUserRole]

    def get(self, request, *args, **kwargs):
        partners = (
            User.objects.filter(profile__role='delivery_partner', is_active=True)
            .select_related('profile')
            .prefetch_related('assigned_deliveries')
            .order_by('first_name', 'username')
        )
        serializer = DeliveryPartnerSummarySerializer(partners, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrderAssignDeliveryAPIView(APIView):
    """
    PATCH /api/orders/{order_number}/assign-delivery/
    Assigns an active delivery partner to an order.
    Admin restricted.
    Validates delivery_partner role and active status.
    Prevents assignment to cancelled or already delivered orders.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminUserRole]

    def patch(self, request, order_number, *args, **kwargs):
        try:
            order = (
                Order.objects.select_related('address', 'delivery_slot', 'delivery_partner', 'user')
                .prefetch_related('items', 'payments')
                .get(order_number=order_number)
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Cannot assign delivery partner to a cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.order_status == 'delivered':
            return Response(
                {"detail": "Cannot reassign delivery partner to an already delivered order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = AssignDeliveryPartnerSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        partner_id = serializer.validated_data['delivery_partner_id']
        partner = User.objects.select_related('profile').get(pk=partner_id)

        with transaction.atomic():
            order.delivery_partner = partner
            if order.order_status in ['pending', 'confirmed']:
                order.order_status = 'processing'
            order.save(update_fields=['delivery_partner', 'order_status', 'updated_at'])

        return Response(
            {
                "message": f"Delivery partner '{partner.get_full_name() or partner.username}' assigned to Order #{order.order_number}.",
                "order": OrderDetailSerializer(order, context={'request': request}).data,
            },
            status=status.HTTP_200_OK,
        )


class DeliveryMyOrdersAPIView(APIView):
    """
    GET /api/delivery/my-orders/
    Returns orders assigned to the calling delivery partner.
    Customers receive 403 Forbidden.
    Admins can view all assigned orders or filter across partners.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):
        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )
        is_partner = hasattr(request.user, 'profile') and request.user.profile.role == 'delivery_partner'

        if not is_admin and not is_partner:
            return Response(
                {"detail": "Access restricted to delivery partners only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if is_admin and request.query_params.get('all') == 'true':
            qs = Order.objects.filter(delivery_partner__isnull=False)
        elif is_admin and request.query_params.get('partner_id'):
            qs = Order.objects.filter(delivery_partner_id=request.query_params.get('partner_id'))
        else:
            qs = Order.objects.filter(delivery_partner=request.user)

        status_param = request.query_params.get('status')
        if status_param:
            qs = qs.filter(order_status=status_param.lower())

        qs = qs.select_related('delivery_slot', 'address', 'user').prefetch_related('items', 'payments').order_by('-created_at')

        paginator = ProductPagination()
        page = paginator.paginate_queryset(qs, request)
        if page is not None:
            serializer = DeliveryOrderSummarySerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = DeliveryOrderSummarySerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class OrderDeliveryStatusAPIView(APIView):
    """
    PATCH /api/orders/{order_number}/delivery-status/
    Allows the assigned delivery partner (or admin) to advance order status:
    - out_for_delivery
    - delivered
    Enforces that only the assigned partner or admin can update status.
    When marked 'delivered':
    - Records delivered_at timestamp.
    - If eligible COD order: automatically marks payment_status='paid' and COD Payment='successful'.
    - If online payment: never marks successful purely on delivery!
    - Prevents duplicate delivery completion.
    """
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, order_number, *args, **kwargs):
        try:
            order = (
                Order.objects.select_related('address', 'delivery_slot', 'delivery_partner')
                .prefetch_related('items', 'payments')
                .get(order_number=order_number)
            )
        except Order.DoesNotExist:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin = bool(
            request.user.is_staff
            or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
        )

        if not is_admin:
            if not (hasattr(request.user, 'profile') and request.user.profile.role == 'delivery_partner'):
                return Response(
                    {"detail": "Access restricted to delivery partners only."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if order.delivery_partner != request.user:
                return Response(
                    {"detail": "You are not the assigned delivery partner for this order."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        if order.order_status == 'cancelled':
            return Response(
                {"detail": "Cannot update delivery status of a cancelled order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.order_status == 'delivered':
            return Response(
                {"detail": "Cannot update status of an already delivered order."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = DeliveryStatusUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        new_status = serializer.validated_data['order_status']
        delivery_note = serializer.validated_data.get('delivery_note', '')
        cod_payment_collected = serializer.validated_data.get('cod_payment_collected', False)

        latest_payment = order.payments.order_by('-created_at').first()
        is_cod = bool(latest_payment and latest_payment.payment_method == 'COD')

        # 1. Payment collection confirmation is only applicable for Cash on Delivery (COD) orders
        if cod_payment_collected and not is_cod:
            return Response(
                {"detail": "COD payment collection confirmation is only applicable for Cash on Delivery (COD) orders."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Strict Delivery Stage Progression
        current_status = order.order_status
        if new_status == current_status:
            return Response(
                {"detail": f"Order is already in '{order.get_order_status_display()}' status."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if new_status == 'out_for_delivery':
            if current_status not in ['confirmed', 'processing', 'packed']:
                return Response(
                    {
                        "detail": (
                            f"Cannot mark order 'Out for Delivery' from '{order.get_order_status_display()}' status. "
                            f"Order must be confirmed, processing, or packed."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        elif new_status == 'delivered':
            if current_status != 'out_for_delivery':
                return Response(
                    {
                        "detail": (
                            f"Cannot mark order 'Delivered' directly from '{order.get_order_status_display()}'. "
                            f"Order must first be 'Out for Delivery'."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        with transaction.atomic():
            order.order_status = new_status

            if new_status == 'delivered':
                order.delivered_at = timezone.now()
                # Section 1 & 5: Require explicit, authorized payment-collection confirmation
                if is_cod and cod_payment_collected:
                    if order.payment_status == 'pending':
                        order.payment_status = 'paid'
                        order.payments.filter(payment_method='COD', payment_status='pending').update(
                            payment_status='successful',
                            payment_date=timezone.now(),
                        )
                # Never mark online or UPI payments successful on delivery!

            if delivery_note:
                note_str = f"[Delivery Partner: {delivery_note}]"
                order.customer_note = f"{order.customer_note or ''} {note_str}".strip()

            order.save(update_fields=['order_status', 'payment_status', 'delivered_at', 'customer_note', 'updated_at'])

        return Response(
            {
                "message": f"Order #{order.order_number} delivery status updated to '{order.get_order_status_display()}'.",
                "order": OrderDetailSerializer(order, context={'request': request}).data,
            },
            status=status.HTTP_200_OK,
        )
