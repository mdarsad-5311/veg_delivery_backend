"""
API Views for FreshVeg User Authentication, Profile Management, and Category Catalog.
"""

import os
from django.db import models
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.authtoken.models import Token
from .models import Category
from .permissions import IsAdminOrReadOnly
from .serializers import (
    UserRegistrationSerializer,
    UserLoginSerializer,
    UserProfileSerializer,
    UserSummarySerializer,
    ChangePasswordSerializer,
    CategorySerializer,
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

