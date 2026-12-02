"""
Serializers for FreshVeg Authentication and User Management.
"""

import os
from decimal import Decimal
from rest_framework import serializers
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from .models import (
    UserProfile,
    Cart,
    CartItem,
    Category,
    Product,
    Address,
    Order,
    OrderItem,
    Payment,
    DeliverySlot,
)


MAX_IMAGE_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
ALLOWED_IMAGE_CONTENT_TYPES = {
    'image/jpeg',
    'image/png',
    'image/webp',
    'image/gif',
}
ALLOWED_PILLOW_FORMATS = {'JPEG', 'PNG', 'WEBP', 'GIF'}


def validate_uploaded_image(image_file):
    """Validate uploaded image size, extension, MIME type, and Pillow image content."""
    if not image_file:
        return image_file

    file_size = getattr(image_file, 'size', None)
    if file_size is not None and file_size > MAX_IMAGE_UPLOAD_SIZE_BYTES:
        raise serializers.ValidationError("Image file size must not exceed 5 MB.")

    filename = getattr(image_file, 'name', '') or ''
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise serializers.ValidationError(
            "Unsupported image extension. Allowed formats: JPG, JPEG, PNG, WEBP, GIF."
        )

    content_type = (getattr(image_file, 'content_type', '') or '').lower()
    if content_type and content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise serializers.ValidationError("Unsupported image content type.")

    try:
        from PIL import Image

        pos = image_file.tell() if hasattr(image_file, 'tell') else 0
        image_file.seek(0)
        with Image.open(image_file) as img:
            img_format = (img.format or '').upper()
            img.verify()
        image_file.seek(pos)
        if img_format and img_format not in ALLOWED_PILLOW_FORMATS:
            raise serializers.ValidationError("Unsupported image content format.")
    except serializers.ValidationError:
        raise
    except Exception:
        raise serializers.ValidationError("Invalid or corrupted image file.")

    return image_file


# ==============================================================================
# User & Profile Output Serializers
# ==============================================================================

class UserSummarySerializer(serializers.ModelSerializer):
    """Compact summary of user and profile information."""
    phone_number = serializers.CharField(source='profile.phone_number', read_only=True)
    role = serializers.CharField(source='profile.role', read_only=True)
    is_verified = serializers.BooleanField(source='profile.is_verified', read_only=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'first_name',
            'last_name',
            'full_name',
            'phone_number',
            'role',
            'is_verified',
        ]
        read_only_fields = fields

    def get_full_name(self, obj):
        name = f"{obj.first_name} {obj.last_name}".strip()
        return name if name else obj.username


class UserProfileSerializer(serializers.ModelSerializer):
    """Full user profile for viewing and editing."""
    full_name = serializers.CharField(required=False, write_only=True)
    email = serializers.EmailField(required=False)
    phone_number = serializers.CharField(source='profile.phone_number', required=False)
    profile_image = serializers.ImageField(source='profile.profile_image', required=False, allow_null=True)
    date_of_birth = serializers.DateField(source='profile.date_of_birth', required=False, allow_null=True)
    gender = serializers.CharField(source='profile.gender', required=False, allow_null=True)
    role = serializers.CharField(source='profile.role', read_only=True)
    is_verified = serializers.BooleanField(source='profile.is_verified', read_only=True)
    created_at = serializers.DateTimeField(source='profile.created_at', read_only=True)

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'email',
            'first_name',
            'last_name',
            'full_name',
            'phone_number',
            'profile_image',
            'date_of_birth',
            'gender',
            'role',
            'is_verified',
            'created_at',
        ]
        read_only_fields = ['id', 'username', 'role', 'is_verified', 'created_at']

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        name = f"{instance.first_name} {instance.last_name}".strip()
        ret['full_name'] = name if name else instance.username
        return ret

    def validate_email(self, value):
        user = self.instance
        if value and User.objects.filter(email__iexact=value).exclude(pk=user.pk).exists():
            raise serializers.ValidationError("An account with this email address already exists.")
        return value.lower()

    def validate_phone_number(self, value):
        user = self.instance
        if value and UserProfile.objects.filter(phone_number=value).exclude(user=user).exists():
            raise serializers.ValidationError("An account with this phone number already exists.")
        return value

    def validate_profile_image(self, value):
        return validate_uploaded_image(value)

    def update(self, instance, validated_data):
        profile_data = validated_data.pop('profile', {})
        full_name = validated_data.pop('full_name', None)

        if full_name is not None:
            parts = full_name.strip().split(' ', 1)
            instance.first_name = parts[0]
            instance.last_name = parts[1] if len(parts) > 1 else ''

        if 'email' in validated_data:
            instance.email = validated_data['email']

        instance.save()

        # Update profile fields safely
        profile = instance.profile
        for attr, value in profile_data.items():
            # Security guard: never allow role or is_verified to be modified via profile API
            if attr not in ['role', 'is_verified']:
                setattr(profile, attr, value)
        profile.save()

        return instance


# ==============================================================================
# Authentication Input Serializers
# ==============================================================================

class UserRegistrationSerializer(serializers.Serializer):
    """Validates public registration requests."""
    full_name = serializers.CharField(max_length=150, required=True)
    email = serializers.EmailField(required=True)
    mobile_number = serializers.CharField(max_length=15, required=True)
    password = serializers.CharField(
        write_only=True,
        required=True,
        min_length=6,
        style={'input_type': 'password'},
    )
    confirm_password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
    )

    def validate_email(self, value):
        email_clean = value.strip().lower()
        if User.objects.filter(email__iexact=email_clean).exists():
            raise serializers.ValidationError("An account with this email address already exists.")
        return email_clean

    def validate_mobile_number(self, value):
        phone_clean = value.strip().replace(' ', '').replace('-', '')
        if UserProfile.objects.filter(phone_number=phone_clean).exists():
            raise serializers.ValidationError("An account with this mobile number already exists.")
        return phone_clean

    def validate(self, attrs):
        if attrs['password'] != attrs['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})

        # Run Django's built-in password validators
        try:
            validate_password(attrs['password'])
        except DjangoValidationError as err:
            raise serializers.ValidationError({"password": list(err.messages)})

        return attrs

    def create(self, validated_data):
        email = validated_data['email']
        mobile_number = validated_data['mobile_number']
        password = validated_data['password']
        full_name = validated_data['full_name'].strip()

        parts = full_name.split(' ', 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ''

        # Unique username derived from email or mobile number
        username = email.split('@')[0].lower()
        if User.objects.filter(username=username).exists():
            username = f"{username}_{mobile_number[-4:]}"

        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
        )

        # Enforce default role as 'customer'
        UserProfile.objects.create(
            user=user,
            phone_number=mobile_number,
            role='customer',
            is_verified=False,
        )

        # Initialize empty shopping cart for the new customer
        Cart.objects.get_or_create(user=user)

        return user


class UserLoginSerializer(serializers.Serializer):
    """Validates login with email, mobile number, or username."""
    identifier = serializers.CharField(
        required=True,
        help_text="Login identifier: email address, mobile number, or username",
    )
    password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
    )

    def validate(self, attrs):
        identifier = attrs.get('identifier', '').strip()
        password = attrs.get('password', '')

        if not identifier or not password:
            raise serializers.ValidationError("Both login identifier and password are required.")

        user = None

        # 1. Try matching by email
        user = User.objects.filter(email__iexact=identifier).first()

        # 2. Try matching by phone number via UserProfile
        if not user:
            phone_clean = identifier.replace(' ', '').replace('-', '')
            profile = UserProfile.objects.filter(phone_number=phone_clean).select_related('user').first()
            if profile:
                user = profile.user

        # 3. Try matching by username
        if not user:
            user = User.objects.filter(username__iexact=identifier).first()

        if not user or not user.check_password(password):
            raise serializers.ValidationError("Invalid credentials. Please check your credentials and try again.")

        if not user.is_active:
            raise serializers.ValidationError("This account has been deactivated. Please contact customer support.")

        attrs['user'] = user
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    """Validates password change requests for authenticated users."""
    current_password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
    )
    new_password = serializers.CharField(
        write_only=True,
        required=True,
        min_length=6,
        style={'input_type': 'password'},
    )
    confirm_new_password = serializers.CharField(
        write_only=True,
        required=True,
        style={'input_type': 'password'},
    )

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

    def validate_current_password(self, value):
        if not self.user or not self.user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_new_password']:
            raise serializers.ValidationError({"confirm_new_password": "New passwords do not match."})

        if attrs['current_password'] == attrs['new_password']:
            raise serializers.ValidationError({"new_password": "New password cannot be identical to the current password."})

        try:
            validate_password(attrs['new_password'], user=self.user)
        except DjangoValidationError as err:
            raise serializers.ValidationError({"new_password": list(err.messages)})

        return attrs


# ==============================================================================
# Category Serializers
# ==============================================================================

class CategorySerializer(serializers.ModelSerializer):
    """
    Serializer for Category model supporting CRUD operations, image uploads,
    and hierarchy tracking.
    """
    products_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Category
        fields = [
            'id',
            'name',
            'slug',
            'description',
            'image',
            'parent',
            'is_active',
            'products_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'slug', 'products_count', 'created_at', 'updated_at']

    def get_products_count(self, obj):
        return obj.products.count() if hasattr(obj, 'products') else 0

    def validate_name(self, value):
        name_clean = value.strip()
        if not name_clean:
            raise serializers.ValidationError("Category name cannot be blank.")
        qs = Category.objects.filter(name__iexact=name_clean)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A category with this name already exists.")
        return name_clean

    def validate_image(self, value):
        return validate_uploaded_image(value)


# ==============================================================================
# Product Serializers
# ==============================================================================

class CategorySummarySerializer(serializers.ModelSerializer):
    """Compact summary of category for nested product representations."""
    class Meta:
        model = Category
        fields = ['id', 'name', 'slug', 'image']
        read_only_fields = fields


class ProductSerializer(serializers.ModelSerializer):
    """
    Serializer for Product model supporting full CRUD, automatic slug generation,
    pricing calculations, stock validation, and image upload.
    """
    category_details = CategorySummarySerializer(source='category', read_only=True)
    effective_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    final_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    in_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Product
        fields = [
            'id',
            'name',
            'slug',
            'sku',
            'category',
            'category_details',
            'description',
            'image',
            'price',
            'discount_price',
            'effective_price',
            'final_price',
            'unit',
            'stock_quantity',
            'is_available',
            'is_active',
            'is_featured',
            'in_stock',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'slug',
            'sku',
            'category_details',
            'effective_price',
            'final_price',
            'in_stock',
            'created_at',
            'updated_at',
        ]

    def validate_name(self, value):
        name_clean = value.strip()
        if not name_clean:
            raise serializers.ValidationError("Product name cannot be blank.")
        return name_clean

    def validate_price(self, value):
        if value < Decimal('0.00'):
            raise serializers.ValidationError("Price cannot be negative.")
        return value

    def validate_stock_quantity(self, value):
        if value < 0:
            raise serializers.ValidationError("Stock quantity cannot be negative.")
        return value

    def validate_discount_price(self, value):
        if value is not None and value < Decimal('0.00'):
            raise serializers.ValidationError("Discount price cannot be negative.")
        return value

    def validate_image(self, value):
        return validate_uploaded_image(value)

    def validate(self, attrs):
        price = attrs.get('price')
        if price is None and self.instance:
            price = self.instance.price

        discount_price = attrs.get('discount_price')
        if discount_price is None and self.instance and 'discount_price' not in attrs:
            discount_price = self.instance.discount_price

        if discount_price is not None and price is not None:
            if discount_price >= price:
                raise serializers.ValidationError({
                    "discount_price": "Discount price must be strictly less than the regular price."
                })

        # Ensure availability matches active status and stock quantity
        is_active = attrs.get('is_active')
        if is_active is None and self.instance:
            is_active = self.instance.is_active
        elif is_active is None:
            is_active = True

        stock_quantity = attrs.get('stock_quantity')
        if stock_quantity is None and self.instance:
            stock_quantity = self.instance.stock_quantity
        elif stock_quantity is None:
            stock_quantity = 0

        if not is_active or stock_quantity <= 0:
            attrs['is_available'] = False
        else:
            attrs['is_available'] = True

        return attrs


class ProductStockUpdateSerializer(serializers.Serializer):
    """Serializer for administrative stock quantity updates."""
    stock_quantity = serializers.IntegerField(
        min_value=0,
        required=True,
        error_messages={"min_value": "Stock quantity cannot be negative."}
    )


# ==============================================================================
# Address Serializers
# ==============================================================================

class AddressSerializer(serializers.ModelSerializer):
    """
    Serializer for customer delivery addresses with field validations
    and automated user association.
    """
    class Meta:
        model = Address
        fields = [
            'id',
            'user',
            'full_name',
            'phone_number',
            'address_line_1',
            'address_line_2',
            'landmark',
            'city',
            'state',
            'postal_code',
            'address_type',
            'is_default',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'user', 'created_at', 'updated_at']

    def to_internal_value(self, data):
        if isinstance(data, dict) and 'address_type' in data:
            val = str(data['address_type']).strip().lower()
            if val == 'work':
                data = data.copy()
                data['address_type'] = 'office'
        return super().to_internal_value(data)

    def validate_full_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError("Full name cannot be blank.")
        return name

    def validate_phone_number(self, value):
        phone = value.strip().replace(' ', '').replace('-', '')
        if not phone or len(phone) < 10:
            raise serializers.ValidationError("Please provide a valid phone number (minimum 10 digits).")
        return phone

    def validate_address_line_1(self, value):
        addr = value.strip()
        if not addr:
            raise serializers.ValidationError("Address line 1 cannot be blank.")
        return addr

    def validate_city(self, value):
        city = value.strip()
        if not city:
            raise serializers.ValidationError("City cannot be blank.")
        return city

    def validate_state(self, value):
        state = value.strip()
        if not state:
            raise serializers.ValidationError("State cannot be blank.")
        return state

    def validate_postal_code(self, value):
        pin = value.strip().replace(' ', '')
        if not pin or len(pin) < 4:
            raise serializers.ValidationError("Please provide a valid postal code.")
        return pin

    def create(self, validated_data):
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user.is_authenticated:
            validated_data['user'] = request.user

        user = validated_data.get('user')
        # If user has no existing addresses, set this address as default
        if user and not Address.objects.filter(user=user).exists():
            validated_data['is_default'] = True

        return super().create(validated_data)


# ==============================================================================
# Cart Serializers
# ==============================================================================

class CartItemSerializer(serializers.ModelSerializer):
    """
    Serializer for individual items in the customer's shopping cart.
    Provides complete product metadata and item subtotals.
    """
    product_id = serializers.IntegerField(source='product.id', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_slug = serializers.CharField(source='product.slug', read_only=True)
    product_image = serializers.SerializerMethodField()
    unit = serializers.CharField(source='product.unit', read_only=True)
    price = serializers.DecimalField(
        source='product.price',
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    discount_price = serializers.DecimalField(
        source='product.discount_price',
        max_digits=10,
        decimal_places=2,
        read_only=True,
        allow_null=True,
    )
    effective_price = serializers.DecimalField(
        source='product.effective_price',
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    stock_quantity = serializers.IntegerField(source='product.stock_quantity', read_only=True)
    is_available = serializers.BooleanField(source='product.is_available', read_only=True)
    item_subtotal = serializers.DecimalField(
        source='item_total',
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = CartItem
        fields = [
            'id',
            'product_id',
            'product_name',
            'product_slug',
            'product_image',
            'unit',
            'price',
            'discount_price',
            'effective_price',
            'stock_quantity',
            'is_available',
            'quantity',
            'item_subtotal',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'product_id',
            'product_name',
            'product_slug',
            'product_image',
            'unit',
            'price',
            'discount_price',
            'effective_price',
            'stock_quantity',
            'is_available',
            'item_subtotal',
            'created_at',
            'updated_at',
        ]

    def get_product_image(self, obj):
        if obj.product.image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.product.image.url)
            return obj.product.image.url
        return None


class CartSerializer(serializers.ModelSerializer):
    """
    Serializer for customer shopping cart. Includes all cart items,
    item counts, subtotal, delivery charges, discounts, and final total.
    """
    items = CartItemSerializer(many=True, read_only=True)
    total_items = serializers.IntegerField(read_only=True)
    cart_subtotal = serializers.DecimalField(
        source='subtotal',
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    subtotal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    delivery_charge = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    discount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )
    final_total = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = Cart
        fields = [
            'id',
            'total_items',
            'items',
            'subtotal',
            'cart_subtotal',
            'delivery_charge',
            'discount',
            'final_total',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class AddToCartSerializer(serializers.Serializer):
    """
    Validates payload for adding products to cart:
    Checks product existence, availability, active state, and inventory limits.
    """
    product_id = serializers.IntegerField(
        required=True,
        error_messages={"required": "product_id is required."}
    )
    quantity = serializers.IntegerField(
        default=1,
        min_value=1,
        required=False,
        error_messages={"min_value": "Quantity must be at least 1."}
    )

    def validate_product_id(self, value):
        try:
            product = Product.objects.get(pk=value)
        except Product.DoesNotExist:
            raise serializers.ValidationError("Product does not exist.")
        return value

    def validate(self, attrs):
        product_id = attrs.get('product_id')
        quantity = attrs.get('quantity', 1)
        product = Product.objects.get(pk=product_id)

        if not product.is_active or not product.is_available:
            raise serializers.ValidationError({
                "product": f"'{product.name}' is currently unavailable for purchase."
            })

        if product.stock_quantity <= 0:
            raise serializers.ValidationError({
                "stock": f"'{product.name}' is currently out of stock."
            })

        cart = self.context.get('cart')
        existing_qty = 0
        if cart:
            existing_item = cart.items.filter(product=product).first()
            if existing_item:
                existing_qty = existing_item.quantity

        total_requested = existing_qty + quantity
        if total_requested > product.stock_quantity:
            remaining = product.stock_quantity - existing_qty
            if remaining <= 0:
                raise serializers.ValidationError({
                    "quantity": f"Cannot add more '{product.name}'. You already have {existing_qty} in your cart, which is all available stock."
                })
            raise serializers.ValidationError({
                "quantity": f"Cannot add {quantity} units. Only {remaining} more unit(s) available in stock (current cart: {existing_qty}, stock: {product.stock_quantity})."
            })

        attrs['product'] = product
        return attrs


class UpdateCartItemSerializer(serializers.Serializer):
    """
    Validates payload for updating quantity of a cart line item.
    """
    item_id = serializers.IntegerField(
        required=False,
        error_messages={"invalid": "Invalid item_id."}
    )
    quantity = serializers.IntegerField(
        required=True,
        min_value=1,
        error_messages={
            "required": "quantity is required.",
            "min_value": "Quantity must be at least 1.",
        }
    )


# ==============================================================================
# Order Serializers
# ==============================================================================

class DeliverySlotSummarySerializer(serializers.ModelSerializer):
    """Compact summary of delivery slot information for orders."""
    formatted_time = serializers.SerializerMethodField()

    class Meta:
        model = DeliverySlot
        fields = [
            'id',
            'name',
            'delivery_date',
            'start_time',
            'end_time',
            'formatted_time',
        ]
        read_only_fields = fields

    def get_formatted_time(self, obj):
        try:
            return f"{obj.start_time.strftime('%I:%M %p')} - {obj.end_time.strftime('%I:%M %p')}"
        except Exception:
            return f"{obj.start_time} - {obj.end_time}"


class PaymentSummarySerializer(serializers.ModelSerializer):
    """Payment transaction summary for order details."""
    payment_method_display = serializers.CharField(source='get_payment_method_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)

    class Meta:
        model = Payment
        fields = [
            'id',
            'payment_method',
            'payment_method_display',
            'transaction_id',
            'gateway_name',
            'gateway_order_id',
            'gateway_payment_id',
            'currency',
            'amount',
            'payment_status',
            'payment_status_display',
            'payment_date',
            'created_at',
        ]
        read_only_fields = fields


class OrderItemSerializer(serializers.ModelSerializer):
    """
    Immutable line item snapshot of an ordered vegetable/fruit.
    """
    product_image = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            'id',
            'product',
            'product_name',
            'product_image',
            'product_price',
            'quantity',
            'unit',
            'total_price',
            'created_at',
        ]
        read_only_fields = fields

    def get_product_image(self, obj):
        if obj.product and obj.product.image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.product.image.url)
            return obj.product.image.url
        return None


class OrderCreateSerializer(serializers.Serializer):
    """
    Validates checkout payload:
    - address_id: must belong to the authenticated customer
    - delivery_slot_id: optional, must be active, capacity available, date >= today
    - payment_method: COD, UPI, online
    - customer_note: optional text
    """
    address_id = serializers.IntegerField(
        required=True,
        error_messages={"required": "address_id is required."}
    )
    delivery_slot_id = serializers.IntegerField(
        required=False,
        allow_null=True,
    )
    payment_method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHOD_CHOICES,
        default='COD',
    )
    customer_note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
    )

    def validate_address_id(self, value):
        request = self.context.get('request')
        try:
            address = Address.objects.get(pk=value)
        except Address.DoesNotExist:
            raise serializers.ValidationError("Delivery address does not exist.")

        if request and address.user != request.user:
            raise serializers.ValidationError("You do not have permission to use this address.")

        return value

    def validate_delivery_slot_id(self, value):
        if value is None:
            return value
        try:
            slot = DeliverySlot.objects.get(pk=value, is_active=True)
        except DeliverySlot.DoesNotExist:
            raise serializers.ValidationError("Delivery slot does not exist or is inactive.")

        from django.utils import timezone
        today = timezone.localdate()
        if slot.delivery_date and slot.delivery_date < today:
            raise serializers.ValidationError("Selected delivery slot date is in the past.")

        # Check capacity
        active_orders = slot.orders.filter(
            order_status__in=['pending', 'confirmed', 'processing', 'packed', 'out_for_delivery']
        ).count()
        if active_orders >= slot.max_orders:
            raise serializers.ValidationError("Selected delivery slot is fully booked. Please choose another slot.")

        return value

    def validate(self, attrs):
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError("Authentication is required.")

        cart = Cart.objects.filter(user=request.user).first()
        if not cart or not cart.items.exists():
            raise serializers.ValidationError({
                "cart": "Your shopping cart is empty. Add products before placing an order."
            })

        # Verify stock and availability for each cart item
        for item in cart.items.select_related('product'):
            prod = item.product
            if not prod.is_active or not prod.is_available:
                raise serializers.ValidationError({
                    "stock": f"'{prod.name}' is currently unavailable."
                })
            if item.quantity > prod.stock_quantity:
                raise serializers.ValidationError({
                    "stock": f"Insufficient stock for '{prod.name}'. Only {prod.stock_quantity} available, but {item.quantity} requested."
                })

        return attrs


class OrderDetailSerializer(serializers.ModelSerializer):
    """
    Complete order representation for order detail endpoint and checkout response.
    Includes immutable snapshots of address and line items, plus slot and payment summaries.
    """
    items = OrderItemSerializer(many=True, read_only=True)
    items_count = serializers.IntegerField(source='items.count', read_only=True)
    total_items = serializers.SerializerMethodField()
    order_status_display = serializers.CharField(source='get_order_status_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)
    delivery_slot_details = DeliverySlotSummarySerializer(source='delivery_slot', read_only=True)
    shipping_address = serializers.SerializerMethodField()
    latest_payment = serializers.SerializerMethodField()
    delivery_partner_name = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            'id',
            'order_number',
            'order_status',
            'order_status_display',
            'payment_status',
            'payment_status_display',
            'subtotal',
            'delivery_charge',
            'discount_amount',
            'total_amount',
            'shipping_address',
            'delivery_slot',
            'delivery_slot_details',
            'latest_payment',
            'delivery_partner',
            'delivery_partner_name',
            'delivered_at',
            'items_count',
            'total_items',
            'items',
            'customer_note',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def get_delivery_partner_name(self, obj):
        if obj.delivery_partner:
            full = f"{obj.delivery_partner.first_name} {obj.delivery_partner.last_name}".strip()
            return full or obj.delivery_partner.username
        return None

    def get_total_items(self, obj):
        return sum(item.quantity for item in obj.items.all())

    def get_shipping_address(self, obj):
        return {
            'full_name': obj.shipping_full_name,
            'phone_number': obj.shipping_phone_number,
            'address_line_1': obj.shipping_address_line_1,
            'address_line_2': obj.shipping_address_line_2,
            'landmark': obj.shipping_landmark,
            'city': obj.shipping_city,
            'state': obj.shipping_state,
            'postal_code': obj.shipping_postal_code,
        }

    def get_latest_payment(self, obj):
        latest = obj.payments.order_by('-created_at').first()
        if latest:
            return PaymentSummarySerializer(latest).data
        return None


class OrderListSerializer(serializers.ModelSerializer):
    """
    Compact order summary for customer order history.
    """
    items_count = serializers.IntegerField(source='items.count', read_only=True)
    total_items = serializers.SerializerMethodField()
    order_status_display = serializers.CharField(source='get_order_status_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)
    payment_method = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            'id',
            'order_number',
            'order_status',
            'order_status_display',
            'payment_status',
            'payment_status_display',
            'payment_method',
            'subtotal',
            'delivery_charge',
            'discount_amount',
            'total_amount',
            'shipping_city',
            'items_count',
            'total_items',
            'created_at',
        ]
        read_only_fields = fields

    def get_total_items(self, obj):
        return sum(item.quantity for item in obj.items.all())

    def get_payment_method(self, obj):
        latest = obj.payments.order_by('-created_at').first()
        return latest.payment_method if latest else 'COD'


class OrderCancelSerializer(serializers.Serializer):
    """
    Serializer for cancelling an order.
    """
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        default='Customer requested cancellation'
    )


class OrderStatusUpdateSerializer(serializers.Serializer):
    """
    Administrative serializer for updating order and payment statuses.
    """
    order_status = serializers.ChoiceField(
        choices=Order.ORDER_STATUS_CHOICES,
        required=True,
    )
    payment_status = serializers.ChoiceField(
        choices=Order.PAYMENT_STATUS_CHOICES,
        required=False,
    )


# ==============================================================================
# Payment Serializers
# ==============================================================================

class PaymentInitiateSerializer(serializers.Serializer):
    """
    Validates payment initiation payload:
    - order_number: existing order to pay for
    - payment_method: COD, UPI, or online
    - amount: optional explicit amount check
    """
    order_number = serializers.CharField(
        required=True,
        error_messages={"required": "order_number is required."}
    )
    payment_method = serializers.ChoiceField(
        choices=Payment.PAYMENT_METHOD_CHOICES,
        default='online',
    )
    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal('0.01'),
    )

    def validate_order_number(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("order_number cannot be blank.")
        return val


class PaymentVerifySerializer(serializers.Serializer):
    """
    Validates server-side payment verification payload:
    - order_number: associated order (required)
    - razorpay_order_id: Razorpay order ID (required, non-empty)
    - razorpay_payment_id: Razorpay payment ID (required, non-empty)
    - razorpay_signature: HMAC-SHA256 signature generated by Razorpay (required, non-empty)
    - gateway_signature: alias for razorpay_signature
    - transaction_id: optional internal transaction reference
    - status: optional status indicator (ignored as proof of payment)
    - amount: optional amount validation against database order total
    """
    order_number = serializers.CharField(
        required=True,
        error_messages={"required": "order_number is required."}
    )
    razorpay_order_id = serializers.CharField(
        required=True,
        error_messages={"required": "razorpay_order_id is required for payment verification."}
    )
    razorpay_payment_id = serializers.CharField(
        required=True,
        error_messages={"required": "razorpay_payment_id is required for payment verification."}
    )
    razorpay_signature = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    gateway_signature = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    transaction_id = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    status = serializers.CharField(
        required=False,
        allow_blank=True,
    )
    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal('0.01'),
    )

    def validate_order_number(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("order_number cannot be blank.")
        return val

    def validate_razorpay_order_id(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("razorpay_order_id cannot be blank.")
        return val

    def validate_razorpay_payment_id(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("razorpay_payment_id cannot be blank.")
        return val

    def validate(self, attrs):
        sig = attrs.get('razorpay_signature') or attrs.get('gateway_signature')
        if not sig or not sig.strip():
            raise serializers.ValidationError({
                "razorpay_signature": "razorpay_signature is required for payment verification."
            })
        attrs['razorpay_signature'] = sig.strip()
        return attrs


class PaymentRefundSerializer(serializers.Serializer):
    """
    Administrative refund serializer requiring gateway refund confirmation:
    - order_number: order to refund
    - gateway_refund_id: verified refund identifier from external gateway
    - amount: optional refund amount (cannot exceed total)
    - reason: refund justification
    """
    order_number = serializers.CharField(
        required=True,
        error_messages={"required": "order_number is required."}
    )
    gateway_refund_id = serializers.CharField(
        required=True,
        error_messages={"required": "gateway_refund_id is required from the payment gateway."}
    )
    amount = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal('0.01'),
    )
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="Customer requested refund / order cancellation",
    )

    def validate_order_number(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("order_number cannot be blank.")
        return val

    def validate_gateway_refund_id(self, value):
        val = value.strip()
        if not val:
            raise serializers.ValidationError("gateway_refund_id cannot be blank.")
        return val


# ==============================================================================
# Delivery Management Serializers
# ==============================================================================

class DeliverySlotDetailSerializer(serializers.ModelSerializer):
    """
    Detailed serializer for delivery slot listing and real-time capacity tracking.
    """
    start_time = serializers.TimeField(format='%H:%M:%S')
    end_time = serializers.TimeField(format='%H:%M:%S')
    booked_orders = serializers.SerializerMethodField()
    available_capacity = serializers.SerializerMethodField()
    is_available = serializers.SerializerMethodField()
    is_full = serializers.SerializerMethodField()

    class Meta:
        model = DeliverySlot
        fields = [
            'id',
            'name',
            'start_time',
            'end_time',
            'delivery_date',
            'max_orders',
            'booked_orders',
            'available_capacity',
            'is_available',
            'is_full',
            'is_active',
        ]
        read_only_fields = fields

    def get_booked_orders(self, obj):
        return obj.orders.filter(
            order_status__in=['pending', 'confirmed', 'processing', 'packed', 'out_for_delivery']
        ).count()

    def get_available_capacity(self, obj):
        booked = self.get_booked_orders(obj)
        return max(0, obj.max_orders - booked)

    def get_is_available(self, obj):
        return obj.is_active and self.get_available_capacity(obj) > 0

    def get_is_full(self, obj):
        return self.get_available_capacity(obj) <= 0


class DeliveryPartnerSummarySerializer(serializers.ModelSerializer):
    """
    Serializer for delivery partner listing and partner metadata.
    """
    full_name = serializers.SerializerMethodField()
    phone_number = serializers.CharField(source='profile.phone_number', read_only=True)
    active_deliveries_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'first_name',
            'last_name',
            'full_name',
            'email',
            'phone_number',
            'is_active',
            'active_deliveries_count',
        ]
        read_only_fields = fields

    def get_full_name(self, obj):
        return f"{obj.first_name} {obj.last_name}".strip() or obj.username

    def get_active_deliveries_count(self, obj):
        return obj.assigned_deliveries.filter(
            order_status__in=['confirmed', 'processing', 'packed', 'out_for_delivery']
        ).count()


class AssignDeliveryPartnerSerializer(serializers.Serializer):
    """
    Serializer for administrative delivery partner assignment.
    Validates user existence, active status, and delivery_partner role.
    """
    delivery_partner_id = serializers.IntegerField(
        required=True,
        error_messages={"required": "delivery_partner_id is required."}
    )

    def validate_delivery_partner_id(self, value):
        try:
            user = User.objects.select_related('profile').get(pk=value)
        except User.DoesNotExist:
            raise serializers.ValidationError("Delivery partner user not found.")

        if not user.is_active:
            raise serializers.ValidationError("Cannot assign an inactive user as delivery partner.")

        if not hasattr(user, 'profile') or user.profile.role != 'delivery_partner':
            raise serializers.ValidationError("Selected user is not a registered delivery partner.")

        return value


class DeliveryStatusUpdateSerializer(serializers.Serializer):
    """
    Serializer for delivery status progression by partner or admin.
    Requires explicit cod_payment_collected boolean for Cash on Delivery orders.
    """
    order_status = serializers.ChoiceField(
        choices=['out_for_delivery', 'delivered'],
        required=True,
        error_messages={"required": "order_status is required."}
    )
    delivery_note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
    )
    cod_payment_collected = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Explicit confirmation by delivery partner or admin that COD payment was collected."
    )


class DeliveryOrderSummarySerializer(serializers.ModelSerializer):
    """
    Delivery partner assigned order representation with customer delivery address and payment details.
    """
    items_count = serializers.IntegerField(source='items.count', read_only=True)
    total_items = serializers.SerializerMethodField()
    order_status_display = serializers.CharField(source='get_order_status_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)
    payment_method = serializers.SerializerMethodField()
    delivery_slot_details = DeliverySlotSummarySerializer(source='delivery_slot', read_only=True)
    shipping_address = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            'id',
            'order_number',
            'order_status',
            'order_status_display',
            'payment_status',
            'payment_status_display',
            'payment_method',
            'subtotal',
            'delivery_charge',
            'total_amount',
            'shipping_address',
            'delivery_slot_details',
            'items_count',
            'total_items',
            'delivered_at',
            'customer_note',
            'created_at',
        ]
        read_only_fields = fields

    def get_total_items(self, obj):
        return sum(item.quantity for item in obj.items.all())

    def get_payment_method(self, obj):
        latest = obj.payments.order_by('-created_at').first()
        return latest.payment_method if latest else 'COD'

    def get_shipping_address(self, obj):
        return {
            'full_name': obj.shipping_full_name,
            'phone_number': obj.shipping_phone_number,
            'address_line_1': obj.shipping_address_line_1,
            'address_line_2': obj.shipping_address_line_2,
            'landmark': obj.shipping_landmark,
            'city': obj.shipping_city,
            'state': obj.shipping_state,
            'postal_code': obj.shipping_postal_code,
        }
