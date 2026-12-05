from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import flash, redirect, url_for
from flask_login import current_user

# India Standard Time (UTC+5:30). Vercel servers run in UTC, so we convert
# explicitly instead of relying on the server clock.
IST = timezone(timedelta(hours=5, minutes=30))


def now_ist():
    """Current IST time as a naive datetime (matches how booking times are stored)."""
    return datetime.now(IST).replace(tzinfo=None)


# =========================
# Role decorators
# =========================
def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please login as admin.", "danger")
            return redirect(url_for('admin.login'))
        if current_user.role != 'admin':
            flash("Unauthorized access.", "danger")
            return redirect(url_for('user.dashboard'))
        return view(*args, **kwargs)
    return wrapped


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please login to continue.", "danger")
            return redirect(url_for('user.login'))
        if current_user.role != 'user':
            flash("This page is only for normal users.", "danger")
            return redirect(url_for('admin.dashboard'))
        return view(*args, **kwargs)
    return wrapped


# =========================
# Safe form parsing (raise ValueError on bad input)
# =========================
def safe_int(value, default=0, min_value=None, max_value=None):
    if value is None or str(value).strip() == '':
        return default
    number = int(str(value).strip())
    if min_value is not None and number < min_value:
        raise ValueError("value too small")
    if max_value is not None and number > max_value:
        raise ValueError("value too large")
    return number


def safe_float(value, default=None, min_value=None, max_value=None):
    if value is None or str(value).strip() == '':
        return default
    number = float(str(value).strip())
    if min_value is not None and number < min_value:
        raise ValueError("value too small")
    if max_value is not None and number > max_value:
        raise ValueError("value too large")
    return number