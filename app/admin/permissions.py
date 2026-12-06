from functools import wraps
from flask import abort
from flask_login import current_user
from models import AdminAccess

ROLE_LABELS = {
    "super_admin": "Super Admin",
    "manager": "Manager",
    "editor": "Editor",
    "marketing_admin": "Marketing Admin",
}
ROLE_PERMISSIONS = {
    "super_admin": {"dashboard", "crm", "portfolio", "marketing", "reports", "team", "settings", "business_settings", "notifications", "popups"},
    "manager": {"dashboard", "crm", "portfolio", "marketing", "reports", "notifications", "settings", "business_settings", "popups"},
    "editor": {"dashboard", "portfolio", "notifications", "settings", "popups"},
    "marketing_admin": {"dashboard", "marketing", "reports", "notifications", "settings", "popups"},
}


def current_role(user=None):
    user = user or current_user
    access = AdminAccess.query.filter_by(user_id=user.id).first()
    # Existing administrator accounts retain their former access until a role is explicitly assigned.
    return access.role if access else "super_admin"


def account_is_active(user=None):
    user = user or current_user
    access = AdminAccess.query.filter_by(user_id=user.id).first()
    return access.is_active if access else True


def role_required(permission):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated or not account_is_active(current_user):
                abort(403)
            role = current_role(current_user)
            if permission not in ROLE_PERMISSIONS.get(role, set()):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorate
