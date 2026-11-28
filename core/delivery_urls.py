"""
URL configuration for FreshVeg Delivery Management API (Step 10).
"""

from django.urls import path
from .views import (
    DeliverySlotListAPIView,
    DeliveryPartnerListAPIView,
    DeliveryMyOrdersAPIView,
)

urlpatterns = [
    path('slots/', DeliverySlotListAPIView.as_view(), name='delivery-slots-list'),
    path('partners/', DeliveryPartnerListAPIView.as_view(), name='delivery-partners-list'),
    path('my-orders/', DeliveryMyOrdersAPIView.as_view(), name='delivery-my-orders'),
]
