
import os
from dotenv import load_dotenv
from flask_wtf.csrf import CSRFProtect
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash
)

from flask_login import (
    LoginManager,
    login_user,
    current_user
)

from models import db, User, Slot, Station, Branch
from routes.user_routes import user_bp
from routes.admin_routes import admin_bp

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, 'src', 'templates'),
    static_folder=os.path.join(BASE_DIR, 'static'),
    static_url_path='/static'
)
csrf = CSRFProtect(app)
app.secret_key = os.environ.get('SECRET_KEY', 'ev_secret_key')
app.config['GOOGLE_MAPS_API_KEY'] = os.environ.get(
    'GOOGLE_MAPS_API_KEY', ''
)

# =========================
# DATABASE CONFIGURATION
# =========================

database_url = os.environ.get('DATABASE_URL')


if database_url:
    if database_url.startswith('postgres://'):
        database_url = database_url.replace(
            'postgres://',
            'postgresql+psycopg2://',
            1
        )

    elif database_url.startswith('postgresql+psycopg://'):
        database_url = database_url.replace(
            'postgresql+psycopg://',
            'postgresql+psycopg2://',
            1
        )

    elif database_url.startswith('postgresql://'):
        database_url = database_url.replace(
            'postgresql://',
            'postgresql+psycopg2://',
            1
        )

    app.config['SQLALCHEMY_DATABASE_URI'] = database_url

else:
    instance_dir = os.path.join(BASE_DIR, 'instance')
    os.makedirs(instance_dir, exist_ok=True)

    instance_db_path = os.path.join(
        instance_dir,
        'database.db'
    )

    app.config['SQLALCHEMY_DATABASE_URI'] = (
        f"sqlite:///{instance_db_path}"
    )

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_pre_ping': True,
    'pool_recycle': 280,
}

app.config['UPLOAD_FOLDER'] = 'static/uploads'

db.init_app(app)

# =========================
# FLASK LOGIN MANAGER
# =========================

login_manager = LoginManager()
login_manager.init_app(app)

# Single login endpoint
login_manager.login_view = "login"


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# =========================
# REGISTER BLUEPRINTS
# =========================

app.register_blueprint(user_bp)
app.register_blueprint(admin_bp)


# =========================
# DATABASE TABLES
# =========================

with app.app_context():
    db.create_all()


# =========================
# CONTEXT PROCESSORS
# =========================

@app.context_processor
def inject_google_maps_api_key():
    return {
        'gmaps_api_key': app.config['GOOGLE_MAPS_API_KEY']
    }


# =========================
# HOME ROUTE
# =========================

@app.route('/')
def home():
    return render_template('home.html')


# =========================
# UNIFIED LOGIN
# =========================

@app.route('/login', methods=['GET', 'POST'])
def login():

    # Already authenticated users
    if current_user.is_authenticated:

        if current_user.role == 'admin':
            return redirect(url_for('admin.dashboard'))

        return redirect(url_for('user.dashboard'))

    if request.method == 'POST':

        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        if not email or not password:
            flash('Please enter email and password.', 'danger')
            return redirect(url_for('login'))

        # Find account without assuming its role
        user = User.query.filter(
            db.func.lower(User.email) == email
        ).first()

        # Verify credentials
        if user and user.check_password(password):

            login_user(user)

            # Role-based redirection
            if user.role == 'admin':
                return redirect(url_for('admin.dashboard'))

            elif user.role == 'user':
                return redirect(url_for('user.dashboard'))

            # Reject unsupported roles
            from flask_login import logout_user
            logout_user()

        flash('Invalid email or password.', 'danger')
        return redirect(url_for('login'))

    return render_template('auth/login.html')


# =========================
# RUN APPLICATION
# =========================

if __name__ == '__main__':

    if not os.path.exists('static/uploads'):
        os.makedirs('static/uploads')

    app.run(debug=True)
