"""
Database Models for FreshVeg Vegetable Delivery Backend.
Defines models for Users, Profiles, Categories, Products, Images,
Addresses, Cart, Orders, OrderItems, Payments, and DeliverySlots.
"""

import uuid
from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils.text import slugify


# ==============================================================================
# 1. User Profile Model
# ==============================================================================

class UserProfile(models.Model):
    """
    Extends the default Django User model with delivery-specific profile information.
    """
    ROLE_CHOICES = [
        ('customer', 'Customer'),
        ('admin', 'Admin'),
        ('delivery_partner', 'Delivery Partner'),
    ]

    GENDER_CHOICES = [
        ('male', 'Male'),
        ('female', 'Female'),
        ('other', 'Other'),
    ]

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile',
        help_text="One-to-one link to Django built-in auth user.",
    )
    phone_number = models.CharField(
        max_length=15,
        db_index=True,
        help_text="10-digit mobile number with optional country code.",
    )
    profile_image = models.ImageField(
        upload_to='profiles/',
        blank=True,
        null=True,
        help_text="User avatar or profile picture.",
    )
    date_of_birth = models.DateField(
        blank=True,
        null=True,
    )
    gender = models.CharField(
        max_length=10,
        choices=GENDER_CHOICES,
        blank=True,
        null=True,
    )
    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='customer',
        db_index=True,
    )
    is_verified = models.BooleanField(
        default=False,
        help_text="Designates whether the user's phone or email has been verified.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'User Profile'
        verbose_name_plural = 'User Profiles'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()})"


# ==============================================================================
# 2. Category Model
# ==============================================================================

class Category(models.Model):
    """
    Vegetable and fruit catalog category. Supports hierarchical subcategories.
    """
    name = models.CharField(max_length=150, unique=True)
    slug = models.SlugField(max_length=180, unique=True, blank=True, db_index=True)
    description = models.TextField(blank=True, null=True)
    image = models.ImageField(upload_to='categories/', blank=True, null=True)
    parent = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='subcategories',
        help_text="Optional parent category for subcategories.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Category'
        verbose_name_plural = 'Categories'
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug and self.name:
            base_slug = slugify(self.name)
            slug = base_slug
            counter = 1
            while Category.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        if self.parent:
            return f"{self.parent.name} -> {self.name}"
        return self.name


# ==============================================================================
# 3. Delivery Slot Model
# ==============================================================================

class DeliverySlot(models.Model):
    """
    Available delivery time slots for customer orders.
    """
    name = models.CharField(
        max_length=100,
        help_text="e.g. Morning Express (7:00 AM - 10:00 AM)",
    )
    start_time = models.TimeField()
    end_time = models.TimeField()
    delivery_date = models.DateField(
        null=True,
        blank=True,
        help_text="Specific date for the slot; leave blank if recurring daily slot.",
    )
    max_orders = models.PositiveIntegerField(
        default=50,
        validators=[MinValueValidator(1)],
        help_text="Maximum allowed orders for this delivery slot.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Delivery Slot'
        verbose_name_plural = 'Delivery Slots'
        ordering = ['delivery_date', 'start_time']

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError({'end_time': "Slot end time must be later than start time."})

    def __str__(self):
        date_str = f" on {self.delivery_date}" if self.delivery_date else ""
        return f"{self.name} ({self.start_time.strftime('%I:%M %p')} - {self.end_time.strftime('%I:%M %p')}){date_str}"


# ==============================================================================
# 4. Product Model
# ==============================================================================

class Product(models.Model):
    """
    Fresh farm product listing with pricing, inventory and unit details.
    """
    UNIT_CHOICES = [
        ('kg', 'kg'),
        ('gram', 'gram'),
        ('piece', 'piece'),
        ('bunch', 'bunch'),
        ('dozen', 'dozen'),
    ]

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='products',
    )
    name = models.CharField(max_length=200, db_index=True)
    slug = models.SlugField(max_length=220, unique=True, blank=True, db_index=True)
    sku = models.CharField(
        max_length=60,
        unique=True,
        blank=True,
        db_index=True,
        help_text="Stock Keeping Unit / unique product code.",
    )
    description = models.TextField(blank=True, default='')
    image = models.ImageField(upload_to='products/', blank=True, null=True)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Regular price in INR (₹).",
    )
    discount_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text="Discounted promotional price if applicable.",
    )
    unit = models.CharField(
        max_length=20,
        default='kg',
        help_text="Packaging unit (e.g. kg, gram, piece, bunch, dozen).",
    )
    stock_quantity = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Available stock quantity in units.",
    )
    is_available = models.BooleanField(default=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Product'
        verbose_name_plural = 'Products'
        ordering = ['-created_at']

    @property
    def effective_price(self):
        """Returns the active selling price considering discounts."""
        if self.discount_price is not None and self.discount_price > Decimal('0.00') and self.discount_price < self.price:
            return self.discount_price
        return self.price

    @property
    def final_price(self):
        """Alias for effective selling price."""
        return self.effective_price

    @property
    def in_stock(self):
        return self.is_available and self.stock_quantity > 0

    def clean(self):
        super().clean()
        if self.price is not None and self.price < Decimal('0.00'):
            raise ValidationError({'price': "Price cannot be negative."})
        if self.stock_quantity is not None and self.stock_quantity < 0:
            raise ValidationError({'stock_quantity': "Stock quantity cannot be negative."})
        if self.discount_price is not None:
            if self.discount_price < Decimal('0.00'):
                raise ValidationError({'discount_price': "Discount price cannot be negative."})
            if self.price is not None and self.discount_price >= self.price:
                raise ValidationError({'discount_price': "Discount price must be strictly less than the regular price."})

    def save(self, *args, **kwargs):
        if not self.slug and self.name:
            base_slug = slugify(self.name)
            slug = base_slug
            counter = 1
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug

        if not self.sku:
            prefix = slugify(self.name)[:8].upper().replace('-', '') or 'PROD'
            unique_suffix = uuid.uuid4().hex[:6].upper()
            self.sku = f"VEG-{prefix}-{unique_suffix}"

        # Stock and availability auto-synchronization
        # Inactive products or zero-stock products must never be available.
        # Products become available on replenishment only if is_active is True.
        if not self.is_active or self.stock_quantity <= 0:
            self.is_available = False
        else:
            self.is_available = True

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.unit}) - ₹{self.price}"


# ==============================================================================
# 5. Product Image Model
# ==============================================================================

class ProductImage(models.Model):
    """
    Multiple high-resolution images for each product.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='products/')
    alt_text = models.CharField(max_length=200, blank=True)
    is_primary = models.BooleanField(
        default=False,
        help_text="Main thumbnail image for cards and listings.",
    )
    display_order = models.PositiveSmallIntegerField(
        default=0,
        help_text="Sort order for gallery display.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Product Image'
        verbose_name_plural = 'Product Images'
        ordering = ['display_order', 'id']

    def __str__(self):
        return f"Image for {self.product.name} ({'Primary' if self.is_primary else f'Order {self.display_order}'})"


# ==============================================================================
# 6. Delivery Address Model
# ==============================================================================

class Address(models.Model):
    """
    Customer saved delivery addresses.
    """
    ADDRESS_TYPE_CHOICES = [
        ('home', 'Home'),
        ('office', 'Office'),
        ('other', 'Other'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='addresses',
    )
    full_name = models.CharField(max_length=150)
    phone_number = models.CharField(max_length=15)
    address_line_1 = models.CharField(
        max_length=255,
        help_text="Flat, House no., Building, Company, Apartment",
    )
    address_line_2 = models.CharField(
        max_length=255,
        blank=True,
        help_text="Area, Street, Sector, Village",
    )
    landmark = models.CharField(max_length=150, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    address_type = models.CharField(
        max_length=20,
        choices=ADDRESS_TYPE_CHOICES,
        default='home',
    )
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Address'
        verbose_name_plural = 'Addresses'
        ordering = ['-is_default', '-created_at']

    def save(self, *args, **kwargs):
        # If this address is set as default, unset existing defaults for this user
        if self.is_default:
            Address.objects.filter(user=self.user, is_default=True).exclude(pk=self.pk).update(is_default=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.full_name} ({self.get_address_type_display()} - {self.city})"


# ==============================================================================
# 7. Cart Model
# ==============================================================================

class Cart(models.Model):
    """
    Shopping cart for a registered user.
    """
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='cart',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cart'
        verbose_name_plural = 'Carts'

    @property
    def total_items(self):
        return sum(item.quantity for item in self.items.all())

    @property
    def subtotal(self):
        return sum((item.item_total for item in self.items.all()), Decimal('0.00'))

    @property
    def delivery_charge(self):
        return Decimal('0.00')

    @property
    def discount(self):
        return Decimal('0.00')

    @property
    def final_total(self):
        return max(Decimal('0.00'), self.subtotal + self.delivery_charge - self.discount)

    def __str__(self):
        return f"Cart of {self.user.username}"


# ==============================================================================
# 8. Cart Item Model
# ==============================================================================

class CartItem(models.Model):
    """
    Individual product line item inside customer's cart.
    """
    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name='items',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='cart_items',
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cart Item'
        verbose_name_plural = 'Cart Items'
        constraints = [
            models.UniqueConstraint(
                fields=['cart', 'product'],
                name='unique_cart_product',
            )
        ]
        ordering = ['created_at']

    @property
    def item_total(self):
        return self.quantity * self.product.effective_price

    def __str__(self):
        return f"{self.quantity}x {self.product.name} in {self.cart.user.username}'s Cart"


# ==============================================================================
# 9. Order Model
# ==============================================================================

class Order(models.Model):
    """
    Customer vegetable delivery order with historical snapshots and status tracking.
    """
    ORDER_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('processing', 'Processing'),
        ('packed', 'Packed'),
        ('out_for_delivery', 'Out for Delivery'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='orders',
    )
    order_number = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        help_text="Unique customer-facing order identifier (e.g. FV-20261125-ABCD).",
    )
    # Relation to current address (nullable in case address record is deleted or modified)
    address = models.ForeignKey(
        Address,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )
    delivery_slot = models.ForeignKey(
        DeliverySlot,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )

    # Immutable address snapshot preserved at the moment the order is placed
    shipping_full_name = models.CharField(max_length=150)
    shipping_phone_number = models.CharField(max_length=15)
    shipping_address_line_1 = models.CharField(max_length=255)
    shipping_address_line_2 = models.CharField(max_length=255, blank=True)
    shipping_landmark = models.CharField(max_length=150, blank=True)
    shipping_city = models.CharField(max_length=100)
    shipping_state = models.CharField(max_length=100)
    shipping_postal_code = models.CharField(max_length=20)

    # Financial snapshots
    subtotal = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    delivery_charge = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )

    # Status tracking
    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default='pending',
        db_index=True,
    )
    order_status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS_CHOICES,
        default='pending',
        db_index=True,
    )
    delivery_partner = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_deliveries',
        help_text="Assigned delivery personnel for this order.",
    )
    delivered_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when the order was delivered.",
    )
    customer_note = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Order'
        verbose_name_plural = 'Orders'
        ordering = ['-created_at']

    def __str__(self):
        return f"Order #{self.order_number} ({self.get_order_status_display()}) - ₹{self.total_amount}"


# ==============================================================================
# 10. Order Item Model
# ==============================================================================

class OrderItem(models.Model):
    """
    Immutable line item snapshot of an ordered vegetable/fruit.
    """
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='items',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='order_items',
        help_text="Product reference; preserved null if product is archived or deleted.",
    )
    # Historical snapshots
    product_name = models.CharField(max_length=200)
    product_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )
    unit = models.CharField(max_length=20)
    total_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Order Item'
        verbose_name_plural = 'Order Items'
        ordering = ['id']

    def __str__(self):
        return f"{self.quantity}x {self.product_name} ({self.unit}) in Order #{self.order.order_number}"


# ==============================================================================
# 11. Payment Model
# ==============================================================================

class Payment(models.Model):
    """
    Payment transaction record for an order. Supports multiple attempts.
    """
    PAYMENT_METHOD_CHOICES = [
        ('COD', 'Cash on Delivery'),
        ('UPI', 'UPI / QR Code'),
        ('online', 'Online Payment (Card / NetBanking)'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('successful', 'Successful'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHOD_CHOICES,
        default='COD',
    )
    transaction_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        help_text="External payment gateway reference or transaction ID.",
    )
    gateway_name = models.CharField(
        max_length=50,
        default='COD',
        blank=True,
        help_text="Payment gateway provider name (e.g. razorpay, COD).",
    )
    gateway_order_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        db_index=True,
        help_text="External payment gateway order identifier (e.g. order_xxxx).",
    )
    gateway_payment_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        db_index=True,
        help_text="External payment gateway payment/capture identifier (e.g. pay_xxxx).",
    )
    gateway_signature = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        help_text="Payment verification signature from gateway.",
    )
    currency = models.CharField(
        max_length=10,
        default='INR',
        help_text="ISO 4217 Currency code.",
    )
    gateway_response = models.JSONField(
        default=dict,
        blank=True,
        help_text="Raw or structured gateway metadata for auditing.",
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default='pending',
        db_index=True,
    )
    payment_date = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Payment'
        verbose_name_plural = 'Payments'
        ordering = ['-created_at']

    def __str__(self):
        return f"Payment #{self.id} for Order #{self.order.order_number} ({self.payment_method}) - {self.get_payment_status_display()}"


# ==============================================================================
# 12. Webhook Event Model
# ==============================================================================

class WebhookEvent(models.Model):
    """
    Persistent, cluster-safe audit and deduplication log for payment gateway webhooks.
    """
    event_id = models.CharField(
        max_length=150,
        unique=True,
        db_index=True,
        help_text="Unique event identifier from payment gateway.",
    )
    gateway = models.CharField(max_length=50, default='razorpay')
    event_type = models.CharField(max_length=100)
    payload = models.JSONField(default=dict)
    processed = models.BooleanField(default=False)
    processed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Webhook Event'
        verbose_name_plural = 'Webhook Events'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.gateway} Event {self.event_id} ({self.event_type}) - {'Processed' if self.processed else 'Pending'}"
