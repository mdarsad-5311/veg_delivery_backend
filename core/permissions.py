"""
Custom Authentication and Role-based Permissions for FreshVeg.
"""

from rest_framework import permissions


class IsCustomer(permissions.BasePermission):
    """
    Allows access only to authenticated users with the 'customer' role.
    """
    message = "Access restricted to customer accounts only."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and hasattr(request.user, 'profile')
            and request.user.profile.role == 'customer'
        )


class IsAdminUserRole(permissions.BasePermission):
    """
    Allows access only to staff or users with the 'admin' role.
    """
    message = "Access restricted to administrators only."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (
                request.user.is_staff
                or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
            )
        )


class IsDeliveryPartner(permissions.BasePermission):
    """
    Allows access only to authenticated users with the 'delivery_partner' role.
    """
    message = "Access restricted to delivery partners only."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and hasattr(request.user, 'profile')
            and request.user.profile.role == 'delivery_partner'
        )


class IsOwnerOrAdmin(permissions.BasePermission):
    """
    Object-level permission allowing users to edit only their own data or admins.
    """
    def has_object_permission(self, request, view, obj):
        if request.user.is_staff or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin'):
            return True
        if hasattr(obj, 'user'):
            return obj.user == request.user
        return obj == request.user


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Allows read-only access (GET, HEAD, OPTIONS) to any user,
    and restricts write access (POST, PUT, PATCH, DELETE) to staff or admins only.
    """
    message = "Only authorized admin users can modify this resource."

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(
            request.user
            and request.user.is_authenticated
            and (
                request.user.is_staff
                or (hasattr(request.user, 'profile') and request.user.profile.role == 'admin')
            )
        )

