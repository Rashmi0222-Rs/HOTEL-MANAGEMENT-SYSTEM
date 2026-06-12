# RS MANSION - Hotel Management System

Full-stack hotel management system built with Flask, MongoDB, Bootstrap 5, and JavaScript.

## 1. Project Structure

```
RS_MANSION/
├── app.py
├── requirements.txt
├── README.md
├── static/
│   ├── css/style.css
│   ├── js/main.js
│   ├── uploads/
│   │   ├── rooms/
│   │   ├── foods/
│   │   └── payments/
│   └── images/
│       ├── upi_qr.png
│       ├── room_placeholder.svg
│       └── food_placeholder.svg
└── templates/
    ├── base.html
    ├── index.html
    ├── login.html
    ├── register.html
    ├── admin_dashboard.html
    ├── user_dashboard.html
    ├── add_room.html
    ├── edit_room.html
    ├── add_food.html
    ├── edit_food.html
    ├── booking_requests.html
    ├── food_orders.html
    ├── payment.html
    ├── receipt.html
    ├── view_rooms.html
    ├── 404.html
    └── 500.html
```

## 2. MongoDB Compass Setup

1. Install MongoDB Community Server and MongoDB Compass.
2. Start MongoDB service locally.
3. Open Compass and connect to:
   - `mongodb://localhost:27017`
4. Create database:
   - Database name: `rs_mansion_db`
5. You can leave collections creation to the app (auto-created on insert), or pre-create:
   - `users`
   - `rooms`
   - `foods`
   - `bookings`
   - `food_orders`
   - `payments`

## 3. Installation and Run

```bash
cd RS_MANSION
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

App URL:
- `http://127.0.0.1:5000`

## 4. Default Admin Login

The app auto-creates an admin on first run:

- Email: `admin@rsmansion.com`
- Password: `Admin@123`

Override with environment variables:

- `DEFAULT_ADMIN_EMAIL`
- `DEFAULT_ADMIN_PASSWORD`

Optional env values:
- `SECRET_KEY`
- `MONGO_URI` (example: `mongodb://localhost:27017/rs_mansion_db`)
- `UPI_ID` (default: `rsmansion@upi`)

## 5. Core Features Implemented

- Secure auth: registration/login/logout, password hashing via Werkzeug.
- Role-based access: admin/user protected routes.
- Room CRUD with image upload and availability status.
- Food CRUD with image upload.
- Booking flow with check-in/check-out and total price calculation.
- UPI payment screen with QR code + screenshot upload.
- Admin approval/rejection for bookings and food orders.
- User tracking pages for bookings/orders.
- PDF receipt download for approved bookings.
- Flash messaging, form validation, and basic error pages.
