"""
URL configuration for FreshVeg Order Management API (Step 8).
"""

from django.urls import path
from .views import (
    OrderCheckoutAPIView,
    OrderListAPIView,
    OrderDetailAPIView,
    OrderCancelAPIView,
    AdminOrderStatusUpdateAPIView,
    OrderPaymentStatusAPIView,
    OrderAssignDeliveryAPIView,
    OrderDeliveryStatusAPIView,
)

urlpatterns = [
    path('checkout/', OrderCheckoutAPIView.as_view(), name='order-checkout'),
    path('', OrderListAPIView.as_view(), name='order-list'),
    path('<str:order_number>/', OrderDetailAPIView.as_view(), name='order-detail'),
    path('<str:order_number>/cancel/', OrderCancelAPIView.as_view(), name='order-cancel'),
    path('<str:order_number>/status/', AdminOrderStatusUpdateAPIView.as_view(), name='order-status-update'),
    path('<str:order_number>/payment-status/', OrderPaymentStatusAPIView.as_view(), name='order-payment-status'),
    path('<str:order_number>/assign-delivery/', OrderAssignDeliveryAPIView.as_view(), name='order-assign-delivery'),
    path('<str:order_number>/delivery-status/', OrderDeliveryStatusAPIView.as_view(), name='order-delivery-status'),
]
