import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from bson import ObjectId
from pymongo import MongoClient
from werkzeug.security import generate_password_hash

from playwright.sync_api import sync_playwright


BASE_DIR = Path(__file__).resolve().parent.parent
SCREEN_DIR = BASE_DIR / "screenshots"
APP_URL = "http://127.0.0.1:5000"


def ensure_seed_data():
    mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/rs_mansion_db")
    client = MongoClient(mongo_uri)
    db = client.get_default_database()

    users_col = db["users"]
    rooms_col = db["rooms"]
    foods_col = db["foods"]
    bookings_col = db["bookings"]
    food_orders_col = db["food_orders"]

    def ensure_user(email, password, role, name):
        user = users_col.find_one({"email": email, "role": role})
        if user:
            return user
        user_id = users_col.insert_one(
            {
                "name": name,
                "email": email,
                "phone": "9999999999",
                "password": generate_password_hash(password),
                "role": role,
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        return users_col.find_one({"_id": user_id})

    user = ensure_user("user@rsmansion.com", "User@123", "user", "RS Guest")

    room = rooms_col.find_one({})
    if not room:
        room_id = rooms_col.insert_one(
            {
                "type": "Deluxe Suite",
                "facilities": ["WiFi", "Breakfast", "AC"],
                "price": 2500.0,
                "description": "Spacious suite with city view and complimentary breakfast.",
                "image": None,
                "availability_status": "available",
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        room = rooms_col.find_one({"_id": room_id})

    food = foods_col.find_one({})
    if not food:
        food_id = foods_col.insert_one(
            {
                "name": "Paneer Tikka",
                "type": "Veg",
                "style": "North Indian",
                "price": 320.0,
                "description": "Smoky grilled paneer with mint chutney.",
                "image": None,
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        food = foods_col.find_one({"_id": food_id})

    today = datetime.now().date()
    check_in = today.strftime("%Y-%m-%d")
    check_out = (today + timedelta(days=2)).strftime("%Y-%m-%d")

    approved_booking = bookings_col.find_one({"user_id": str(user["_id"]), "status": "Approved"})
    if not approved_booking:
        bookings_col.insert_one(
            {
                "user_id": str(user["_id"]),
                "room_id": str(room["_id"]),
                "check_in": check_in,
                "check_out": check_out,
                "total_days": 2,
                "base_amount": 5000.0,
                "discount_code": "",
                "discount_percent": 0,
                "discount_amount": 0,
                "gst_rate": 12,
                "gst_amount": 600.0,
                "total_price": 5600.0,
                "payment_screenshot": "static/images/upi_qr.png",
                "status": "Approved",
                "booking_phase": "Reserved",
                "created_at": datetime.utcnow(),
            }
        )

    pending_booking = bookings_col.find_one({"user_id": str(user["_id"]), "status": "Pending"})
    if not pending_booking:
        pending_booking_id = bookings_col.insert_one(
            {
                "user_id": str(user["_id"]),
                "room_id": str(room["_id"]),
                "check_in": check_in,
                "check_out": check_out,
                "total_days": 2,
                "base_amount": 5000.0,
                "discount_code": "",
                "discount_percent": 0,
                "discount_amount": 0,
                "gst_rate": 12,
                "gst_amount": 600.0,
                "total_price": 5600.0,
                "payment_screenshot": None,
                "status": "Pending",
                "booking_phase": "Reserved",
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        pending_booking = bookings_col.find_one({"_id": pending_booking_id})

    approved_food_order = food_orders_col.find_one(
        {"user_id": str(user["_id"]), "status": "Approved"}
    )
    if not approved_food_order:
        food_orders_col.insert_one(
            {
                "user_id": str(user["_id"]),
                "food_items": [
                    {"food_id": str(food["_id"]), "name": food["name"], "qty": 1, "price": 320.0, "amount": 320.0}
                ],
                "total_price": 320.0,
                "payment_screenshot": "static/images/upi_qr.png",
                "status": "Approved",
                "created_at": datetime.utcnow(),
            }
        )

    pending_food_order = food_orders_col.find_one(
        {"user_id": str(user["_id"]), "status": "Pending"}
    )
    if not pending_food_order:
        pending_food_order_id = food_orders_col.insert_one(
            {
                "user_id": str(user["_id"]),
                "food_items": [
                    {"food_id": str(food["_id"]), "name": food["name"], "qty": 2, "price": 320.0, "amount": 640.0}
                ],
                "total_price": 640.0,
                "payment_screenshot": None,
                "status": "Pending",
                "created_at": datetime.utcnow(),
            }
        ).inserted_id
        pending_food_order = food_orders_col.find_one({"_id": pending_food_order_id})

    return {
        "user": user,
        "room": room,
        "food": food,
        "pending_booking_id": str(pending_booking["_id"]),
        "pending_food_order_id": str(pending_food_order["_id"]),
    }


def start_server():
    cmd = [
        sys.executable,
        "-c",
        (
            "import sys; "
            "sys.path.insert(0, r'RS_MANSION'); "
            "import app as rs_app; "
            "rs_app.app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)"
        ),
    ]
    return subprocess.Popen(cmd, cwd=str(BASE_DIR.parent))


def wait_for_server(timeout=30):
    start = time.time()
    while time.time() - start < timeout:
        try:
            resp = requests.get(APP_URL, timeout=2)
            if resp.status_code < 500:
                return True
        except Exception:
            time.sleep(1)
    return False


def login(page, email, password, role):
    page.goto(f"{APP_URL}/login", wait_until="networkidle")
    page.fill("input[name='email']", email)
    page.fill("input[name='password']", password)
    page.select_option("select[name='role']", role)
    page.click("button[type='submit']")
    page.wait_for_load_state("networkidle")


def main():
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)

    data = ensure_seed_data()

    server = start_server()
    try:
        if not wait_for_server():
            raise RuntimeError("Server did not start in time.")

        with sync_playwright() as p:
            browser = p.chromium.launch()

            public = browser.new_context(viewport={"width": 1440, "height": 900})
            admin = browser.new_context(viewport={"width": 1440, "height": 900})
            user = browser.new_context(viewport={"width": 1440, "height": 900})
            manager = browser.new_context(viewport={"width": 1440, "height": 900})

            public_page = public.new_page()
            admin_page = admin.new_page()
            user_page = user.new_page()
            manager_page = manager.new_page()

            # Public pages
            public_page.goto(f"{APP_URL}/", wait_until="networkidle")
            public_page.screenshot(path=SCREEN_DIR / "index.png", full_page=True)

            public_page.goto(f"{APP_URL}/login", wait_until="networkidle")
            public_page.screenshot(path=SCREEN_DIR / "login.png", full_page=True)

            public_page.goto(f"{APP_URL}/register", wait_until="networkidle")
            public_page.screenshot(path=SCREEN_DIR / "register.png", full_page=True)

            # Admin pages
            login(admin_page, "admin@rsmansion.com", "Admin@123", "admin")
            admin_page.goto(f"{APP_URL}/admin/dashboard", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "admin_dashboard.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/rooms", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "view_rooms.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/rooms/add", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "add_room.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/rooms/edit/{data['room']['_id']}", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "edit_room.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/foods", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "food_orders.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/foods/add", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "add_food.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/foods/edit/{data['food']['_id']}", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "edit_food.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/bookings", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "booking_requests.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/food-orders", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "food_orders_admin.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/food-payments", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "food_payments.png", full_page=True)

            admin_page.goto(f"{APP_URL}/reports/occupancy", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "occupancy_report.png", full_page=True)

            # Manager/staff pages
            login(manager_page, "manager@rsmansion.com", "Manager@123", "manager")
            manager_page.goto(f"{APP_URL}/staff/dashboard", wait_until="networkidle")
            manager_page.screenshot(path=SCREEN_DIR / "staff_dashboard.png", full_page=True)

            # User pages
            login(user_page, "user@rsmansion.com", "User@123", "user")
            user_page.goto(f"{APP_URL}/user/dashboard", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "user_dashboard.png", full_page=True)

            user_page.goto(f"{APP_URL}/rooms", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "rooms.png", full_page=True)

            user_page.goto(f"{APP_URL}/rooms/book/{data['room']['_id']}", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "payment.png", full_page=True)

            user_page.goto(f"{APP_URL}/user/bookings", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "receipt.png", full_page=True)

            user_page.goto(f"{APP_URL}/food", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "food_menu.png", full_page=True)

            user_page.goto(f"{APP_URL}/user/food-orders", wait_until="networkidle")
            user_page.screenshot(path=SCREEN_DIR / "user_food_orders.png", full_page=True)

            user_page.goto(
                f"{APP_URL}/food/payment/{data['pending_food_order_id']}", wait_until="networkidle"
            )
            user_page.screenshot(path=SCREEN_DIR / "food_payment.png", full_page=True)

            # Error pages
            public_page.goto(f"{APP_URL}/does-not-exist", wait_until="networkidle")
            public_page.screenshot(path=SCREEN_DIR / "404.png", full_page=True)

            admin_page.goto(f"{APP_URL}/admin/rooms/edit/invalid-id", wait_until="networkidle")
            admin_page.screenshot(path=SCREEN_DIR / "500.png", full_page=True)

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()


if __name__ == "__main__":
    main()
