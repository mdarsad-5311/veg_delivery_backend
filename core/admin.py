"""
Django Admin Configuration for FreshVeg Core Models.
"""

from django.contrib import admin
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


# ==============================================================================
# Inlines
# ==============================================================================

class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    fields = ('image', 'alt_text', 'is_primary', 'display_order')


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    raw_id_fields = ('product',)
    fields = ('product', 'quantity', 'created_at')
    readonly_fields = ('created_at',)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    raw_id_fields = ('product',)
    readonly_fields = ('product_name', 'product_price', 'quantity', 'unit', 'total_price', 'created_at')
    can_delete = False


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    readonly_fields = ('payment_method', 'transaction_id', 'amount', 'payment_status', 'payment_date', 'created_at')
    can_delete = False


# ==============================================================================
# Model Admins
# ==============================================================================

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'phone_number', 'role', 'gender', 'is_verified', 'created_at')
    list_filter = ('role', 'is_verified', 'gender')
    search_fields = ('user__username', 'user__email', 'phone_number')
    raw_id_fields = ('user',)
    ordering = ('-created_at',)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'parent', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug', 'description')
    prepopulated_fields = {'slug': ('name',)}
    raw_id_fields = ('parent',)
    ordering = ('name',)


@admin.register(DeliverySlot)
class DeliverySlotAdmin(admin.ModelAdmin):
    list_display = ('name', 'start_time', 'end_time', 'delivery_date', 'max_orders', 'is_active')
    list_filter = ('is_active', 'delivery_date')
    search_fields = ('name',)
    ordering = ('delivery_date', 'start_time')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'sku', 'category', 'price', 'discount_price', 'unit', 'stock_quantity', 'is_available', 'is_active', 'is_featured')
    list_filter = ('is_available', 'is_active', 'is_featured', 'category')
    search_fields = ('name', 'sku', 'slug', 'description')
    prepopulated_fields = {'slug': ('name',)}
    raw_id_fields = ('category',)
    inlines = [ProductImageInline]
    ordering = ('-created_at',)


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = ('product', 'is_primary', 'display_order', 'alt_text', 'created_at')
    list_filter = ('is_primary',)
    search_fields = ('product__name', 'alt_text')
    raw_id_fields = ('product',)
    ordering = ('product', 'display_order')


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'user', 'phone_number', 'city', 'state', 'address_type', 'is_default')
    list_filter = ('address_type', 'is_default', 'city', 'state')
    search_fields = ('full_name', 'phone_number', 'city', 'postal_code', 'user__username')
    raw_id_fields = ('user',)
    ordering = ('-created_at',)


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('user', 'total_items_count', 'cart_subtotal', 'created_at', 'updated_at')
    search_fields = ('user__username', 'user__email')
    raw_id_fields = ('user',)
    inlines = [CartItemInline]
    ordering = ('-updated_at',)

    @admin.display(description="Total Items")
    def total_items_count(self, obj):
        return obj.total_items

    @admin.display(description="Subtotal (₹)")
    def cart_subtotal(self, obj):
        return f"₹{obj.subtotal:.2f}"


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ('cart', 'product', 'quantity', 'created_at')
    search_fields = ('cart__user__username', 'product__name')
    raw_id_fields = ('cart', 'product')
    ordering = ('-created_at',)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('order_number', 'user', 'total_amount', 'order_status', 'payment_status', 'shipping_city', 'created_at')
    list_filter = ('order_status', 'payment_status', 'created_at', 'shipping_city')
    search_fields = ('order_number', 'user__username', 'shipping_full_name', 'shipping_phone_number')
    raw_id_fields = ('user', 'address', 'delivery_slot')
    inlines = [OrderItemInline, PaymentInline]
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ('order', 'product_name', 'product_price', 'quantity', 'unit', 'total_price')
    search_fields = ('order__order_number', 'product_name')
    raw_id_fields = ('order', 'product')
    ordering = ('-id',)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('order', 'payment_method', 'amount', 'payment_status', 'transaction_id', 'created_at')
    list_filter = ('payment_method', 'payment_status', 'created_at')
    search_fields = ('order__order_number', 'transaction_id')
    raw_id_fields = ('order',)
    ordering = ('-created_at',)
