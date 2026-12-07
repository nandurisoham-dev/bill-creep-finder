from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
import json
import os
import smtplib
from urllib import parse, request
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from dotenv import load_dotenv
from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import Session, declarative_base

load_dotenv()

ACCESS_TOKEN_EXPIRY = 15
REFRESH_TOKEN_EXPIRY = 7 * 24 * 60
SECRET_KEY = os.getenv("SECRET_KEY") or "dev-only-secret-key"
ALGORITHM = "HS256"

SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM") or SMTP_USER

SMS_PROVIDER = (os.getenv("SMS_PROVIDER") or "").strip().lower()
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "")
FAST2SMS_API_KEY = os.getenv("FAST2SMS_API_KEY", "")

ph = PasswordHasher()

DEFAULT_DB_PATH = "/app/data/bill_creep.db" if os.path.isdir("/app/data") or os.name != "nt" else os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "data", "bill_creep.db")
DB_PATH = os.getenv("DB_PATH") or DEFAULT_DB_PATH
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DB_PATH}"
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)

Base = declarative_base()


class Users(Base):
    __tablename__ = "users"

    user_id = Column(Integer, primary_key=True)
    user_name = Column(String, unique=True)
    password = Column(String)
    user_role = Column(String, default="user")


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_name = Column(String)
    name = Column(String)
    category = Column(String, default="Subscription")
    payment_method = Column(String, default="UPI AutoPay")
    promo_price = Column(Float, nullable=True)
    standard_price = Column(Float, nullable=True)
    promo_days_left = Column(Integer, nullable=True)
    promo_ends_on = Column(Date, nullable=True)
    status = Column(String, default="Active")
    created_at = Column(DateTime, default=datetime.now)


class Bill(Base):
    __tablename__ = "bills"

    id = Column(Integer, primary_key=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id"))
    billing_month = Column(String)
    total_amount = Column(Float)
    created_at = Column(DateTime, default=datetime.now)


class BillItem(Base):
    __tablename__ = "bill_items"

    id = Column(Integer, primary_key=True)
    bill_id = Column(Integer, ForeignKey("bills.id"))
    label = Column(String)
    amount = Column(Float)


class SmsAlert(Base):
    __tablename__ = "sms_alerts"

    id = Column(Integer, primary_key=True)
    user_name = Column(String, unique=True)
    phone = Column(String, default="")
    enabled = Column(Boolean, default=False)
    email = Column(String, default="")
    email_enabled = Column(Boolean, default=False)
    min_hike_amount = Column(Float, default=50.0)


Base.metadata.create_all(engine)


def _clamp_score(val: float) -> int:
    return max(0, min(100, round(val)))


def _compute_promo_days_left(sub: Subscription) -> int | None:
    today = datetime.now(timezone.utc).date()
    if sub.promo_ends_on is not None:
        return max(0, (sub.promo_ends_on - today).days)
    return sub.promo_days_left


def send_hike_email(
    to_email: str,
    sub_name: str,
    billing_month: str,
    previous_amount: float,
    new_amount: float,
    hike: float,
):
    if not (SMTP_HOST and SMTP_USER and SMTP_PASS and to_email):
        return False

    msg = EmailMessage()
    msg["Subject"] = f"Bill Creep Alert: {sub_name} increased by Rs.{hike:.2f}"
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg.set_content(
        f"Hi,\n\n"
        f"Your bill for '{sub_name}' ({billing_month or 'current cycle'}) increased.\n"
        f"Previous bill: Rs.{previous_amount:.2f}\n"
        f"New bill: Rs.{new_amount:.2f}\n"
        f"Hike: Rs.{hike:.2f}\n"
    )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception:
        return False


def send_hike_sms(
    to_phone: str,
    sub_name: str,
    previous_amount: float,
    new_amount: float,
    hike: float,
):
    clean_phone = (to_phone or "").strip()
    if not clean_phone or not SMS_PROVIDER:
        return False

    text = (
        f"Bill Creep Alert: {sub_name} rose from Rs.{previous_amount:.2f} "
        f"to Rs.{new_amount:.2f} (+Rs.{hike:.2f})."
    )

    try:
        if SMS_PROVIDER == "twilio":
            if not (TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER):
                return False
            url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
            body = parse.urlencode({
                "To": clean_phone,
                "From": TWILIO_FROM_NUMBER,
                "Body": text,
            }).encode("utf-8")
            req = request.Request(url, data=body, method="POST")
            auth_mgr = request.HTTPPasswordMgrWithDefaultRealm()
            auth_mgr.add_password(None, url, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            opener = request.build_opener(request.HTTPBasicAuthHandler(auth_mgr))
            with opener.open(req, timeout=10) as resp:
                return 200 <= resp.status < 300

        if SMS_PROVIDER == "fast2sms":
            if not FAST2SMS_API_KEY:
                return False
            digits_only = clean_phone.lstrip("+")
            if digits_only.startswith("91") and len(digits_only) == 12:
                digits_only = digits_only[2:]
            url = "https://www.fast2sms.com/dev/bulkV2"
            payload = json.dumps({
                "route": "q",
                "message": text,
                "language": "english",
                "flash": 0,
                "numbers": digits_only,
            }).encode("utf-8")
            req = request.Request(
                url,
                data=payload,
                headers={
                    "authorization": FAST2SMS_API_KEY,
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with request.urlopen(req, timeout=10) as resp:
                return 200 <= resp.status < 300

        return False
    except Exception:
        return False


def create_token(username: str, token_type: str, user_role: str = "user"):
    expiry = ACCESS_TOKEN_EXPIRY if token_type == "access" else REFRESH_TOKEN_EXPIRY
    payload = {
        "username": username,
        "token_type": token_type,
        "user_role": user_role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=expiry),
    }
    return jwt.encode(payload=payload, key=SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str, token_type: str):
    if not token:
        return False
    clean_token = token.replace("Bearer ", "").strip()
    try:
        payload = jwt.decode(jwt=clean_token, key=SECRET_KEY, algorithms=[ALGORITHM])
    except Exception:
        return False
    if payload.get("token_type") == token_type:
        return payload
    return False


def register_user(user_name: str, password: str, user_role: str = "user"):
    clean_username = (user_name or "").strip().lower()
    if not clean_username or not password:
        return False
    session = Session(engine)
    existing = session.query(Users).filter_by(user_name=clean_username).first()
    if existing is not None:
        session.close()
        return False
    session.add(Users(user_name=clean_username, password=ph.hash(password), user_role=user_role))
    session.commit()
    session.close()
    return True


def verify_login(username: str, password: str):
    clean_username = (username or "").strip().lower()
    session = Session(engine)
    user = session.query(Users).filter_by(user_name=clean_username).first()
    if user is None:
        session.close()
        return False
    try:
        ph.verify(user.password, password)
    except VerifyMismatchError:
        session.close()
        return False
    role = user.user_role if user.user_role else "user"
    session.close()
    return {
        "access_token": create_token(username=clean_username, token_type="access", user_role=role),
        "refresh_token": create_token(username=clean_username, token_type="refresh", user_role=role),
    }


def refresh_tokens(refresh_token: str):
    payload = verify_token(token=refresh_token, token_type="refresh")
    if not payload:
        return False
    username = payload.get("username")
    role = payload.get("user_role", "user")
    return {
        "access_token": create_token(username=username, token_type="access", user_role=role),
        "refresh_token": create_token(username=username, token_type="refresh", user_role=role),
    }


def add_subscription(
    user_name: str,
    name: str,
    category: str = "Subscription",
    payment_method: str = "UPI AutoPay",
    promo_price: float | None = None,
    standard_price: float | None = None,
    promo_days: int | None = None,
    started_on: date | None = None,
    promo_ends_on: date | None = None,
):
    clean_name = (name or "").strip()
    if not clean_name:
        return None
    if promo_price is not None and promo_price < 0:
        return "invalid_amount"
    if standard_price is not None and standard_price < 0:
        return "invalid_amount"
    if promo_days is not None and promo_days < 0:
        return "invalid_amount"

    today = datetime.now(timezone.utc).date()
    start_date = started_on or today

    if promo_ends_on is not None:
        end_date = promo_ends_on
        promo_days_left = max(0, (end_date - today).days)
    elif promo_days is not None:
        end_date = start_date + timedelta(days=int(promo_days))
        promo_days_left = max(0, (end_date - today).days)
    else:
        end_date = None
        promo_days_left = None

    session = Session(engine)
    try:
        sub = Subscription(
            user_name=user_name,
            name=clean_name,
            category=(category or "").strip() or "Subscription",
            payment_method=(payment_method or "").strip() or "UPI AutoPay",
            promo_price=promo_price,
            standard_price=standard_price,
            promo_days_left=promo_days_left,
            promo_ends_on=end_date,
            status="Active",
            created_at=datetime.combine(start_date, datetime.min.time()),
        )
        session.add(sub)
        session.commit()
        return {
            "id": sub.id,
            "user_name": sub.user_name,
            "name": sub.name,
            "category": sub.category,
            "payment_method": sub.payment_method,
            "started_on": sub.created_at.date().isoformat() if sub.created_at else None,
            "promo_price": sub.promo_price,
            "standard_price": sub.standard_price,
            "promo_days_left": _compute_promo_days_left(sub),
            "promo_ends_on": sub.promo_ends_on.isoformat() if sub.promo_ends_on else None,
            "status": sub.status,
        }
    finally:
        session.close()


def add_bill(user_name: str, sub_id: int, billing_month: str, items: list[dict]):
    session = Session(engine)
    sub = session.query(Subscription).filter_by(id=sub_id, user_name=user_name).first()
    if sub is None:
        session.close()
        return None
    if not items:
        session.close()
        return "empty_items"
    for item in items:
        if float(item["amount"]) < 0:
            session.close()
            return "invalid_amount"

    prior_bills = (
        session.query(Bill)
        .filter_by(subscription_id=sub.id)
        .order_by(Bill.id.desc())
        .all()
    )
    previous_amount = float(prior_bills[0].total_amount) if prior_bills else None

    total_amount = round(sum(float(item["amount"]) for item in items), 2)
    bill = Bill(
        subscription_id=sub.id,
        billing_month=(billing_month or "").strip(),
        total_amount=total_amount,
    )
    session.add(bill)
    session.flush()

    saved_items = []
    for item in items:
        row = BillItem(
            bill_id=bill.id,
            label=(item["label"] or "Charge").strip(),
            amount=round(float(item["amount"]), 2),
        )
        session.add(row)
        saved_items.append({"label": row.label, "amount": row.amount})

    hike = round(total_amount - previous_amount, 2) if previous_amount is not None else 0.0
    alert = session.query(SmsAlert).filter_by(user_name=user_name).first()

    session.commit()
    if alert and previous_amount is not None:
        threshold = float(alert.min_hike_amount if alert.min_hike_amount is not None else 50.0)
        if hike >= threshold:
            if alert.email_enabled and alert.email:
                send_hike_email(
                    to_email=alert.email,
                    sub_name=sub.name,
                    billing_month=bill.billing_month,
                    previous_amount=previous_amount,
                    new_amount=total_amount,
                    hike=hike,
                )
            if alert.enabled and alert.phone:
                send_hike_sms(
                    to_phone=alert.phone,
                    sub_name=sub.name,
                    previous_amount=previous_amount,
                    new_amount=total_amount,
                    hike=hike,
                )

    result = {
        "id": bill.id,
        "subscription_id": bill.subscription_id,
        "billing_month": bill.billing_month,
        "total_amount": bill.total_amount,
        "items": saved_items,
    }
    session.close()
    return result


def analyze_subscription(sub: Subscription, bills: list[Bill]) -> dict:
    ordered_bills = sorted(bills, key=lambda b: (b.billing_month or "", b.id))
    latest_bill = ordered_bills[-1].total_amount if ordered_bills else (sub.standard_price or sub.promo_price or 0.0)
    previous_bill = ordered_bills[-2].total_amount if len(ordered_bills) >= 2 else (sub.promo_price or latest_bill)

    monthly_delta = round(latest_bill - previous_bill, 2)
    pct_hike = round(((latest_bill - previous_bill) / previous_bill) * 100, 1) if previous_bill > 0 else 0.0

    promo_gap = 0.0
    if sub.promo_price is not None and sub.standard_price is not None and sub.standard_price > sub.promo_price:
        promo_gap = round(sub.standard_price - sub.promo_price, 2)

    days_remaining = _compute_promo_days_left(sub)
    raw_leak = max(monthly_delta, 0.0) + promo_gap
    annualized_leak = round(raw_leak * 12, 2) if sub.status == "Active" else 0.0

    creep_score = 0
    if sub.status == "Active":
        hike_component = max(0.0, pct_hike) * 1.2
        promo_component = (
            25.0
            if (promo_gap > 0 and (days_remaining is None or days_remaining <= 30))
            else (10.0 if promo_gap > 0 else 0.0)
        )
        creep_score = _clamp_score(hike_component + promo_component)

    suggestion = "No major creep detected."
    if sub.status == "Cancelled":
        suggestion = "Cancelled — verify billing stops on next cycle."
    elif sub.status == "Downgraded":
        suggestion = "Downgraded — confirm lower tier reflects on next bill."
    elif promo_gap > 0:
        suggestion = f"Promo gap of Rs.{promo_gap:.2f}/mo vs standard price — consider downgrading or cancelling before renewal."
    elif monthly_delta > 0:
        suggestion = f"Billed Rs.{monthly_delta:.2f} higher than prior cycle ({pct_hike}% hike) — review add-ons."

    return {
        "id": sub.id,
        "name": sub.name,
        "category": sub.category,
        "payment_method": sub.payment_method,
        "status": sub.status,
        "promo_days_left": days_remaining,
        "promo_ends_on": sub.promo_ends_on.isoformat() if sub.promo_ends_on else None,
        "latest_bill": round(latest_bill, 2),
        "previous_bill": round(previous_bill, 2),
        "monthly_delta": monthly_delta,
        "pct_hike": pct_hike,
        "annualized_leak": annualized_leak,
        "creep_score": creep_score,
        "suggestion": suggestion,
    }


def set_subscription_action(user_name: str, sub_id: int, action: str):
    valid_actions = {"Active", "Downgraded", "Cancelled"}
    clean_action = (action or "").strip().capitalize()
    if clean_action not in valid_actions:
        return "invalid_action"

    session = Session(engine)
    sub = session.query(Subscription).filter_by(id=sub_id, user_name=user_name).first()
    if sub is None:
        session.close()
        return None

    sub.status = clean_action
    bills = session.query(Bill).filter_by(subscription_id=sub.id).all()
    session.commit()
    analyzed = analyze_subscription(sub, bills)
    session.close()
    return analyzed


def get_dashboard_data(user_name: str) -> dict:
    session = Session(engine)
    subs = session.query(Subscription).filter_by(user_name=user_name).all()
    all_bills = []
    analyzed_subs = []

    for sub in subs:
        bills = session.query(Bill).filter_by(subscription_id=sub.id).all()
        all_bills.extend(bills)
        analyzed_subs.append(analyze_subscription(sub, bills))

    analyzed_subs.sort(key=lambda item: item["creep_score"], reverse=True)

    total_monthly_spend = round(sum(s["latest_bill"] for s in analyzed_subs if s["status"] == "Active"), 2)
    total_annualized_leak = round(sum(s["annualized_leak"] for s in analyzed_subs), 2)
    top_creep_score = analyzed_subs[0]["creep_score"] if analyzed_subs else 0

    by_month = {}
    for bill in all_bills:
        month_key = bill.billing_month or "Unknown"
        by_month[month_key] = round(by_month.get(month_key, 0.0) + float(bill.total_amount or 0.0), 2)

    monthly_history = [
        {"month": m, "total_spend": amt, "creep_score": _clamp_score(amt / 25.0)}
        for m, amt in sorted(by_month.items())
    ]

    suggestions = [s["suggestion"] for s in analyzed_subs if s["status"] == "Active"][:5]
    session.close()

    return {
        "top_creep_score": top_creep_score,
        "total_monthly_spend": total_monthly_spend,
        "total_annualized_leak": total_annualized_leak,
        "subscriptions": analyzed_subs,
        "monthly_history": monthly_history,
        "suggestions": suggestions,
    }


def delete_subscription(user_name: str, sub_id: int) -> bool:
    session = Session(engine)
    sub = session.query(Subscription).filter_by(id=sub_id, user_name=user_name).first()
    if sub is None:
        session.close()
        return False

    bills = session.query(Bill).filter_by(subscription_id=sub.id).all()
    for bill in bills:
        session.query(BillItem).filter_by(bill_id=bill.id).delete()
        session.delete(bill)

    session.delete(sub)
    session.commit()
    session.close()
    return True


def update_sms_alert(
    user_name: str,
    phone: str | None = None,
    enabled: bool | None = None,
    email: str | None = None,
    email_enabled: bool | None = None,
    min_hike_amount: float | None = None,
):
    if min_hike_amount is not None and float(min_hike_amount) < 0:
        return "invalid_amount"

    session = Session(engine)
    alert = session.query(SmsAlert).filter_by(user_name=user_name).first()
    if alert is None:
        alert = SmsAlert(user_name=user_name)
        session.add(alert)

    if phone is not None:
        alert.phone = phone.strip()
    if enabled is not None:
        alert.enabled = bool(enabled)
    if email is not None:
        alert.email = email.strip()
    if email_enabled is not None:
        alert.email_enabled = bool(email_enabled)
    if min_hike_amount is not None:
        alert.min_hike_amount = float(min_hike_amount)

    session.commit()
    threshold = alert.min_hike_amount if alert.min_hike_amount is not None else 50.0
    sms_status = "ON" if alert.enabled else "OFF"
    email_status = "ON" if alert.email_enabled else "OFF"
    preview = (
        f"SMS ({sms_status}): {alert.phone or 'unconfigured'} | "
        f"Email ({email_status}): {alert.email or 'unconfigured'} | "
        f"Trigger: hike >= Rs.{threshold:.2f}"
    )
    data = {
        "user_name": alert.user_name,
        "phone": alert.phone,
        "enabled": alert.enabled,
        "email": alert.email,
        "email_enabled": alert.email_enabled,
        "min_hike_amount": threshold,
        "preview": preview,
    }
    session.close()
    return data
