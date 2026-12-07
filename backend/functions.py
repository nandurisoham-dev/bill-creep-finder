from datetime import datetime, timedelta, timezone
import os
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

ph = PasswordHasher()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "app", "data", "bill_creep.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})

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
    promo_ends_on = (today + timedelta(days=int(promo_days))) if promo_days is not None else None
    promo_days_left = int(promo_days) if promo_days is not None else None

    session = Session(engine)
    sub = Subscription(
        user_name=user_name,
        name=clean_name,
        category=(category or "Subscription").strip(),
        payment_method=(payment_method or "UPI AutoPay").strip(),
        promo_price=promo_price,
        standard_price=standard_price,
        promo_days_left=promo_days_left,
        promo_ends_on=promo_ends_on,
        status="Active",
    )
    session.add(sub)
    session.commit()

    days_left = (
        max(0, (sub.promo_ends_on - datetime.now(timezone.utc).date()).days)
        if sub.promo_ends_on is not None
        else None
    )
    result = {
        "id": sub.id,
        "user_name": sub.user_name,
        "name": sub.name,
        "category": sub.category,
        "payment_method": sub.payment_method,
        "promo_price": sub.promo_price,
        "standard_price": sub.standard_price,
        "promo_days_left": days_left,
        "promo_ends_on": sub.promo_ends_on.isoformat() if sub.promo_ends_on else None,
        "status": sub.status,
    }
    session.close()
    return result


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

    session.commit()
    result = {
        "id": bill.id,
        "subscription_id": bill.subscription_id,
        "billing_month": bill.billing_month,
        "total_amount": bill.total_amount,
        "items": saved_items,
    }
    session.close()
    return result