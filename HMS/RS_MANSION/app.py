import os
import smtplib
import uuid
from datetime import datetime
from email.message import EmailMessage
from functools import wraps
from io import BytesIO

import qrcode
from bson import ObjectId
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from pymongo import MongoClient
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


app = Flask(__name__)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-in-production")
app.config["MONGO_URI"] = os.getenv("MONGO_URI", "mongodb://localhost:27017/rs_mansion_db")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["UPLOAD_ROOMS"] = os.path.join(STATIC_DIR, "uploads", "rooms")
app.config["UPLOAD_FOODS"] = os.path.join(STATIC_DIR, "uploads", "foods")
app.config["UPLOAD_PAYMENTS"] = os.path.join(STATIC_DIR, "uploads", "payments")
app.config["UPI_ID"] = os.getenv("UPI_ID", "8548014473@upi")
app.config["MAIL_ENABLED"] = os.getenv("MAIL_ENABLED", "false").lower() == "true"
app.config["MAIL_HOST"] = os.getenv("MAIL_HOST", "smtp.gmail.com")
app.config["MAIL_PORT"] = int(os.getenv("MAIL_PORT", "587"))
app.config["MAIL_USE_TLS"] = os.getenv("MAIL_USE_TLS", "true").lower() == "true"
app.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME", "")
app.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD", "")
app.config["MAIL_FROM"] = os.getenv("MAIL_FROM", "noreply@rsmansion.local")

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
STAFF_ROLES = {"manager", "reception"}

# MongoDB initialization
client = MongoClient(app.config["MONGO_URI"])
db = client.get_default_database()
users_col = db["users"]
rooms_col = db["rooms"]
foods_col = db["foods"]
bookings_col = db["bookings"]
food_orders_col = db["food_orders"]
payments_col = db["payments"]


def ensure_directories():
    os.makedirs(app.config["UPLOAD_ROOMS"], exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOODS"], exist_ok=True)
    os.makedirs(app.config["UPLOAD_PAYMENTS"], exist_ok=True)
    os.makedirs(os.path.join(STATIC_DIR, "images"), exist_ok=True)


def ensure_default_admin():
    # Create a default admin account for first-time local setup.
    email = os.getenv("DEFAULT_ADMIN_EMAIL", "admin@rsmansion.com")
    password = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@123")
    existing = users_col.find_one({"email": email, "role": "admin"})
    if not existing:
        users_col.insert_one(
            {
                "name": "RS Mansion Admin",
                "email": email,
                "phone": "0000000000",
                "password": generate_password_hash(password),
                "role": "admin",
                "created_at": datetime.utcnow(),
            }
        )
    default_staff = [
        {
            "name": "RS Manager",
            "email": os.getenv("DEFAULT_MANAGER_EMAIL", "manager@rsmansion.com"),
            "phone": "1111111111",
            "password": generate_password_hash(os.getenv("DEFAULT_MANAGER_PASSWORD", "Manager@123")),
            "role": "manager",
        },
        {
            "name": "RS Reception",
            "email": os.getenv("DEFAULT_RECEPTION_EMAIL", "reception@rsmansion.com"),
            "phone": "2222222222",
            "password": generate_password_hash(os.getenv("DEFAULT_RECEPTION_PASSWORD", "Reception@123")),
            "role": "reception",
        },
    ]
    for staff in default_staff:
        if not users_col.find_one({"email": staff["email"], "role": staff["role"]}):
            staff["created_at"] = datetime.utcnow()
            users_col.insert_one(staff)


def ensure_upi_qr():
    qr_path = os.path.join(STATIC_DIR, "images", "upi_qr.png")
    payload = f"upi://pay?pa={app.config['UPI_ID']}&pn=RS%20MANSION&cu=INR"
    qr_img = qrcode.make(payload)
    qr_img.save(qr_path)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_upload(file_storage, folder):
    if not file_storage or file_storage.filename == "":
        return None
    if not allowed_file(file_storage.filename):
        return None
    # Filename hardening + unique suffix to avoid collisions.
    filename = secure_filename(file_storage.filename)
    unique_name = f"{uuid.uuid4().hex}_{filename}"
    file_path = os.path.join(folder, unique_name)
    file_storage.save(file_path)
    rel_path = os.path.relpath(file_path, BASE_DIR).replace("\\", "/")
    return rel_path


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login to continue.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Unauthorized access.", "danger")
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper


def user_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session.get("role") != "user":
            flash("Unauthorized access.", "danger")
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper


def staff_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session.get("role") not in STAFF_ROLES:
            flash("Unauthorized access.", "danger")
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper


def manager_or_admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session.get("role") not in {"admin", "manager"}:
            flash("Unauthorized access.", "danger")
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d")


def parse_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def calculate_room_bill(base_amount, promo_code):
    promo_map = {"WELCOME10": 10, "FESTIVE15": 15}
    code = (promo_code or "").strip().upper()
    discount_percent = promo_map.get(code, 0)
    discount_amount = round(base_amount * (discount_percent / 100), 2)
    taxable_amount = max(base_amount - discount_amount, 0)
    gst_rate = 12
    gst_amount = round(taxable_amount * (gst_rate / 100), 2)
    grand_total = round(taxable_amount + gst_amount, 2)
    return {
        "discount_code": code if discount_percent else "",
        "discount_percent": discount_percent,
        "discount_amount": discount_amount,
        "gst_rate": gst_rate,
        "gst_amount": gst_amount,
        "total_price": grand_total,
    }


def get_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return users_col.find_one({"_id": ObjectId(uid)})


def send_notification_email(to_email, subject, body):
    if not app.config["MAIL_ENABLED"]:
        return False, "MAIL_ENABLED is false"
    if not all([app.config["MAIL_USERNAME"], app.config["MAIL_PASSWORD"]]):
        return False, "Missing SMTP credentials"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = app.config["MAIL_FROM"]
    msg["To"] = to_email
    msg.set_content(body)

    try:
        with smtplib.SMTP(app.config["MAIL_HOST"], app.config["MAIL_PORT"], timeout=15) as server:
            if app.config["MAIL_USE_TLS"]:
                server.starttls()
            server.login(app.config["MAIL_USERNAME"], app.config["MAIL_PASSWORD"])
            server.send_message(msg)
        return True, "Email sent"
    except Exception as exc:
        return False, str(exc)


def get_occupancy_data(report_date):
    active_bookings = list(
        bookings_col.find(
            {
                "status": {"$in": ["Approved"]},
                "booking_phase": {"$in": ["Reserved", "Checked-In", None]},
            }
        )
    )
    occupied = []
    for booking in active_bookings:
        try:
            check_in = parse_date(booking["check_in"]).date()
            check_out = parse_date(booking["check_out"]).date()
        except Exception:
            continue
        if check_in <= report_date < check_out:
            room = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
            user = users_col.find_one({"_id": ObjectId(booking["user_id"])})
            occupied.append(
                {
                    "booking": booking,
                    "room": room,
                    "user": user,
                }
            )
    total_rooms = rooms_col.count_documents({})
    occupied_count = len(occupied)
    available_count = max(total_rooms - occupied_count, 0)
    occupancy_pct = round((occupied_count / total_rooms) * 100, 2) if total_rooms else 0
    return {
        "rows": occupied,
        "summary": {
            "total_rooms": total_rooms,
            "occupied_rooms": occupied_count,
            "available_rooms": available_count,
            "occupancy_pct": occupancy_pct,
        },
    }


@app.context_processor
def inject_now():
    return {"current_year": datetime.now().year}


@app.route("/")
def index():
    rooms = list(rooms_col.find({"availability_status": "available"}).sort("created_at", -1).limit(6))
    foods = list(foods_col.find().sort("created_at", -1).limit(6))
    return render_template("index.html", rooms=rooms, foods=foods)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all([name, email, phone, password, confirm_password]):
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("register"))
        if users_col.find_one({"email": email}):
            flash("Email already registered.", "warning")
            return redirect(url_for("register"))

        users_col.insert_one(
            {
                "name": name,
                "email": email,
                "phone": phone,
                "password": generate_password_hash(password),
                "role": "user",
                "created_at": datetime.utcnow(),
            }
        )
        flash("Registration successful. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "user")

        user = users_col.find_one({"email": email, "role": role})
        if not user or not check_password_hash(user["password"], password):
            flash("Invalid credentials.", "danger")
            return redirect(url_for("login"))

        session["user_id"] = str(user["_id"])
        session["name"] = user["name"]
        session["role"] = user["role"]
        flash("Login successful.", "success")
        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        if user["role"] in STAFF_ROLES:
            return redirect(url_for("staff_dashboard"))
        return redirect(url_for("user_dashboard"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "info")
    return redirect(url_for("index"))


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    # Dashboard counters for quick operational visibility.
    stats = {
        "users": users_col.count_documents({"role": "user"}),
        "rooms": rooms_col.count_documents({}),
        "foods": foods_col.count_documents({}),
        "bookings_pending": bookings_col.count_documents({"status": "Pending"}),
        "bookings_approved": bookings_col.count_documents({"status": "Approved"}),
        "bookings_rejected": bookings_col.count_documents({"status": "Rejected"}),
        "orders_pending": food_orders_col.count_documents({"status": "Pending"}),
        "orders_approved": food_orders_col.count_documents({"status": "Approved"}),
        "orders_rejected": food_orders_col.count_documents({"status": "Rejected"}),
        "food_paid": food_orders_col.count_documents({"payment_screenshot": {"$ne": None}}),
        "food_unpaid": food_orders_col.count_documents({"payment_screenshot": None}),
    }
    revenue_points = []
    for row in bookings_col.aggregate(
        [
            {"$match": {"status": "Approved"}},
            {
                "$group": {
                    "_id": {"$dateToString": {"format": "%Y-%m", "date": "$created_at"}},
                    "total": {"$sum": "$total_price"},
                }
            },
            {"$sort": {"_id": 1}},
        ]
    ):
        revenue_points.append({"month": row["_id"], "total": round(float(row["total"]), 2)})

    chart_data = {
        "booking_status": [
            stats["bookings_pending"],
            stats["bookings_approved"],
            stats["bookings_rejected"],
        ],
        "food_status": [
            stats["orders_pending"],
            stats["orders_approved"],
            stats["orders_rejected"],
        ],
        "revenue_labels": [item["month"] for item in revenue_points][-6:],
        "revenue_values": [item["total"] for item in revenue_points][-6:],
    }
    return render_template("admin_dashboard.html", stats=stats, chart_data=chart_data)


@app.route("/admin/rooms")
@admin_required
def admin_rooms():
    search = request.args.get("q", "").strip()
    room_type = request.args.get("type", "").strip()
    status = request.args.get("status", "").strip()
    query = {}
    if search:
        query["$or"] = [
            {"type": {"$regex": search, "$options": "i"}},
            {"description": {"$regex": search, "$options": "i"}},
            {"facilities": {"$elemMatch": {"$regex": search, "$options": "i"}}},
        ]
    if room_type:
        query["type"] = room_type
    if status:
        query["availability_status"] = status

    rooms = list(rooms_col.find(query).sort("created_at", -1))
    return render_template(
        "view_rooms.html",
        rooms=rooms,
        admin_view=True,
        filters={"q": search, "type": room_type, "status": status},
    )


@app.route("/admin/rooms/add", methods=["GET", "POST"])
@admin_required
def add_room():
    if request.method == "POST":
        room_type = request.form.get("type", "").strip()
        facilities = request.form.get("facilities", "").strip()
        price = request.form.get("price", "").strip()
        description = request.form.get("description", "").strip()
        image = request.files.get("image")

        if not all([room_type, facilities, price, description]):
            flash("Please fill all fields.", "danger")
            return redirect(url_for("add_room"))

        image_path = save_upload(image, app.config["UPLOAD_ROOMS"])
        if image and not image_path:
            flash("Invalid image format.", "danger")
            return redirect(url_for("add_room"))

        rooms_col.insert_one(
            {
                "type": room_type,
                "facilities": [item.strip() for item in facilities.split(",") if item.strip()],
                "price": float(price),
                "description": description,
                "image": image_path,
                "availability_status": "available",
                "created_at": datetime.utcnow(),
            }
        )
        flash("Room added successfully.", "success")
        return redirect(url_for("admin_rooms"))

    return render_template("add_room.html")


@app.route("/admin/rooms/edit/<room_id>", methods=["GET", "POST"])
@admin_required
def edit_room(room_id):
    room = rooms_col.find_one({"_id": ObjectId(room_id)})
    if not room:
        flash("Room not found.", "danger")
        return redirect(url_for("admin_rooms"))

    if request.method == "POST":
        room_type = request.form.get("type", "").strip()
        facilities = request.form.get("facilities", "").strip()
        price = request.form.get("price", "").strip()
        description = request.form.get("description", "").strip()
        status = request.form.get("availability_status", "available")
        image = request.files.get("image")

        if not all([room_type, facilities, price, description]):
            flash("Please fill all fields.", "danger")
            return redirect(url_for("edit_room", room_id=room_id))

        update_doc = {
            "type": room_type,
            "facilities": [item.strip() for item in facilities.split(",") if item.strip()],
            "price": float(price),
            "description": description,
            "availability_status": status,
        }
        image_path = save_upload(image, app.config["UPLOAD_ROOMS"])
        if image and not image_path:
            flash("Invalid image format.", "danger")
            return redirect(url_for("edit_room", room_id=room_id))
        if image_path:
            update_doc["image"] = image_path

        rooms_col.update_one({"_id": ObjectId(room_id)}, {"$set": update_doc})
        flash("Room updated successfully.", "success")
        return redirect(url_for("admin_rooms"))

    return render_template("edit_room.html", room=room)


@app.route("/admin/rooms/delete/<room_id>", methods=["POST"])
@admin_required
def delete_room(room_id):
    rooms_col.delete_one({"_id": ObjectId(room_id)})
    flash("Room deleted successfully.", "info")
    return redirect(url_for("admin_rooms"))


@app.route("/admin/foods")
@admin_required
def admin_foods():
    search = request.args.get("q", "").strip()
    section = request.args.get("section", "").strip()
    food_type = request.args.get("type", "").strip()
    style = request.args.get("style", "").strip()
    query = {}
    if search:
        query["$or"] = [
            {"name": {"$regex": search, "$options": "i"}},
            {"description": {"$regex": search, "$options": "i"}},
        ]
    if section:
        query["section"] = section
    if food_type:
        query["type"] = food_type
    if style:
        query["style"] = {"$regex": style, "$options": "i"}

    foods = list(foods_col.find(query).sort("created_at", -1))
    return render_template(
        "food_orders.html",
        foods=foods,
        admin_food_manage=True,
        filters={"q": search, "section": section, "type": food_type, "style": style},
    )


@app.route("/admin/foods/add", methods=["GET", "POST"])
@admin_required
def add_food():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        price = request.form.get("price", "").strip()
        section = request.form.get("section", "").strip()
        food_type = request.form.get("type", "").strip()
        style = request.form.get("style", "").strip()
        description = request.form.get("description", "").strip()
        image = request.files.get("image")

        if not all([name, price, section, food_type, style, description]):
            flash("Please fill all fields.", "danger")
            return redirect(url_for("add_food"))

        image_path = save_upload(image, app.config["UPLOAD_FOODS"])
        if image and not image_path:
            flash("Invalid image format.", "danger")
            return redirect(url_for("add_food"))

        foods_col.insert_one(
            {
                "name": name,
                "price": float(price),
                "section": section,
                "type": food_type,
                "style": style,
                "description": description,
                "image": image_path,
                "created_at": datetime.utcnow(),
            }
        )
        flash("Food item added successfully.", "success")
        return redirect(url_for("admin_foods"))

    return render_template("add_food.html")


@app.route("/admin/foods/edit/<food_id>", methods=["GET", "POST"])
@admin_required
def edit_food(food_id):
    food = foods_col.find_one({"_id": ObjectId(food_id)})
    if not food:
        flash("Food item not found.", "danger")
        return redirect(url_for("admin_foods"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        price = request.form.get("price", "").strip()
        section = request.form.get("section", "").strip()
        food_type = request.form.get("type", "").strip()
        style = request.form.get("style", "").strip()
        description = request.form.get("description", "").strip()
        image = request.files.get("image")

        if not all([name, price, section, food_type, style, description]):
            flash("Please fill all fields.", "danger")
            return redirect(url_for("edit_food", food_id=food_id))

        update_doc = {
            "name": name,
            "price": float(price),
            "section": section,
            "type": food_type,
            "style": style,
            "description": description,
        }
        image_path = save_upload(image, app.config["UPLOAD_FOODS"])
        if image and not image_path:
            flash("Invalid image format.", "danger")
            return redirect(url_for("edit_food", food_id=food_id))
        if image_path:
            update_doc["image"] = image_path

        foods_col.update_one({"_id": ObjectId(food_id)}, {"$set": update_doc})
        flash("Food item updated successfully.", "success")
        return redirect(url_for("admin_foods"))

    return render_template("edit_food.html", food=food)


@app.route("/admin/foods/delete/<food_id>", methods=["POST"])
@admin_required
def delete_food(food_id):
    foods_col.delete_one({"_id": ObjectId(food_id)})
    flash("Food item deleted successfully.", "info")
    return redirect(url_for("admin_foods"))


@app.route("/admin/bookings")
@admin_required
def booking_requests():
    bookings = list(bookings_col.find().sort("created_at", -1))
    for booking in bookings:
        booking["user"] = users_col.find_one({"_id": ObjectId(booking["user_id"])})
        booking["room"] = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
    return render_template("booking_requests.html", bookings=bookings)


@app.route("/admin/bookings/<booking_id>/<status>", methods=["POST"])
@admin_required
def update_booking_status(booking_id, status):
    if status not in ["Approved", "Rejected"]:
        flash("Invalid status.", "danger")
        return redirect(url_for("booking_requests"))
    bookings_col.update_one({"_id": ObjectId(booking_id)}, {"$set": {"status": status}})
    booking = bookings_col.find_one({"_id": ObjectId(booking_id)})
    user = users_col.find_one({"_id": ObjectId(booking["user_id"])}) if booking else None
    room = rooms_col.find_one({"_id": ObjectId(booking["room_id"])}) if booking else None
    if user and user.get("email"):
        mail_subject = f"RS MANSION Booking {status}"
        mail_body = (
            f"Hello {user.get('name', 'Guest')},\n\n"
            f"Your booking ({booking_id}) for {room.get('type', 'Room') if room else 'Room'} "
            f"from {booking.get('check_in')} to {booking.get('check_out')} is {status}.\n"
        )
        if status == "Approved":
            mail_body += "Your booking is successful. You can download your receipt from your dashboard.\n\n"
        else:
            mail_body += "Please contact support for further assistance.\n\n"
        mail_body += "Regards,\nRS MANSION"
        send_notification_email(user["email"], mail_subject, mail_body)
    flash(f"Booking {status.lower()} successfully.", "success")
    return redirect(url_for("booking_requests"))


@app.route("/admin/bookings/<booking_id>/phase/<phase>", methods=["POST"])
@admin_required
def update_booking_phase(booking_id, phase):
    if phase not in ["Checked-In", "Checked-Out"]:
        flash("Invalid booking phase.", "danger")
        return redirect(url_for("booking_requests"))
    booking = bookings_col.find_one({"_id": ObjectId(booking_id)})
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("booking_requests"))
    if booking.get("status") != "Approved":
        flash("Only approved bookings can change phase.", "warning")
        return redirect(url_for("booking_requests"))
    bookings_col.update_one({"_id": ObjectId(booking_id)}, {"$set": {"booking_phase": phase}})
    flash(f"Booking marked as {phase}.", "success")
    return redirect(url_for("booking_requests"))


@app.route("/staff/dashboard")
@staff_required
def staff_dashboard():
    role = session.get("role")
    stats = {
        "today_checkins": bookings_col.count_documents(
            {"check_in": datetime.now().strftime("%Y-%m-%d"), "status": "Approved"}
        ),
        "today_checkouts": bookings_col.count_documents(
            {"check_out": datetime.now().strftime("%Y-%m-%d"), "status": "Approved"}
        ),
        "pending_bookings": bookings_col.count_documents({"status": "Pending"}),
        "pending_food_orders": food_orders_col.count_documents({"status": "Pending"}),
    }
    return render_template("staff_dashboard.html", role=role, stats=stats)


@app.route("/staff/bookings")
@staff_required
def staff_bookings():
    bookings = list(bookings_col.find().sort("created_at", -1))
    for booking in bookings:
        booking["user"] = users_col.find_one({"_id": ObjectId(booking["user_id"])})
        booking["room"] = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
    return render_template("booking_requests.html", bookings=bookings, staff_mode=True)


@app.route("/staff/bookings/<booking_id>/phase/<phase>", methods=["POST"])
@staff_required
def staff_update_booking_phase(booking_id, phase):
    if phase not in ["Checked-In", "Checked-Out"]:
        flash("Invalid booking phase.", "danger")
        return redirect(url_for("staff_bookings"))
    booking = bookings_col.find_one({"_id": ObjectId(booking_id)})
    if not booking or booking.get("status") != "Approved":
        flash("Only approved bookings can change phase.", "warning")
        return redirect(url_for("staff_bookings"))
    bookings_col.update_one({"_id": ObjectId(booking_id)}, {"$set": {"booking_phase": phase}})
    flash(f"Booking marked as {phase}.", "success")
    return redirect(url_for("staff_bookings"))


@app.route("/reports/occupancy")
@manager_or_admin_required
def occupancy_report():
    date_str = request.args.get("date", datetime.now().strftime("%Y-%m-%d"))
    try:
        report_date = parse_date(date_str).date()
    except ValueError:
        report_date = datetime.now().date()
        date_str = report_date.strftime("%Y-%m-%d")
    payload = get_occupancy_data(report_date)
    return render_template(
        "occupancy_report.html",
        report_date=date_str,
        rows=payload["rows"],
        summary=payload["summary"],
    )


@app.route("/reports/occupancy/download")
@manager_or_admin_required
def occupancy_report_download():
    date_str = request.args.get("date", datetime.now().strftime("%Y-%m-%d"))
    try:
        report_date = parse_date(date_str).date()
    except ValueError:
        report_date = datetime.now().date()
        date_str = report_date.strftime("%Y-%m-%d")
    payload = get_occupancy_data(report_date)

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 50
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(40, y, "RS MANSION - Daily Occupancy Report")
    y -= 22
    pdf.setFont("Helvetica", 10)
    pdf.drawString(40, y, f"Report Date: {date_str}")
    y -= 20
    s = payload["summary"]
    pdf.drawString(
        40,
        y,
        f"Total Rooms: {s['total_rooms']} | Occupied: {s['occupied_rooms']} | Available: {s['available_rooms']} | Occupancy: {s['occupancy_pct']}%",
    )
    y -= 24
    pdf.line(40, y, width - 40, y)
    y -= 18

    for row in payload["rows"]:
        booking = row["booking"]
        room = row["room"] or {}
        user = row["user"] or {}
        text = (
            f"Room: {room.get('type', 'N/A')} | Guest: {user.get('name', 'N/A')} | "
            f"Check-in: {booking.get('check_in')} | Check-out: {booking.get('check_out')} | "
            f"Phase: {booking.get('booking_phase', 'Reserved')}"
        )
        pdf.drawString(40, y, text[:120])
        y -= 16
        if y < 60:
            pdf.showPage()
            y = height - 50
            pdf.setFont("Helvetica", 10)

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"RS_MANSION_Occupancy_{date_str}.pdf",
        mimetype="application/pdf",
    )


@app.route("/admin/food-orders")
@admin_required
def food_orders():
    orders = list(food_orders_col.find().sort("created_at", -1))
    for order in orders:
        order["user"] = users_col.find_one({"_id": ObjectId(order["user_id"])})
    return render_template("food_orders.html", orders=orders, admin_food_manage=False)


@app.route("/admin/food-payments")
@admin_required
def food_payments():
    orders = list(food_orders_col.find().sort("created_at", -1))
    for order in orders:
        order["user"] = users_col.find_one({"_id": ObjectId(order["user_id"])})

    paid_orders = [o for o in orders if o.get("payment_screenshot")]
    unpaid_orders = [o for o in orders if not o.get("payment_screenshot")]
    approved_paid = [o for o in paid_orders if o.get("status") == "Approved"]

    payment_stats = {
        "total_paid_orders": len(paid_orders),
        "total_unpaid_orders": len(unpaid_orders),
        "approved_paid_orders": len(approved_paid),
        "paid_revenue": round(sum(float(o.get("total_price", 0)) for o in approved_paid), 2),
    }
    return render_template("food_payments.html", orders=orders, payment_stats=payment_stats)


@app.route("/admin/food-orders/<order_id>/<status>", methods=["POST"])
@admin_required
def update_food_order_status(order_id, status):
    if status not in ["Approved", "Rejected"]:
        flash("Invalid status.", "danger")
        return redirect(url_for("food_orders"))
    order = food_orders_col.find_one({"_id": ObjectId(order_id)})
    if not order:
        flash("Food order not found.", "danger")
        return redirect(url_for("food_orders"))
    if status == "Approved" and not order.get("payment_screenshot"):
        flash("Cannot approve order before payment proof upload.", "warning")
        return redirect(url_for("food_orders"))
    food_orders_col.update_one({"_id": ObjectId(order_id)}, {"$set": {"status": status}})
    user = users_col.find_one({"_id": ObjectId(order["user_id"])}) if order else None
    if user and user.get("email"):
        food_list = ", ".join([item["name"] for item in order.get("food_items", [])[:4]])
        mail_subject = f"RS MANSION Food Order {status}"
        mail_body = (
            f"Hello {user.get('name', 'Guest')},\n\n"
            f"Your food order ({order_id}) containing {food_list or 'selected items'} is {status}.\n\n"
            "Regards,\nRS MANSION"
        )
        send_notification_email(user["email"], mail_subject, mail_body)
    flash(f"Food order {status.lower()} successfully.", "success")
    return redirect(url_for("food_orders"))


@app.route("/user/dashboard")
@user_required
def user_dashboard():
    user_id = session["user_id"]
    approved_booking = bookings_col.find_one(
        {"user_id": user_id, "status": "Approved"}, sort=[("created_at", -1)]
    )
    approved_order = food_orders_col.find_one(
        {"user_id": user_id, "status": "Approved"}, sort=[("created_at", -1)]
    )
    return render_template(
        "user_dashboard.html",
        approved_booking=approved_booking,
        approved_order=approved_order,
    )


@app.route("/rooms")
@user_required
def rooms():
    search = request.args.get("q", "").strip()
    room_type = request.args.get("type", "").strip()
    min_price = request.args.get("min_price", "").strip()
    max_price = request.args.get("max_price", "").strip()
    query = {"availability_status": "available"}
    if search:
        query["$or"] = [
            {"type": {"$regex": search, "$options": "i"}},
            {"description": {"$regex": search, "$options": "i"}},
            {"facilities": {"$elemMatch": {"$regex": search, "$options": "i"}}},
        ]
    if room_type:
        query["type"] = room_type
    if min_price or max_price:
        query["price"] = {}
        min_price_value = parse_float(min_price)
        max_price_value = parse_float(max_price)
        if min_price and min_price_value is not None:
            query["price"]["$gte"] = min_price_value
        if max_price and max_price_value is not None:
            query["price"]["$lte"] = max_price_value
        if not query["price"]:
            query.pop("price")

    room_list = list(rooms_col.find(query).sort("created_at", -1))
    return render_template(
        "view_rooms.html",
        rooms=room_list,
        admin_view=False,
        filters={"q": search, "type": room_type, "min_price": min_price, "max_price": max_price},
    )


@app.route("/rooms/book/<room_id>", methods=["GET", "POST"])
@user_required
def book_room(room_id):
    room = rooms_col.find_one({"_id": ObjectId(room_id), "availability_status": "available"})
    if not room:
        flash("Room not available.", "danger")
        return redirect(url_for("rooms"))

    if request.method == "POST":
        check_in = request.form.get("check_in")
        check_out = request.form.get("check_out")
        if not check_in or not check_out:
            flash("Check-in and check-out dates are required.", "danger")
            return redirect(url_for("book_room", room_id=room_id))
        try:
            dt_check_in = parse_date(check_in)
            dt_check_out = parse_date(check_out)
            total_days = (dt_check_out - dt_check_in).days
            if total_days <= 0:
                raise ValueError("Invalid stay duration")
        except ValueError:
            flash("Please provide valid booking dates.", "danger")
            return redirect(url_for("book_room", room_id=room_id))

        existing_bookings = list(
            bookings_col.find(
                {"room_id": room_id, "status": {"$in": ["Pending", "Approved"]}}
            )
        )
        for existing in existing_bookings:
            existing_check_in = parse_date(existing["check_in"])
            existing_check_out = parse_date(existing["check_out"])
            overlaps = dt_check_in < existing_check_out and dt_check_out > existing_check_in
            if overlaps:
                flash("Selected dates are not available for this room.", "warning")
                return redirect(url_for("book_room", room_id=room_id))

        base_amount = total_days * float(room["price"])
        promo_code = request.form.get("promo_code", "")
        bill = calculate_room_bill(base_amount, promo_code)
        booking_id = bookings_col.insert_one(
            {
                "user_id": session["user_id"],
                "room_id": room_id,
                "check_in": check_in,
                "check_out": check_out,
                "total_days": total_days,
                "base_amount": round(base_amount, 2),
                "discount_code": bill["discount_code"],
                "discount_percent": bill["discount_percent"],
                "discount_amount": bill["discount_amount"],
                "gst_rate": bill["gst_rate"],
                "gst_amount": bill["gst_amount"],
                "total_price": bill["total_price"],
                "payment_screenshot": None,
                "status": "Pending",
                "booking_phase": "Reserved",
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        flash("Booking request created. Complete payment upload.", "info")
        return redirect(url_for("payment", booking_id=str(booking_id)))

    return render_template("payment.html", room=room, booking=None, pre_booking=True)


@app.route("/payment/<booking_id>", methods=["GET", "POST"])
@user_required
def payment(booking_id):
    booking = bookings_col.find_one({"_id": ObjectId(booking_id), "user_id": session["user_id"]})
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("user_bookings"))
    room = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})

    if request.method == "POST":
        screenshot = request.files.get("payment_screenshot")
        image_path = save_upload(screenshot, app.config["UPLOAD_PAYMENTS"])
        if not image_path:
            flash("Please upload a valid payment screenshot.", "danger")
            return redirect(url_for("payment", booking_id=booking_id))

        bookings_col.update_one(
            {"_id": ObjectId(booking_id)},
            {"$set": {"payment_screenshot": image_path, "status": "Pending"}},
        )
        payments_col.insert_one(
            {
                "booking_id": booking_id,
                "user_id": session["user_id"],
                "upi_id": app.config["UPI_ID"],
                "amount": booking["total_price"],
                "screenshot": image_path,
                "created_at": datetime.utcnow(),
            }
        )
        flash("Payment proof uploaded. Waiting for admin approval.", "success")
        return redirect(url_for("user_bookings"))

    return render_template("payment.html", booking=booking, room=room, pre_booking=False)


@app.route("/user/bookings")
@user_required
def user_bookings():
    all_bookings = list(bookings_col.find({"user_id": session["user_id"]}).sort("created_at", -1))
    for booking in all_bookings:
        booking["room"] = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
    return render_template("receipt.html", bookings=all_bookings, mode="list")


@app.route("/user/bookings/cancel/<booking_id>", methods=["POST"])
@user_required
def cancel_booking(booking_id):
    booking = bookings_col.find_one({"_id": ObjectId(booking_id), "user_id": session["user_id"]})
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("user_bookings"))
    if booking.get("status") not in ["Pending", "Approved"]:
        flash("This booking cannot be cancelled.", "warning")
        return redirect(url_for("user_bookings"))
    if parse_date(booking["check_in"]).date() <= datetime.now().date():
        flash("Booking can only be cancelled before check-in date.", "warning")
        return redirect(url_for("user_bookings"))
    bookings_col.update_one(
        {"_id": ObjectId(booking_id)},
        {"$set": {"status": "Cancelled", "booking_phase": "Cancelled"}},
    )
    flash("Booking cancelled successfully.", "success")
    return redirect(url_for("user_bookings"))


@app.route("/receipt/<booking_id>")
@user_required
def receipt_view(booking_id):
    booking = bookings_col.find_one({"_id": ObjectId(booking_id), "user_id": session["user_id"]})
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("user_bookings"))
    room = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
    user = get_user()
    return render_template("receipt.html", booking=booking, room=room, user=user, mode="single")


@app.route("/receipt/<booking_id>/download")
@user_required
def download_receipt(booking_id):
    booking = bookings_col.find_one({"_id": ObjectId(booking_id), "user_id": session["user_id"]})
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("user_bookings"))
    if booking.get("status") != "Approved":
        flash("Receipt available only for approved bookings.", "warning")
        return redirect(url_for("user_bookings"))

    room = rooms_col.find_one({"_id": ObjectId(booking["room_id"])})
    user = get_user()

    # Generate an in-memory PDF receipt for download.
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 60

    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "RS MANSION - Booking Receipt")
    y -= 35
    pdf.setFont("Helvetica", 11)

    lines = [
        f"Booking ID: {booking_id}",
        f"User Name: {user['name']}",
        f"Room Type: {room['type'] if room else 'N/A'}",
        f"Check-in: {booking['check_in']}",
        f"Check-out: {booking['check_out']}",
        f"Total Days: {booking['total_days']}",
        f"Base Amount: INR {booking.get('base_amount', booking['total_price']):.2f}",
        f"Discount: INR {booking.get('discount_amount', 0):.2f}",
        f"GST ({booking.get('gst_rate', 12)}%): INR {booking.get('gst_amount', 0):.2f}",
        f"Total Amount: INR {booking['total_price']:.2f}",
        f"Payment Status: {booking['status']}",
        f"Booking Phase: {booking.get('booking_phase', 'Reserved')}",
        f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ]

    for line in lines:
        pdf.drawString(50, y, line)
        y -= 22

    y -= 20
    pdf.line(50, y, 240, y)
    pdf.drawString(50, y - 18, "Authorized Signature")

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"RS_MANSION_Receipt_{booking_id}.pdf",
        mimetype="application/pdf",
    )


@app.route("/food")
@user_required
def food_menu():
    search = request.args.get("q", "").strip()
    section = request.args.get("section", "").strip()
    food_type = request.args.get("type", "").strip()
    style = request.args.get("style", "").strip()
    query = {}
    if search:
        query["$or"] = [
            {"name": {"$regex": search, "$options": "i"}},
            {"description": {"$regex": search, "$options": "i"}},
        ]
    if section:
        query["section"] = section
    if food_type:
        query["type"] = food_type
    if style:
        query["style"] = {"$regex": style, "$options": "i"}

    food_items = list(foods_col.find(query).sort("created_at", -1))
    return render_template(
        "food_orders.html",
        food_items=food_items,
        user_menu=True,
        filters={"q": search, "section": section, "type": food_type, "style": style},
    )


@app.route("/food/order", methods=["POST"])
@user_required
def place_food_order():
    food_items = list(foods_col.find())
    selected = []
    total_price = 0.0

    for item in food_items:
        qty = request.form.get(f"qty_{item['_id']}", "0")
        try:
            qty = int(qty)
        except ValueError:
            qty = 0
        if qty > 0:
            amount = qty * float(item["price"])
            selected.append(
                {
                    "food_id": str(item["_id"]),
                    "name": item["name"],
                    "qty": qty,
                    "price": float(item["price"]),
                    "amount": amount,
                }
            )
            total_price += amount

    if not selected:
        flash("Select at least one food item.", "warning")
        return redirect(url_for("food_menu"))

    order_id = food_orders_col.insert_one(
        {
            "user_id": session["user_id"],
            "food_items": selected,
            "total_price": total_price,
            "payment_screenshot": None,
            "status": "Pending",
            "created_at": datetime.utcnow(),
        }
    ).inserted_id
    flash("Food order created. Complete payment upload to proceed.", "info")
    return redirect(url_for("food_payment", order_id=str(order_id)))


@app.route("/food/payment/<order_id>", methods=["GET", "POST"])
@user_required
def food_payment(order_id):
    order = food_orders_col.find_one({"_id": ObjectId(order_id), "user_id": session["user_id"]})
    if not order:
        flash("Food order not found.", "danger")
        return redirect(url_for("user_food_orders"))

    if request.method == "POST":
        screenshot = request.files.get("payment_screenshot")
        image_path = save_upload(screenshot, app.config["UPLOAD_PAYMENTS"])
        if not image_path:
            flash("Please upload a valid payment screenshot.", "danger")
            return redirect(url_for("food_payment", order_id=order_id))

        food_orders_col.update_one(
            {"_id": ObjectId(order_id)},
            {"$set": {"payment_screenshot": image_path, "status": "Pending"}},
        )
        payments_col.insert_one(
            {
                "food_order_id": order_id,
                "user_id": session["user_id"],
                "upi_id": app.config["UPI_ID"],
                "amount": order["total_price"],
                "screenshot": image_path,
                "payment_type": "food_order",
                "created_at": datetime.utcnow(),
            }
        )
        flash("Food payment proof uploaded. Waiting for admin approval.", "success")
        return redirect(url_for("user_food_orders"))

    return render_template("food_payment.html", order=order)


@app.route("/user/food-orders")
@user_required
def user_food_orders():
    orders = list(food_orders_col.find({"user_id": session["user_id"]}).sort("created_at", -1))
    return render_template("food_orders.html", user_orders=orders, user_menu=False)


@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(_):
    return render_template("500.html"), 500


ensure_directories()
ensure_default_admin()
ensure_upi_qr()

if __name__ == "__main__":
    app.run(debug=True)
