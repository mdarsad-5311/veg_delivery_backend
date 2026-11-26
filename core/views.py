"""
API Views for FreshVeg User Authentication, Profile Management, and Category Catalog.
"""

import os
from decimal import Decimal
from django.db import models, transaction
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.pagination import PageNumberPagination
from rest_framework.authtoken.models import Token
from .models import Category, Product, Address, Cart, CartItem
from .permissions import IsAdminOrReadOnly, IsAdminUserRole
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
# Category CRUD Views (Step 4)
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
# Product Views & Pagination (Step 5)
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
# Address Views (Step 6)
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
# Cart Management API Views (Step 7)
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




