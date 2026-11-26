"""
URL configuration for FreshVeg Cart API (Step 7).
"""

from django.urls import path
from .views import (
    CartView,
    AddToCartView,
    UpdateCartItemView,
    RemoveCartItemView,
    ClearCartView,
)

urlpatterns = [
    path('', CartView.as_view(), name='cart-detail'),
    path('add/', AddToCartView.as_view(), name='cart-add'),
    path('update/', UpdateCartItemView.as_view(), name='cart-update'),
    path('update/<int:item_id>/', UpdateCartItemView.as_view(), name='cart-update-detail'),
    path('remove/<int:item_id>/', RemoveCartItemView.as_view(), name='cart-remove'),
    path('remove/', RemoveCartItemView.as_view(), name='cart-remove-body'),
    path('clear/', ClearCartView.as_view(), name='cart-clear'),
]
