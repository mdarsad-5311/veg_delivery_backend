"""
Django Admin Configuration for FreshVeg Core Models.
Step 11 - Django Admin Final Review and Management.
"""

from decimal import Decimal
from django.contrib import admin
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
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
    WebhookEvent,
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
    fields = ('product_name', 'product_price', 'quantity', 'unit', 'total_price', 'created_at')
    readonly_fields = ('product_name', 'product_price', 'quantity', 'unit', 'total_price', 'created_at')
    can_delete = False


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    fields = ('payment_method', 'transaction_id', 'amount', 'payment_status', 'payment_date', 'created_at')
    readonly_fields = ('payment_method', 'transaction_id', 'amount', 'payment_status', 'payment_date', 'created_at')
    can_delete = False


# ==============================================================================
# Model Admins
# ==============================================================================

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'phone_number', 'role', 'gender', 'is_verified', 'created_at')
    list_filter = ('role', 'is_verified', 'gender')
    search_fields = ('user__username', 'user__email', 'user__first_name', 'user__last_name', 'phone_number')
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'parent', 'product_count', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug', 'description')
    prepopulated_fields = {'slug': ('name',)}
    raw_id_fields = ('parent',)
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('name',)

    @admin.display(description="Active Products")
    def product_count(self, obj):
        return obj.products.filter(is_active=True).count()


@admin.register(DeliverySlot)
class DeliverySlotAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'delivery_date',
        'start_time',
        'end_time',
        'max_orders',
        'booked_orders_count',
        'available_capacity_count',
        'is_active',
    )
    list_filter = ('is_active', 'delivery_date')
    search_fields = ('name',)
    date_hierarchy = 'delivery_date'
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('delivery_date', 'start_time')

    @admin.display(description="Booked Orders")
    def booked_orders_count(self, obj):
        return obj.orders.filter(
            order_status__in=['pending', 'confirmed', 'processing', 'packed', 'out_for_delivery']
        ).count()

    @admin.display(description="Available Capacity")
    def available_capacity_count(self, obj):
        booked = self.booked_orders_count(obj)
        return max(0, obj.max_orders - booked)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'sku',
        'category',
        'price',
        'discount_price',
        'unit',
        'stock_quantity',
        'is_available',
        'is_active',
        'is_featured',
    )
    list_filter = ('is_available', 'is_active', 'is_featured', 'category')
    search_fields = ('name', 'sku', 'slug', 'description')
    prepopulated_fields = {'slug': ('name',)}
    raw_id_fields = ('category',)
    readonly_fields = ('created_at', 'updated_at')
    inlines = [ProductImageInline]
    ordering = ('-created_at',)
    actions = ['activate_products', 'deactivate_products', 'mark_as_featured']

    @admin.action(description="Activate selected products")
    def activate_products(self, request, queryset):
        for prod in queryset:
            prod.is_active = True
            prod.save()
        self.message_user(request, f"{queryset.count()} products activated successfully.")

    @admin.action(description="Deactivate selected products")
    def deactivate_products(self, request, queryset):
        for prod in queryset:
            prod.is_active = False
            prod.save()
        self.message_user(request, f"{queryset.count()} products deactivated successfully.")

    @admin.action(description="Mark selected products as featured")
    def mark_as_featured(self, request, queryset):
        queryset.update(is_featured=True)
        self.message_user(request, f"{queryset.count()} products marked as featured.")


@admin.register(ProductImage)
class ProductImageAdmin(admin.ModelAdmin):
    list_display = ('product', 'is_primary', 'display_order', 'alt_text', 'created_at')
    list_filter = ('is_primary',)
    search_fields = ('product__name', 'alt_text')
    raw_id_fields = ('product',)
    readonly_fields = ('created_at',)
    ordering = ('product', 'display_order')


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'user', 'phone_number', 'city', 'state', 'postal_code', 'address_type', 'is_default')
    list_filter = ('address_type', 'is_default', 'city', 'state')
    search_fields = ('full_name', 'phone_number', 'city', 'postal_code', 'user__username')
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('user', 'total_items_count', 'cart_subtotal', 'created_at', 'updated_at')
    search_fields = ('user__username', 'user__email')
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at')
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
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_number',
        'user',
        'total_amount',
        'order_status',
        'payment_status',
        'payment_method_display',
        'delivery_partner',
        'shipping_city',
        'delivered_at',
        'created_at',
    )
    list_filter = ('order_status', 'payment_status', 'created_at', 'shipping_city')
    search_fields = (
        'order_number',
        'user__username',
        'shipping_full_name',
        'shipping_phone_number',
        'delivery_partner__username',
        'delivery_partner__first_name',
        'delivery_partner__last_name',
    )
    raw_id_fields = ('user', 'address', 'delivery_slot', 'delivery_partner')
    inlines = [OrderItemInline, PaymentInline]
    date_hierarchy = 'created_at'
    readonly_fields = (
        'order_number',
        'user',
        'subtotal',
        'delivery_charge',
        'discount_amount',
        'total_amount',
        'shipping_full_name',
        'shipping_phone_number',
        'shipping_address_line_1',
        'shipping_address_line_2',
        'shipping_landmark',
        'shipping_city',
        'shipping_state',
        'shipping_postal_code',
        'delivered_at',
        'created_at',
        'updated_at',
    )
    ordering = ('-created_at',)
    actions = [
        'mark_as_confirmed',
        'mark_as_processing',
        'mark_as_packed',
        'mark_as_out_for_delivery',
        'mark_as_delivered',
        'record_cod_payment_collection',
        'cancel_selected_orders',
    ]

    @admin.display(description="Payment Method")
    def payment_method_display(self, obj):
        latest = obj.payments.order_by('-created_at').first()
        return latest.get_payment_method_display() if latest else 'COD'

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'delivery_partner':
            kwargs['queryset'] = User.objects.filter(
                profile__role='delivery_partner',
                is_active=True,
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.action(description="Mark selected orders as Confirmed")
    def mark_as_confirmed(self, request, queryset):
        count = 0
        for order in queryset:
            if order.order_status == 'pending':
                order.order_status = 'confirmed'
                order.save(update_fields=['order_status', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) marked as Confirmed.")

    @admin.action(description="Mark selected orders as Processing")
    def mark_as_processing(self, request, queryset):
        count = 0
        for order in queryset:
            if order.order_status in ['pending', 'confirmed']:
                order.order_status = 'processing'
                order.save(update_fields=['order_status', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) marked as Processing.")

    @admin.action(description="Mark selected orders as Packed")
    def mark_as_packed(self, request, queryset):
        count = 0
        for order in queryset:
            if order.order_status in ['confirmed', 'processing']:
                order.order_status = 'packed'
                order.save(update_fields=['order_status', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) marked as Packed.")

    @admin.action(description="Mark selected orders as Out for Delivery")
    def mark_as_out_for_delivery(self, request, queryset):
        count = 0
        for order in queryset:
            if order.order_status in ['confirmed', 'processing', 'packed']:
                order.order_status = 'out_for_delivery'
                order.save(update_fields=['order_status', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) marked as Out for Delivery.")

    @admin.action(description="Mark selected orders as Delivered (Record COD collection)")
    def mark_as_delivered(self, request, queryset):
        count = 0
        now = timezone.now()
        for order in queryset:
            if order.order_status not in ['delivered', 'cancelled']:
                order.order_status = 'delivered'
                order.delivered_at = now
                if order.payment_status == 'pending':
                    cod_payments = order.payments.filter(payment_method='COD', payment_status='pending')
                    if cod_payments.exists():
                        order.payment_status = 'paid'
                        cod_payments.update(
                            payment_status='successful',
                            payment_date=now,
                        )
                order.save(update_fields=['order_status', 'payment_status', 'delivered_at', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) marked as Delivered.")

    @admin.action(description="Record COD Payment Collection")
    def record_cod_payment_collection(self, request, queryset):
        count = 0
        now = timezone.now()
        for order in queryset:
            cod_payments = order.payments.filter(payment_method='COD', payment_status='pending')
            if cod_payments.exists():
                order.payment_status = 'paid'
                cod_payments.update(
                    payment_status='successful',
                    payment_date=now,
                )
                order.save(update_fields=['payment_status', 'updated_at'])
                count += 1
        self.message_user(request, f"COD payment recorded for {count} order(s).")

    @admin.action(description="Cancel selected orders (Restore stock)")
    def cancel_selected_orders(self, request, queryset):
        count = 0
        for order in queryset:
            if order.order_status in ['pending', 'confirmed']:
                with transaction.atomic():
                    order.order_status = 'cancelled'
                    order.save(update_fields=['order_status', 'updated_at'])
                    for item in order.items.select_related('product'):
                        if item.product:
                            item.product.stock_quantity += item.quantity
                            item.product.save(update_fields=['stock_quantity', 'updated_at'])
                count += 1
        self.message_user(request, f"{count} order(s) cancelled and stock restored.")

    def save_model(self, request, obj, form, change):
        if obj.order_status == 'delivered':
            if not obj.delivered_at:
                obj.delivered_at = timezone.now()
            if obj.pk and obj.payment_status == 'pending':
                cod_payments = obj.payments.filter(payment_method='COD', payment_status='pending')
                if cod_payments.exists():
                    obj.payment_status = 'paid'
                    cod_payments.update(
                        payment_status='successful',
                        payment_date=timezone.now(),
                    )
        super().save_model(request, obj, form, change)


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ('order', 'product_name', 'product_price', 'quantity', 'unit', 'total_price')
    search_fields = ('order__order_number', 'product_name')
    raw_id_fields = ('order', 'product')
    readonly_fields = ('product_name', 'product_price', 'quantity', 'unit', 'total_price', 'created_at')
    ordering = ('-id',)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        'order',
        'payment_method',
        'gateway_name',
        'amount',
        'payment_status',
        'gateway_order_id',
        'gateway_payment_id',
        'transaction_id',
        'payment_date',
        'created_at',
    )
    list_filter = ('payment_method', 'gateway_name', 'payment_status', 'created_at')
    search_fields = ('order__order_number', 'transaction_id', 'gateway_order_id', 'gateway_payment_id')
    raw_id_fields = ('order',)
    ordering = ('-created_at',)

    def get_readonly_fields(self, request, obj=None):
        # Prevent unsafe manual marking of online/UPI payments as successful
        if obj and obj.payment_method in ['online', 'UPI']:
            return [
                'order',
                'payment_method',
                'gateway_name',
                'gateway_order_id',
                'gateway_payment_id',
                'gateway_signature',
                'currency',
                'transaction_id',
                'amount',
                'payment_status',
                'payment_date',
                'created_at',
                'updated_at',
            ]
        return [
            'order',
            'amount',
            'transaction_id',
            'gateway_order_id',
            'gateway_payment_id',
            'payment_date',
            'created_at',
            'updated_at',
        ]


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ('event_id', 'gateway', 'event_type', 'processed', 'processed_at', 'created_at')
    list_filter = ('gateway', 'event_type', 'processed', 'created_at')
    search_fields = ('event_id', 'event_type')
    readonly_fields = ('event_id', 'gateway', 'event_type', 'payload', 'processed', 'processed_at', 'error_message', 'created_at')
    ordering = ('-created_at',)
