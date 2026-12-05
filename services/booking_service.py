from datetime import time, timedelta

from models import db, Slot, Booking
from utils.helpers import now_ist

# Users can only book within this many hours from now. Because a slot is
# "held" from the moment it is booked, this stops someone blocking a slot
# for next week.
MAX_ADVANCE_HOURS = 24
BOOKING_DURATION_HOURS = 1
ACTIVE_STATUSES = ('Booked', 'Confirmed')


def expire_finished_bookings():
    """
    Lazy clean-up (Vercel has no background worker): any active booking whose
    end time has passed is closed and its slot is freed.
      Confirmed -> Completed   (admin confirmed the user arrived)
      Booked    -> Cancelled   (no-show, never confirmed)
    """
    try:
        now = now_ist()
        stale = Booking.query.filter(
            Booking.status.in_(ACTIVE_STATUSES),
            Booking.scheduled_end.isnot(None),
            Booking.scheduled_end < now
        ).all()
        if not stale:
            return 0

        for booking in stale:
            new_status = 'Completed' if booking.status == 'Confirmed' else 'Cancelled'
            booking.status = new_status
            parent = booking.slot
            if parent:
                parent.status = 'Available'
                child = Slot.query.filter_by(parent_slot_id=parent.id, status='Booked') \
                                  .order_by(Slot.id.desc()).first()
                if child:
                    child.status = new_status
        db.session.commit()
        return len(stale)
    except Exception:
        db.session.rollback()
        return 0


def validate_schedule(branch, scheduled_start):
    """Returns an error message, or None if the time is acceptable."""
    now = now_ist()
    scheduled_end = scheduled_start + timedelta(hours=BOOKING_DURATION_HOURS)

    if scheduled_start < now - timedelta(minutes=5):
        return "Booking time cannot be in the past."
    if scheduled_start > now + timedelta(hours=MAX_ADVANCE_HOURS):
        return f"You can only book within the next {MAX_ADVANCE_HOURS} hours."

    open_time = branch.open_time or time(6, 0)
    close_time = branch.close_time or time(22, 0)
    same_day = scheduled_start.date() == scheduled_end.date()
    if not (same_day and open_time <= scheduled_start.time() < close_time
            and open_time < scheduled_end.time() <= close_time):
        return "Selected time is outside operating hours."
    return None


def create_booking(user, branch, vehicle_type, scheduled_start):
    """Returns (booking, None) on success or (None, error_message)."""
    if vehicle_type not in ('2W', '4W'):
        return None, "Please choose a valid vehicle type."

    error = validate_schedule(branch, scheduled_start)
    if error:
        return None, error

    scheduled_end = scheduled_start + timedelta(hours=BOOKING_DURATION_HOURS)

    # A user cannot hold two overlapping bookings.
    overlap = Booking.query.filter(
        Booking.user_id == user.id,
        Booking.status.in_(ACTIVE_STATUSES),
        Booking.scheduled_start < scheduled_end,
        Booking.scheduled_end > scheduled_start
    ).first()
    if overlap:
        return None, "You already have a booking at this time."

    # SELECT ... FOR UPDATE locks the row so two users cannot grab the same
    # slot at the same moment (works on PostgreSQL/Neon).
    slot = Slot.query.filter_by(
        branch_id=branch.id,
        status='Available',
        parent_slot_id=None,
        type=vehicle_type
    ).order_by(Slot.id).with_for_update().first()

    if not slot:
        db.session.rollback()
        return None, f"No available {vehicle_type} slots at this branch."

    price = branch.price_2w_per_hour if vehicle_type == '2W' else branch.price_4w_per_hour
    total_cost = (price or 0.0) * BOOKING_DURATION_HOURS

    booking_time = now_ist()
    booking = Booking(
        user_id=user.id,
        slot_id=slot.id,
        station_id=slot.station_id,
        vehicle_type=vehicle_type,
        booking_time=booking_time,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        total_cost=total_cost,
        status='Booked'
    )
    child_slot = Slot(
        station_id=slot.station_id,
        branch_id=slot.branch_id,
        parent_slot_id=slot.id,
        user_id=user.id,
        type=slot.type,
        status='Booked',
        vehicle_type=slot.type,
        booked_at=booking_time,
        _branch_name=slot.branch_name
    )
    slot.status = 'Occupied'
    db.session.add(child_slot)
    db.session.add(booking)
    db.session.commit()
    return booking, None


def cancel_booking(booking):
    """User-side cancel. Returns an error message, or None on success."""
    if booking.status != 'Booked':
        return "Only bookings that are not yet confirmed can be cancelled."

    parent = Slot.query.filter_by(id=booking.slot_id).with_for_update().first()
    booking.status = 'Cancelled'
    if parent:
        parent.status = 'Available'
        child = Slot.query.filter_by(parent_slot_id=parent.id, status='Booked') \
                          .order_by(Slot.id.desc()).first()
        if child:
            child.status = 'Cancelled'
    db.session.commit()
    return None