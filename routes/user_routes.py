import os
import re
import cloudinary
import cloudinary.uploader
from datetime import datetime, time, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app
from flask_login import current_user, login_user, logout_user, login_required
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import db, User, Station, Slot, Branch, Booking, Feedback
from services import booking_service
from utils.helpers import user_required, now_ist

cloudinary.config(
    cloud_name=os.environ.get('CLOUDINARY_CLOUD_NAME'),
    api_key=os.environ.get('CLOUDINARY_API_KEY'),
    api_secret=os.environ.get('CLOUDINARY_API_SECRET'),
    secure=True
)
user_bp = Blueprint('user', __name__, url_prefix='/user')


# =========================
# USER ROLE PROTECTION
# =========================

@user_bp.before_request
def protect_user_routes():

    # Public routes
    if request.endpoint in (
        'user.register',
        'user.login'
    ):
        return None

    # Authentication check
    if not current_user.is_authenticated:
        flash('Please login to continue.', 'warning')
        return redirect(url_for('login'))

    # Role check
    if current_user.role != 'user':
        flash('User access only.', 'danger')
        return redirect(url_for('admin.dashboard'))

    return None


EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB


def availability_map():
    """{(branch_id, '2W'/'4W'): available_count} in ONE query (instead of 2 queries per branch)."""
    rows = db.session.query(Slot.branch_id, Slot.type, func.count(Slot.id)) \
        .filter(Slot.status == 'Available', Slot.parent_slot_id.is_(None)) \
        .group_by(Slot.branch_id, Slot.type).all()
    return {(branch_id, slot_type): count for branch_id, slot_type, count in rows}


# =========================
# AUTHENTICATION
# =========================
@user_bp.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        email = (request.form.get('email') or '').strip().lower()
        vehicle_no = (request.form.get('vehicle_no') or '').strip().upper()
        password = request.form.get('password') or ''

        if not username or not email or not vehicle_no or not password:
            flash("All fields (Username, Email, Vehicle Number, Password) are mandatory!", "danger")
            return redirect(url_for('user.register'))

        if not 3 <= len(username) <= 50:
            flash("Username must be 3 to 50 characters.", "danger")
            return redirect(url_for('user.register'))

        if not EMAIL_RE.match(email):
            flash("Please enter a valid email address.", "danger")
            return redirect(url_for('user.register'))

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")
            return redirect(url_for('user.register'))

        if User.query.filter(func.lower(User.email) == email).first():
            flash("Email already registered!", "danger")
            return redirect(url_for('user.register'))

        if User.query.filter_by(username=username).first():
            flash("Username already taken!", "danger")
            return redirect(url_for('user.register'))

        new_user = User(username=username, email=email, vehicle_no=vehicle_no)
        new_user.set_password(password)
        db.session.add(new_user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Username or email already exists.", "danger")
            return redirect(url_for('user.register'))
        flash("Registration successful! Please login.", "success")
        return redirect(url_for('user.login'))

    return render_template('auth/register.html')


@user_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        password = request.form.get('password') or ''
        user = User.query.filter(func.lower(User.email) == email).first()

        if user and user.check_password(password) and user.role == 'user':
            login_user(user)
            return redirect(url_for('user.dashboard'))
        else:
            flash("Invalid credentials or access denied.", "danger")
            return redirect(url_for('login'))

    return redirect(url_for('login'))  # Unified login page handles both roles


# =========================
# DASHBOARD & MODULES
# =========================
@user_bp.route('/dashboard')
@user_required
def dashboard():
    booking_service.expire_finished_bookings()
    total_bookings = Booking.query.filter_by(user_id=current_user.id).count()
    active_bookings = Booking.query.filter(
        Booking.user_id == current_user.id,
        Booking.status.in_(booking_service.ACTIVE_STATUSES)
    ).count()
    return render_template('user/dashboard.html', total_bookings=total_bookings, active_bookings=active_bookings)


@user_bp.route('/booking', methods=['GET', 'POST'])
@user_required
def booking():
    booking_service.expire_finished_bookings()

    selected_vehicle = request.args.get('vehicle_type')
    selected_branch_id = request.args.get('branch_id', '').strip()
    selected_branch = None
    available_slots = []

    branches = Branch.query.order_by(Branch.name).all()
    counts = availability_map()
    branch_summaries = []
    for branch in branches:
        available_2w = counts.get((branch.id, '2W'), 0)
        available_4w = counts.get((branch.id, '4W'), 0)
        branch_summaries.append({
            'branch': branch,
            'available_2w': available_2w,
            'available_4w': available_4w,
            'total_available': available_2w + available_4w
        })

    if request.method == 'POST':
        selected_branch_id = request.form.get('branch_id', '').strip()
        selected_vehicle = request.form.get('vehicle_type')
        date_str = request.form.get('booking_date')
        time_str = request.form.get('booking_time')

        if not selected_branch_id:
            flash('Please select a branch before booking.', 'danger')
            return redirect(url_for('user.booking'))

        try:
            selected_branch = Branch.query.get(int(selected_branch_id))
        except (ValueError, TypeError):
            selected_branch = None

        if not selected_branch:
            flash('Selected branch not found.', 'danger')
            return redirect(url_for('user.booking'))

        if not selected_vehicle:
            flash('Please choose a vehicle type.', 'danger')
            return redirect(url_for('user.booking', branch_id=selected_branch.id))

        if not date_str or not time_str:
            flash('Please choose booking date and time.', 'danger')
            return redirect(url_for('user.booking', branch_id=selected_branch.id))

        try:
            scheduled_start = datetime.fromisoformat(f"{date_str}T{time_str}")
        except ValueError:
            flash('Please enter a valid date and time.', 'danger')
            return redirect(url_for('user.booking', branch_id=selected_branch.id))

        new_booking, error = booking_service.create_booking(
            current_user, selected_branch, selected_vehicle, scheduled_start
        )
        if error:
            flash(error, 'danger')
            return redirect(url_for('user.booking', branch_id=selected_branch.id))

        flash(f'Booking confirmed successfully! Reference: {new_booking.booking_reference}', 'success')
        return redirect(url_for('user.history'))

    if selected_branch_id:
        try:
            selected_branch = Branch.query.get(int(selected_branch_id))
        except ValueError:
            selected_branch = None

    available_2w = 0
    available_4w = 0
    if selected_branch:
        available_2w = counts.get((selected_branch.id, '2W'), 0)
        available_4w = counts.get((selected_branch.id, '4W'), 0)

    now = now_ist()
    return render_template('user/booking.html',
                           branches=branches,
                           branch_summaries=branch_summaries,
                           slots=available_slots,
                           selected_vehicle=selected_vehicle,
                           selected_branch=selected_branch,
                           selected_branch_id=selected_branch_id,
                           available_2w=available_2w,
                           available_4w=available_4w,
                           total_available=available_2w + available_4w,
                           today=now.date().isoformat(),
                           max_date=(now + timedelta(hours=booking_service.MAX_ADVANCE_HOURS)).date().isoformat())


@user_bp.route('/cancel/<int:booking_id>', methods=['POST'])
@user_required
def cancel_booking(booking_id):
    booking_obj = Booking.query.filter_by(id=booking_id, user_id=current_user.id).first_or_404()
    error = booking_service.cancel_booking(booking_obj)
    if error:
        flash(error, 'danger')
    else:
        flash('Booking cancelled.', 'success')
    return redirect(url_for('user.history'))


def _filtered_bookings():
    """Shared by history() and history_data() so both always return the same result."""
    status_filter = request.args.get('status', 'All')
    station_filter = request.args.get('station', '').strip()
    date_from = request.args.get('date_from', '').strip()
    date_to = request.args.get('date_to', '').strip()

    query = Booking.query.filter_by(user_id=current_user.id).order_by(Booking.booking_time.desc())
    if status_filter != 'All':
        query = query.filter_by(status=status_filter)
    if station_filter:
        query = query.join(Station).filter(Station.name.ilike(f'%{station_filter}%'))
    if date_from:
        try:
            query = query.filter(Booking.scheduled_start >= datetime.fromisoformat(date_from))
        except ValueError:
            pass
    if date_to:
        try:
            to_dt = datetime.fromisoformat(date_to)
            query = query.filter(Booking.scheduled_start <= datetime.combine(to_dt, time.max))
        except ValueError:
            pass
    return query.all(), status_filter, station_filter, date_from, date_to


@user_bp.route('/history')
@user_required
def history():
    booking_service.expire_finished_bookings()
    bookings, status_filter, station_filter, date_from, date_to = _filtered_bookings()
    return render_template(
        'user/history.html',
        bookings=bookings,
        status_filter=status_filter,
        station_filter=station_filter,
        date_from=date_from,
        date_to=date_to
    )


@user_bp.route('/history/data')
@user_required
def history_data():
    booking_service.expire_finished_bookings()
    bookings, *_ = _filtered_bookings()
    return jsonify(
        total_count=len(bookings),
        bookings=[{
            'id': b.id,
            'can_cancel': b.status == 'Booked',
            'booking_reference': b.booking_reference,
            'station': b.slot.branch_name if b.slot else b.station.name,
            'vehicle_type': b.vehicle_type,
            'scheduled_start': b.scheduled_start.strftime('%b %d, %Y %H:%M') if b.scheduled_start else b.booking_time.strftime('%b %d, %Y'),
            'scheduled_end': b.scheduled_end.strftime('%H:%M') if b.scheduled_end else '',
            'total_cost': b.total_cost or 0,
            'status': b.status
        } for b in bookings]
    )


@user_bp.route('/feedback', methods=['GET', 'POST'])
@user_required
def feedback():
    if request.method == 'POST':
        station_id = request.form.get('station_id')
        rating = request.form.get('rating')
        comment = (request.form.get('comment') or '').strip()[:500]

        if not station_id or not rating:
            flash("Please select a station and a star rating.", "danger")
            return redirect(url_for('user.feedback'))

        try:
            station_id_int = int(station_id)
            rating_int = int(rating)
        except ValueError:
            flash("Invalid station or rating.", "danger")
            return redirect(url_for('user.feedback'))

        if not 1 <= rating_int <= 5:
            flash("Rating must be between 1 and 5.", "danger")
            return redirect(url_for('user.feedback'))

        station = Station.query.get(station_id_int)
        if not station:
            flash("Station not found.", "danger")
            return redirect(url_for('user.feedback'))

        # Only users who actually charged at this station can review it.
        used_station = Booking.query.filter_by(
            user_id=current_user.id, station_id=station.id, status='Completed'
        ).first()
        if not used_station:
            flash("You can review a station only after completing a booking there.", "danger")
            return redirect(url_for('user.feedback'))

        db.session.add(Feedback(
            user_id=current_user.id,
            station_id=station.id,
            rating=rating_int,
            comment=comment
        ))
        db.session.commit()
        flash("Review submitted! Thank you.", "success")
        return redirect(url_for('user.feedback'))

    stations = Station.query.all()
    my_feedbacks = Feedback.query.filter_by(user_id=current_user.id) \
                                 .order_by(Feedback.timestamp.desc()).all()
    return render_template('user/feedback.html', stations=stations, my_feedbacks=my_feedbacks)


# =========================
# PROFILE (INSTAGRAM STYLE)
# =========================
@user_bp.route('/profile', methods=['GET', 'POST'])
@user_required
def profile():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        bio = (request.form.get('bio') or '').strip()[:300]

        if not 3 <= len(username) <= 50:
            flash("Username must be 3 to 50 characters.", "danger")
            return redirect(url_for('user.profile'))

        if User.query.filter(User.username == username, User.id != current_user.id).first():
            flash("Username already taken!", "danger")
            return redirect(url_for('user.profile'))

        new_pic_url = None
        file = request.files.get('profile_pic')
        if file and file.filename:
            extension = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
            if extension not in ALLOWED_IMAGE_EXTENSIONS:
                flash("Only PNG, JPG, GIF or WEBP images are allowed.", "danger")
                return redirect(url_for('user.profile'))

            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(0)
            if size > MAX_IMAGE_BYTES:
                flash("Profile picture must be smaller than 2 MB.", "danger")
                return redirect(url_for('user.profile'))

            try:
                upload_result = cloudinary.uploader.upload(
                    file,
                    folder="ev_charge/profile_pics",
                    public_id=f"user_{current_user.id}",
                    overwrite=True,
                    resource_type="image"
                )
                new_pic_url = upload_result['secure_url']
            except Exception:
                # Log the real error on the server, show a safe message to the user
                current_app.logger.exception("Cloudinary upload failed")
                flash("Profile picture upload failed. Please try again.", "danger")

        current_user.username = username
        current_user.bio = bio
        if new_pic_url:
            current_user.profile_pic = new_pic_url

        try:
            db.session.commit()
            flash("Profile updated!", "success")
        except IntegrityError:
            db.session.rollback()
            flash("Username already taken!", "danger")
        return redirect(url_for('user.profile'))

    return render_template('user/profile.html')


# =========================
# TRACK LOCATION (SIMULATED)
# =========================
@user_bp.route('/track')
@user_required
def track():
    booking_service.expire_finished_bookings()
    branches = Branch.query.all()
    counts = availability_map()
    branch_totals = {}
    for branch in branches:
        available_2w = counts.get((branch.id, '2W'), 0)
        available_4w = counts.get((branch.id, '4W'), 0)
        branch_totals[branch.id] = {
            '2w': available_2w,
            '4w': available_4w,
            'total': available_2w + available_4w
        }

    return render_template('user/track.html', branches=branches, branch_totals=branch_totals)


@user_bp.route('/logout')
@login_required
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for('home'))