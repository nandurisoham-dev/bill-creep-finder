from datetime import datetime, timedelta, timezone
import os
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from dotenv import load_dotenv
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, create_engine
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