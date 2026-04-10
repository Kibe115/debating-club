from __future__ import annotations

import base64
import os
import sqlite3
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Optional

import openpyxl
import requests
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "club.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
EVENTS_FOLDER = UPLOAD_FOLDER / "events"
LEADERS_FOLDER = UPLOAD_FOLDER / "leaders"
LOGO_FILENAME = "logo.jpeg"

REGISTRATION_FEE = 50
TILL_NUMBER = "1144516"
PAYEE_DISPLAY_NAME = "Debating Club Bomet University"
ADMIN_USERNAME = "kibe"
ADMIN_PASSWORD = "kibe@123"

MPESA_ENV = os.getenv("MPESA_ENV", "sandbox")
MPESA_CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY", "")
MPESA_CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET", "")
MPESA_SHORTCODE = os.getenv("MPESA_SHORTCODE", TILL_NUMBER)
MPESA_PASSKEY = os.getenv("MPESA_PASSKEY", "")
MPESA_CALLBACK_URL = os.getenv("MPESA_CALLBACK_URL", "https://example.com/mpesa/callback")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-secret-key")
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

for folder in (UPLOAD_FOLDER, EVENTS_FOLDER, LEADERS_FOLDER):
    folder.mkdir(parents=True, exist_ok=True)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    reg_no TEXT NOT NULL,
    course TEXT NOT NULL,
    year_of_study TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    amount INTEGER NOT NULL,
    till_number TEXT NOT NULL,
    payee_name TEXT NOT NULL,
    status TEXT NOT NULL,
    merchant_request_id TEXT,
    checkout_request_id TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leaders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    phone TEXT NOT NULL,
    photo_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gallery (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    image_path TEXT,
    created_at TEXT NOT NULL
);
"""


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db() -> None:
    db = sqlite3.connect(DATABASE)
    try:
        db.executescript(SCHEMA_SQL)
        existing_admin = db.execute("SELECT id FROM admins WHERE username = ?", (ADMIN_USERNAME,)).fetchone()
        if not existing_admin:
            db.execute(
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD), now_str()),
            )
        db.commit()
    finally:
        db.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DATABASE)
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(error: Optional[BaseException]) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def logo_url() -> str:
    logo_path = UPLOAD_FOLDER / LOGO_FILENAME
    if logo_path.exists():
        return url_for("static", filename=f"uploads/{LOGO_FILENAME}")
    return "https://via.placeholder.com/240x240.png?text=BUDC+Logo"


@app.context_processor
def inject_globals():
    return {
        "logo_url": logo_url(),
        "registration_fee": REGISTRATION_FEE,
        "till_number": TILL_NUMBER,
        "payee_name": PAYEE_DISPLAY_NAME,
    }


def save_upload(file_storage, folder: Path) -> Optional[str]:
    if not file_storage or not file_storage.filename:
        return None
    filename = secure_filename(file_storage.filename)
    if not filename:
        return None
    unique_name = f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{filename}"
    file_path = folder / unique_name
    file_storage.save(file_path)
    if folder == EVENTS_FOLDER:
        return f"uploads/events/{unique_name}"
    return f"uploads/leaders/{unique_name}"


def require_admin():
    if not session.get("admin_id"):
        flash("Please log in as admin first.")
        return redirect(url_for("admin_login"))
    return None


def get_mpesa_base_url() -> str:
    return "https://sandbox.safaricom.co.ke" if MPESA_ENV == "sandbox" else "https://api.safaricom.co.ke"


def generate_mpesa_password(shortcode: str, passkey: str, timestamp: str) -> str:
    data = f"{shortcode}{passkey}{timestamp}".encode("utf-8")
    return base64.b64encode(data).decode("utf-8")


def get_mpesa_access_token() -> str:
    if not MPESA_CONSUMER_KEY or not MPESA_CONSUMER_SECRET:
        raise RuntimeError("M-Pesa consumer key and secret are missing.")
    auth = base64.b64encode(f"{MPESA_CONSUMER_KEY}:{MPESA_CONSUMER_SECRET}".encode()).decode()
    response = requests.get(
        f"{get_mpesa_base_url()}/oauth/v1/generate?grant_type=client_credentials",
        headers={"Authorization": f"Basic {auth}"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def initiate_stk_push(phone: str, member_name: str) -> dict:
    if not MPESA_PASSKEY:
        raise RuntimeError("M-Pesa passkey is missing.")

    token = get_mpesa_access_token()
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    password = generate_mpesa_password(MPESA_SHORTCODE, MPESA_PASSKEY, timestamp)
    payload = {
        "BusinessShortCode": MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerBuyGoodsOnline",
        "Amount": REGISTRATION_FEE,
        "PartyA": phone,
        "PartyB": MPESA_SHORTCODE,
        "PhoneNumber": phone,
        "CallBackURL": MPESA_CALLBACK_URL,
        "AccountReference": PAYEE_DISPLAY_NAME,
        "TransactionDesc": f"BUDC Registration Fee - {member_name}",
    }

    response = requests.post(
        f"{get_mpesa_base_url()}/mpesa/stkpush/v1/processrequest",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


@app.route("/")
def home():
    db = get_db()
    stats = {
        "member_count": db.execute("SELECT COUNT(*) AS total FROM members").fetchone()["total"],
        "paid_count": db.execute("SELECT COUNT(*) AS total FROM payments WHERE status = 'Paid'").fetchone()["total"],
        "leader_count": db.execute("SELECT COUNT(*) AS total FROM leaders").fetchone()["total"],
        "gallery_count": db.execute("SELECT COUNT(*) AS total FROM gallery").fetchone()["total"],
    }
    return render_template("home.html", title="Home", active="home", **stats)


@app.route("/register", methods=["GET", "POST"])
def register_member():
    db = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        reg_no = request.form.get("reg_no", "").strip()
        course = request.form.get("course", "").strip()
        year_of_study = request.form.get("year_of_study", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()

        if not all([full_name, reg_no, course, year_of_study, phone, email]):
            flash("Please fill in all registration fields.")
            return redirect(url_for("register_member"))

        db.execute(
            """
            INSERT INTO members (full_name, reg_no, course, year_of_study, phone, email, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (full_name, reg_no, course, year_of_study, phone, email, now_str()),
        )
        db.commit()
        flash("Member registration submitted successfully.")
        return redirect(url_for("pay_fee", member_name=full_name, phone=phone))

    return render_template("register.html", title="Register", active="register")


@app.route("/registration-fee", methods=["GET", "POST"])
def pay_fee():
    db = get_db()
    if request.method == "POST":
        member_name = request.form.get("member_name", "").strip()
        phone = request.form.get("phone", "").strip()

        if not member_name or not phone:
            flash("Please enter the member name and M-Pesa phone number.")
            return redirect(url_for("pay_fee"))

        merchant_request_id = None
        checkout_request_id = None
        status = "Pending STK Confirmation"

        try:
            response_data = initiate_stk_push(phone=phone, member_name=member_name)
            merchant_request_id = response_data.get("MerchantRequestID")
            checkout_request_id = response_data.get("CheckoutRequestID")
            flash("STK push request sent to your phone. Enter your M-Pesa PIN to complete payment.")
        except Exception:
            flash("Live STK is not yet connected. Payment record has been saved as pending. Add your Daraja credentials to activate real STK push.")

        db.execute(
            """
            INSERT INTO payments (
                member_name, phone, amount, till_number, payee_name, status,
                merchant_request_id, checkout_request_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                member_name,
                phone,
                REGISTRATION_FEE,
                TILL_NUMBER,
                PAYEE_DISPLAY_NAME,
                status,
                merchant_request_id,
                checkout_request_id,
                now_str(),
            ),
        )
        db.commit()
        return redirect(url_for("pay_fee"))

    return render_template(
        "payment.html",
        title="Registration Fee",
        active="pay",
        default_member_name=request.args.get("member_name", ""),
        default_phone=request.args.get("phone", ""),
    )


@app.route("/leaders")
def leaders_page():
    db = get_db()
    leaders = db.execute("SELECT * FROM leaders ORDER BY id DESC").fetchall()
    return render_template("leaders.html", title="Leaders", active="leaders", leaders=leaders)


@app.route("/gallery")
def gallery_page():
    db = get_db()
    photos = db.execute("SELECT * FROM gallery ORDER BY id DESC").fetchall()
    return render_template("gallery.html", title="Events Gallery", active="gallery", photos=photos)


@app.route("/club-admin-login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        admin = db.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            flash("Admin logged in successfully.")
            return redirect(url_for("admin_dashboard"))
        flash("Invalid admin credentials.")
        return redirect(url_for("admin_login"))

    return render_template("admin_login.html", title="Admin Login", active="")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("Admin logged out.")
    return redirect(url_for("home"))


@app.route("/admin")
def admin_dashboard():
    need_auth = require_admin()
    if need_auth:
        return need_auth

    db = get_db()
    members = db.execute("SELECT * FROM members ORDER BY id DESC LIMIT 15").fetchall()
    payments = db.execute("SELECT * FROM payments ORDER BY id DESC LIMIT 15").fetchall()
    stats = {
        "member_count": db.execute("SELECT COUNT(*) AS total FROM members").fetchone()["total"],
        "paid_count": db.execute("SELECT COUNT(*) AS total FROM payments WHERE status='Paid'").fetchone()["total"],
        "pending_count": db.execute("SELECT COUNT(*) AS total FROM payments WHERE status!='Paid'").fetchone()["total"],
    }
    return render_template("admin.html", title="Admin Dashboard", active="", members=members, payments=payments, **stats)


@app.route("/admin/leaders", methods=["POST"])
def add_leader():
    need_auth = require_admin()
    if need_auth:
        return need_auth

    name = request.form.get("name", "").strip()
    role = request.form.get("role", "").strip()
    phone = request.form.get("phone", "").strip()
    photo = request.files.get("photo")

    if not all([name, role, phone]):
        flash("Please fill all leader fields.")
        return redirect(url_for("admin_dashboard"))

    photo_path = save_upload(photo, LEADERS_FOLDER)
    db = get_db()
    db.execute(
        "INSERT INTO leaders (name, role, phone, photo_path, created_at) VALUES (?, ?, ?, ?, ?)",
        (name, role, phone, photo_path, now_str()),
    )
    db.commit()
    flash("Leader saved successfully.")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/gallery", methods=["POST"])
def add_gallery_photo():
    need_auth = require_admin()
    if need_auth:
        return need_auth

    title = request.form.get("title", "").strip()
    image = request.files.get("image")
    if not title or not image:
        flash("Please provide a photo title and image.")
        return redirect(url_for("admin_dashboard"))

    image_path = save_upload(image, EVENTS_FOLDER)
    db = get_db()
    db.execute(
        "INSERT INTO gallery (title, image_path, created_at) VALUES (?, ?, ?)", (title, image_path, now_str()))
    db.commit()
    flash("Event photo uploaded successfully.")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/export/members.xlsx")
def export_members_excel():
    need_auth = require_admin()
    if need_auth:
        return need_auth

    db = get_db()
    rows = db.execute("SELECT * FROM members ORDER BY id DESC").fetchall()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Members"
    sheet.append(["ID", "Full Name", "Reg No", "Course", "Year of Study", "Phone", "Email", "Created At"])
    for row in rows:
        sheet.append([
            row["id"], row["full_name"], row["reg_no"], row["course"], row["year_of_study"], row["phone"], row["email"], row["created_at"]
        ])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name="bomet_university_debating_club_members.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/admin/export/payments.xlsx")
def export_payments_excel():
    need_auth = require_admin()
    if need_auth:
        return need_auth

    db = get_db()
    rows = db.execute("SELECT * FROM payments ORDER BY id DESC").fetchall()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Payments"
    sheet.append(["ID", "Member Name", "Phone", "Amount", "Till Number", "Payee Name", "Status", "Merchant Request ID", "Checkout Request ID", "Created At"])
    for row in rows:
        sheet.append([
            row["id"], row["member_name"], row["phone"], row["amount"], row["till_number"], row["payee_name"], row["status"], row["merchant_request_id"], row["checkout_request_id"], row["created_at"]
        ])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name="bomet_university_debating_club_payments.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/mpesa/callback", methods=["POST"])
def mpesa_callback():
    data = request.get_json(silent=True) or {}
    try:
        stk_callback = data["Body"]["stkCallback"]
        checkout_request_id = stk_callback.get("CheckoutRequestID")
        result_code = stk_callback.get("ResultCode")
        status = "Paid" if str(result_code) == "0" else "Failed"
        db = get_db()
        db.execute("UPDATE payments SET status = ? WHERE checkout_request_id = ?", (status, checkout_request_id))
        db.commit()
    except Exception:
        pass
    return {"ResultCode": 0, "ResultDesc": "Accepted"}


init_db()

if __name__ == "__main__":
    app.run(debug=True)
