import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app import app
from models import db, User

email = (os.environ.get('ADMIN_EMAIL') or '').strip().lower()
password = os.environ.get('ADMIN_PASSWORD')
username = os.environ.get('ADMIN_USERNAME', 'admin')

if not email or not password:
    sys.exit("Set ADMIN_EMAIL and ADMIN_PASSWORD environment variables first.")

with app.app_context():
    admin = User.query.filter_by(email=email).first()
    if admin:
        admin.role = 'admin'
        admin.set_password(password)
        print("Existing user updated to admin with the new password.")
    else:
        admin = User(username=username, email=email, vehicle_no='N/A', role='admin')
        admin.set_password(password)
        db.session.add(admin)
        print("Admin created.")
    db.session.commit()