"""
Product Catalog URL Routing for FreshVeg Core Application.
"""

from django.urls import path
from .views import ProductListCreateAPIView, ProductDetailAPIView, ProductStockUpdateAPIView

urlpatterns = [
    path('', ProductListCreateAPIView.as_view(), name='product-list-create'),
    path('<int:pk>/', ProductDetailAPIView.as_view(), name='product-detail'),
    path('<int:pk>/stock/', ProductStockUpdateAPIView.as_view(), name='product-stock-update'),
]
