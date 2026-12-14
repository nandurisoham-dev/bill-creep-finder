from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import smtplib
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
import email
import email.utils
import imaplib
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import Session, declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "bill_creep_finder.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}")

DEFAULT_CSV_CANDIDATES = [
    Path(os.getenv("PRICE_HISTORY_CSV_PATH", "")),
    BASE_DIR.parent / "datasets" / "subscription-price-history.csv",
    BASE_DIR / "datasets" / "subscription-price-history.csv",
]

SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "14"))

IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com").strip()
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
IMAP_USER = os.getenv("IMAP_USER", "").strip()
IMAP_PASS = os.getenv("IMAP_PASS", "").strip()
IMAP_MAILBOX = os.getenv("IMAP_MAILBOX", "INBOX").strip()

PROTECTED_DEFAULT_CATEGORIES = {"broadband", "utilities", "utility", "insurance", "rent", "healthcare"}
AUTONOMY_MODES = {"observe_only", "auto_draft", "auto_escalate_isolated"}

DEFAULT_USER_SUBSCRIPTIONS = [
    {
        "name": "Netflix",
        "category": "streaming",
        "billing_cycle": "monthly",
        "current_amount": 649.0,
        "previous_amount": 499.0,
        "baseline_amount": 499.0,
        "charge_count": 2,
        "change_type": "Base Tariff Hike",
        "change_evidence": "Latest billing email shows monthly plan increased from ₹499.00 to ₹649.00.",
        "sender_domain": "netflix.com",
        "status": "Hike_Detected",
        "days_ago": 3,
    },
    {
        "name": "Spotify",
        "category": "music",
        "billing_cycle": "monthly",
        "current_amount": 179.0,
        "previous_amount": 119.0,
        "baseline_amount": 119.0,
        "charge_count": 2,
        "change_type": "Promo Discount Expired",
        "change_evidence": "Introductory rate ended; billed ₹179.00 instead of ₹119.00.",
        "sender_domain": "spotify.com",
        "status": "Hike_Detected",
        "days_ago": 6,
    },
    {
        "name": "Google One",
        "category": "cloud",
        "billing_cycle": "monthly",
        "current_amount": 130.0,
        "previous_amount": 130.0,
        "baseline_amount": 130.0,
        "charge_count": 2,
        "change_type": "Unchanged Renewal",
        "change_evidence": "Consistent monthly renewal of ₹130.00 for 100 GB storage.",
        "sender_domain": "google.com",
        "status": "Active",
        "days_ago": 9,
    },
    {
        "name": "JioFiber",
        "category": "broadband",
        "billing_cycle": "monthly",
        "current_amount": 699.0,
        "previous_amount": 699.0,
        "baseline_amount": 699.0,
        "charge_count": 2,
        "change_type": "Unchanged Renewal",
        "change_evidence": "Protected broadband category billed steadily at ₹699.00/month.",
        "sender_domain": "jio.com",
        "status": "Active",
        "days_ago": 12,
    },
]

MERCHANT_CATEGORY_HINTS = {
    "netflix": "streaming",
    "hotstar": "streaming",
    "jiocinema": "streaming",
    "prime video": "streaming",
    "amazon prime": "streaming",
    "disney+": "streaming",
    "youtube": "streaming",
    "crunchyroll": "streaming",
    "apple tv": "streaming",
    "spotify": "music",
    "apple music": "music",
    "amazon music": "music",
    "jiosaavn": "music",
    "icloud": "cloud",
    "google one": "cloud",
    "dropbox": "cloud",
    "microsoft 365": "productivity",
    "notion": "productivity",
    "canva": "productivity",
    "adobe": "productivity",
    "figma": "productivity",
    "chatgpt": "ai_dev",
    "claude": "ai_dev",
    "cursor": "ai_dev",
    "github": "ai_dev",
    "lovable": "ai_dev",
    "midjourney": "ai_dev",
    "airtel": "broadband",
    "jio": "broadband",
    "jiofiber": "broadband",
    "act fibernet": "broadband",
}

ph = PasswordHasher()
Base = declarative_base()

connect_args = {"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)

_DB_WRITE_LOCK = threading.RLock()
_PRICE_HISTORY_CACHE: dict[str, list[dict[str, Any]]] | None = None
_PRICE_HISTORY_SOURCE_PATH: str | None = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def is_valid_email(value: str) -> bool:
    cleaned = (value or "").strip().lower()
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", cleaned))


def _resolve_csv_path() -> Path | None:
    for candidate in DEFAULT_CSV_CANDIDATES:
        if str(candidate) and candidate.is_file():
            return candidate
    return None


def load_price_history_catalog(force_reload: bool = False) -> dict[str, list[dict[str, Any]]]:
    global _PRICE_HISTORY_CACHE, _PRICE_HISTORY_SOURCE_PATH
    if _PRICE_HISTORY_CACHE is not None and not force_reload:
        return _PRICE_HISTORY_CACHE

    catalog: dict[str, list[dict[str, Any]]] = {}
    csv_path = _resolve_csv_path()
    if not csv_path:
        _PRICE_HISTORY_CACHE = catalog
        _PRICE_HISTORY_SOURCE_PATH = None
        return catalog

    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                service = (row.get("service") or "").strip()
                if not service:
                    continue
                try:
                    price_val = float(row.get("price") or 0.0)
                except ValueError:
                    price_val = 0.0
                entry = {
                    "service": service,
                    "plan": (row.get("plan") or "").strip(),
                    "plan_line": (row.get("plan_line") or "").strip(),
                    "price": price_val,
                    "currency": (row.get("currency") or "USD").strip().upper(),
                    "per": (row.get("per") or "month").strip().lower(),
                    "first_seen": (row.get("first_seen") or "").strip(),
                    "last_seen": (row.get("last_seen") or "").strip(),
                    "still_current": str(row.get("still_current") or "").strip().lower() == "true",
                    "evidence_url": (row.get("evidence_url") or "").strip(),
                    "mapsub_page": (row.get("mapsub_page") or "").strip(),
                }
                catalog.setdefault(service.lower(), []).append(entry)
        for key in catalog:
            catalog[key].sort(key=lambda r: (r["plan"], r["first_seen"]))
        _PRICE_HISTORY_SOURCE_PATH = str(csv_path)
    except Exception:
        catalog = {}
        _PRICE_HISTORY_SOURCE_PATH = None

    _PRICE_HISTORY_CACHE = catalog
    return catalog


def lookup_historical_price_evidence(merchant: str) -> dict[str, Any] | None:
    catalog = load_price_history_catalog()
    if not catalog or not merchant:
        return None
    m_lower = merchant.strip().lower()
    rows = catalog.get(m_lower)
    if not rows:
        for k, v in catalog.items():
            if m_lower in k or k in m_lower:
                rows = v
                break
    if not rows:
        return None

    plans: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        plans.setdefault(r["plan"] or "Standard", []).append(r)

    hikes_found: list[dict[str, Any]] = []
    for plan_name, entries in plans.items():
        if len(entries) >= 2:
            prev_row = entries[-2]
            curr_row = entries[-1]
            if curr_row["price"] > prev_row["price"] and prev_row["price"] > 0:
                pct = round(((curr_row["price"] - prev_row["price"]) / prev_row["price"]) * 100.0, 2)
                hikes_found.append(
                    {
                        "plan": plan_name,
                        "previous_price": prev_row["price"],
                        "current_price": curr_row["price"],
                        "currency": curr_row["currency"],
                        "per": curr_row["per"],
                        "pct_increase": pct,
                        "effective_from": curr_row["first_seen"],
                        "evidence_url": curr_row["evidence_url"] or curr_row["mapsub_page"],
                    }
                )

    latest = rows[-1]
    return {
        "service": latest["service"],
        "total_records": len(rows),
        "plans_tracked": len(plans),
        "documented_hikes": hikes_found,
        "mapsub_page": latest["mapsub_page"],
        "latest_evidence_url": latest["evidence_url"],
    }


def price_history_stats() -> dict[str, Any]:
    catalog = load_price_history_catalog()
    total_rows = sum(len(v) for v in catalog.values())
    return {
        "loaded": bool(catalog),
        "csv_path": _PRICE_HISTORY_SOURCE_PATH,
        "services_count": len(catalog),
        "records_count": total_rows,
    }


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    user_name = Column(String(120), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    google_sub = Column(String(255), unique=True, nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class AgentPolicy(Base):
    __tablename__ = "agent_policies"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    autonomy_mode = Column(String(40), nullable=False, default="auto_draft")
    radar_opt_in = Column(Boolean, nullable=False, default=True)
    auto_draft_disputes = Column(Boolean, nullable=False, default=True)
    hike_min_pct = Column(Float, nullable=False, default=1.0)
    refund_hike_pct = Column(Float, nullable=False, default=15.0)
    selected_senders_json = Column(Text, nullable=False, default="[]")
    protected_categories_json = Column(Text, nullable=False, default=json.dumps(sorted(PROTECTED_DEFAULT_CATEGORIES)))
    contact_email = Column(String(255), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(140), nullable=False, index=True)
    category = Column(String(80), nullable=False, default="subscription")
    payment_method = Column(String(80), nullable=False, default="Selected Billing Email")
    billing_cycle = Column(String(32), nullable=False, default="monthly")
    current_amount = Column(Float, nullable=False, default=0.0)
    previous_amount = Column(Float, nullable=True)
    baseline_amount = Column(Float, nullable=True)
    charge_count = Column(Integer, nullable=False, default=1)
    change_type = Column(String(60), nullable=False, default="Initial Baseline")
    change_evidence = Column(Text, nullable=False, default="First invoice captured from selected billing email.")
    sender_domain = Column(String(140), nullable=True)
    status = Column(String(40), nullable=False, default="Active")
    agent_paused = Column(Boolean, nullable=False, default=False)
    last_billed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class IngestedSignal(Base):
    __tablename__ = "ingested_signals"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    fingerprint = Column(String(128), unique=True, nullable=False, index=True)
    source = Column(String(60), nullable=False, default="selected_billing_email")
    sender_domain = Column(String(140), nullable=True)
    merchant = Column(String(140), nullable=True)
    amount = Column(Float, nullable=True)
    currency = Column(String(16), nullable=False, default="INR")
    raw_persisted = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class RadarSignal(Base):
    __tablename__ = "radar_signals"

    id = Column(Integer, primary_key=True, index=True)
    cohort_hash = Column(String(64), nullable=False, index=True)
    merchant_key = Column(String(120), nullable=False, index=True)
    billing_cycle = Column(String(32), nullable=False, default="monthly")
    pct_hike = Column(Float, nullable=False)
    change_type = Column(String(60), nullable=False)
    observed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class AgentAction(Base):
    __tablename__ = "agent_actions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    service_name = Column(String(140), nullable=False)
    trigger_type = Column(String(60), nullable=False)
    action_type = Column(String(60), nullable=False)
    execution_status = Column(String(40), nullable=False)
    estimated_savings = Column(Float, nullable=False, default=0.0)
    reason = Column(Text, nullable=False)
    evidence_summary = Column(Text, nullable=True)
    reasoning_trace_json = Column(Text, nullable=False, default="[]")
    draft_message = Column(Text, nullable=True)
    next_steps_json = Column(Text, nullable=False, default="[]")
    previous_sub_status = Column(String(40), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class OutboxMessage(Base):
    __tablename__ = "outbox_messages"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    action_id = Column(Integer, ForeignKey("agent_actions.id", ondelete="SET NULL"), nullable=True, index=True)
    channel = Column(String(32), nullable=False, default="dispute_draft")
    recipient = Column(String(255), nullable=True)
    subject = Column(String(255), nullable=False)
    body = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="Draft_Ready")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id = Column(Integer, ForeignKey("subscriptions.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type = Column(String(80), nullable=False, index=True)
    detail = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


def init_db() -> None:
    if DATABASE_URL.startswith("sqlite"):
        db_file = DATABASE_URL.replace("sqlite:///", "", 1)
        if db_file and not db_file.startswith(":memory:"):
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    if DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA busy_timeout=15000"))
            inspector = inspect(conn)
            tables = set(inspector.get_table_names())
            if "agent_policies" in tables:
                cols = {c["name"] for c in inspector.get_columns("agent_policies")}
                if "autonomy_mode" not in cols:
                    conn.execute(text("ALTER TABLE agent_policies ADD COLUMN autonomy_mode VARCHAR(40) DEFAULT 'auto_draft'"))
            if "agent_actions" in tables:
                cols = {c["name"] for c in inspector.get_columns("agent_actions")}
                if "reasoning_trace_json" not in cols:
                    conn.execute(text("ALTER TABLE agent_actions ADD COLUMN reasoning_trace_json TEXT DEFAULT '[]'"))
            if "users" in tables:
                cols = {c["name"] for c in inspector.get_columns("users")}
                if "google_sub" not in cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN google_sub VARCHAR(255)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub)"))
    load_price_history_catalog()


def check_db_health() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def hash_password(password: str) -> str:
    return ph.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError, Exception):
        return False


def _create_token(subject: str, token_type: str, expires_delta: timedelta) -> str:
    now = utc_now()
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=JWT_ALGORITHM)


def create_access_token(user_name: str) -> str:
    return _create_token(user_name, "access", timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))


def create_refresh_token(user_name: str) -> str:
    return _create_token(user_name, "refresh", timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS))


def decode_token(token: str, expected_type: str) -> str | None:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != expected_type:
            return None
        sub = payload.get("sub")
        return str(sub) if sub else None
    except jwt.PyJWTError:
        return None


def get_or_create_policy(db: Session, user_id: int, default_email: str | None = None) -> AgentPolicy:
    policy = db.query(AgentPolicy).filter(AgentPolicy.user_id == user_id).first()
    if not policy:
        policy = AgentPolicy(
            user_id=user_id,
            autonomy_mode="auto_draft",
            contact_email=default_email,
            updated_at=utc_now(),
        )
        db.add(policy)
        db.flush()
    elif default_email and not policy.contact_email:
        policy.contact_email = default_email
    return policy

def _build_csv_seed_items(catalog: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for idx, (_, rows) in enumerate(list(catalog.items())[:4]):
        if not rows:
            continue
        latest = rows[-1]
        prev = rows[-2] if len(rows) >= 2 else None
        curr_amt = float(latest["price"] or 0.0)
        prev_amt = float(prev["price"]) if prev and prev["price"] > 0 else None
        has_hike = prev_amt is not None and curr_amt > prev_amt

        service_name = latest["service"]
        cycle = "yearly" if "year" in latest["per"] else ("weekly" if "week" in latest["per"] else "monthly")
        items.append(
            {
                "name": service_name,
                "category": _infer_category(service_name),
                "billing_cycle": cycle,
                "current_amount": curr_amt,
                "previous_amount": prev_amt if has_hike else curr_amt,
                "baseline_amount": prev_amt if prev_amt is not None else curr_amt,
                "charge_count": 2 if prev_amt is not None else 1,
                "change_type": "Base Tariff Hike" if has_hike else "Unchanged Renewal",
                "change_evidence": (
                    f"CSV history ({latest['plan'] or 'Standard'}): {latest['currency']} {prev_amt:.2f} -> {latest['currency']} {curr_amt:.2f} (from {latest['first_seen'] or 'catalog'})."
                    if has_hike
                    else f"CSV history ({latest['plan'] or 'Standard'}): {latest['currency']} {curr_amt:.2f}/{cycle}."
                ),
                "sender_domain": None,
                "status": "Hike_Detected" if has_hike else "Active",
                "days_ago": 3 + idx * 3,
            }
        )
    return items

def seed_default_subscriptions_for_user(db: Session, user_id: int) -> int:
    return 0


def policy_to_dict(policy: AgentPolicy) -> dict[str, Any]:
    try:
        protected = json.loads(policy.protected_categories_json or "[]")
    except Exception:
        protected = sorted(PROTECTED_DEFAULT_CATEGORIES)
    try:
        senders = json.loads(policy.selected_senders_json or "[]")
    except Exception:
        senders = []
    mode = policy.autonomy_mode if policy.autonomy_mode in AUTONOMY_MODES else "auto_draft"
    return {
        "autonomy_mode": mode,
        "radar_opt_in": bool(policy.radar_opt_in),
        "auto_draft_disputes": bool(policy.auto_draft_disputes),
        "hike_min_pct": float(policy.hike_min_pct),
        "refund_hike_pct": float(policy.refund_hike_pct),
        "selected_senders": senders,
        "protected_categories": protected,
        "contact_email": policy.contact_email,
        "updated_at": iso_z(policy.updated_at),
    }


def build_forwarding_alias(user_id: int) -> str:
    digest = hashlib.sha256(f"bill-creep-finder:{user_id}".encode("utf-8")).hexdigest()[:12]
    return f"bills+{digest}@creepfinder.in"


def _infer_category(merchant: str, explicit_category: str | None = None) -> str:
    if explicit_category and explicit_category.strip().lower() != "subscription":
        return explicit_category.strip().lower()
    lower = merchant.lower()
    for key, cat in MERCHANT_CATEGORY_HINTS.items():
        if key in lower:
            return cat
    return "subscription"


def _get_server_llm_key() -> str:
    return (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()


def _ai_extract_invoice(
    *,
    subject: str | None,
    raw_text: str | None,
    merchant_hint: str | None,
    amount_hint: float | None,
) -> dict[str, Any] | None:
    key = _get_server_llm_key()
    if not key:
        return None

    base_url = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
    model = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
    prompt_blob = "\n".join(
        x
        for x in [
            f"Subject: {subject}" if subject else "",
            f"Merchant hint: {merchant_hint}" if merchant_hint else "",
            f"Amount hint: {amount_hint}" if amount_hint is not None else "",
            f"Invoice snippet: {(raw_text or '')[:1500]}",
        ]
        if x
    )

    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "Extract Indian billing invoice fields as JSON with keys: "
                    "merchant (string), amount (number or null), currency (string, default INR), "
                    "billing_cycle (monthly|yearly|quarterly|weekly), change_driver "
                    "(Base Tariff Hike|Promo Discount Expired|GST / Tax Surcharge|Add-on Fee Creep|Standard Renewal), "
                    "evidence_note (short factual reason string)."
                ),
            },
            {"role": "user", "content": prompt_blob},
        ],
    }

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        merchant = str(parsed.get("merchant") or "").strip()
        if not merchant:
            return None
        amt = parsed.get("amount")
        return {
            "merchant": merchant,
            "amount": float(amt) if amt is not None else amount_hint,
            "currency": str(parsed.get("currency") or "INR").upper(),
            "billing_cycle": str(parsed.get("billing_cycle") or "monthly").lower(),
            "change_driver": str(parsed.get("change_driver") or "Standard Renewal"),
            "evidence_note": str(parsed.get("evidence_note") or "").strip(),
            "category": _infer_category(merchant),
            "parsed_with": f"server_llm:{model}",
        }
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, TypeError):
        return None


def parse_invoice_metadata(
    *,
    subject: str | None = None,
    raw_text: str | None = None,
    merchant: str | None = None,
    amount: float | None = None,
    currency: str | None = "INR",
    billing_cycle: str | None = "monthly",
) -> dict[str, Any]:
    if subject or raw_text:
        ai_result = _ai_extract_invoice(
            subject=subject,
            raw_text=raw_text,
            merchant_hint=merchant,
            amount_hint=amount,
        )
        if ai_result:
            return ai_result

    combined = " ".join(part for part in [merchant or "", subject or "", raw_text or ""] if part).strip()

    resolved_merchant = (merchant or "").strip()
    if not resolved_merchant and combined:
        match = re.search(
            r"\b(?:for|from|at|to)\s+([A-Za-z0-9][A-Za-z0-9 ._-]{1,35})",
            combined,
            re.IGNORECASE,
        )
        if match:
            candidate = re.split(
                r"\b(?:subscription|invoice|receipt|renewal|plan|via|on|dated|inr|rs)\b",
                match.group(1),
                flags=re.IGNORECASE,
            )[0].strip(" .,-")
            if candidate:
                resolved_merchant = candidate.title()
        if not resolved_merchant:
            stop = {"rs", "inr", "invoice", "receipt", "paid", "alert", "tax", "gst", "renewal", "subscription", "monthly"}
            words = [w for w in re.findall(r"[A-Za-z0-9.+-]+", combined) if w.lower() not in stop and not w.replace(".", "").isdigit()]
            resolved_merchant = " ".join(words[:2]).title() if words else "Unknown Biller"

    resolved_amount = amount
    if resolved_amount is None and combined:
        amt_match = re.search(r"(?:₹|rs\.?|inr)\s*([0-9]+(?:\.[0-9]{1,2})?)", combined, re.IGNORECASE)
        if not amt_match:
            amt_match = re.search(r"\b([0-9]+(?:\.[0-9]{1,2})?)\s*(?:inr|rs)\b", combined, re.IGNORECASE)
        if amt_match:
            resolved_amount = float(amt_match.group(1))

    lower_blob = combined.lower()
    resolved_cycle = (billing_cycle or "monthly").strip().lower()
    if any(k in lower_blob for k in ("annual", "yearly", "per year", "/yr", "365 days")):
        resolved_cycle = "yearly"
    elif any(k in lower_blob for k in ("weekly", "per week", "/wk", "7 days")):
        resolved_cycle = "weekly"
    elif any(k in lower_blob for k in ("quarterly", "3 months")):
        resolved_cycle = "quarterly"

    change_driver = "Standard Renewal"
    evidence_note = ""
    if any(k in lower_blob for k in ("promo", "introductory", "offer ended", "discount expired", "trial ended")):
        change_driver = "Promo Discount Expired"
        evidence_note = "Invoice indicates promotional or introductory discount period ended."
    elif any(k in lower_blob for k in ("gst", "tax", "cess", "surcharge", "convenience fee")):
        change_driver = "GST / Tax Surcharge"
        evidence_note = "Invoice references updated GST, tax, or surcharge component."
    elif any(k in lower_blob for k in ("add-on", "extra screen", "storage upgrade", "seat")):
        change_driver = "Add-on Fee Creep"
        evidence_note = "Invoice includes an add-on or capacity tier charge."
    elif any(k in lower_blob for k in ("price revision", "tariff", "new price", "revised", "hike", "increase")):
        change_driver = "Base Tariff Hike"
        evidence_note = "Invoice reflects a revised base subscription tariff."

    return {
        "merchant": resolved_merchant,
        "amount": resolved_amount,
        "currency": (currency or "INR").upper(),
        "billing_cycle": resolved_cycle,
        "change_driver": change_driver,
        "evidence_note": evidence_note,
        "category": _infer_category(resolved_merchant),
        "parsed_with": "heuristic",
    }

def _extract_email_text(msg: email.message.Message) -> str:
    if msg.is_multipart():
        parts: list[str] = []
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            if ctype in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    text_part = payload.decode(charset, errors="replace")
                    if ctype == "text/html":
                        text_part = re.sub(r"<[^>]+>", " ", text_part)
                    parts.append(re.sub(r"\s+", " ", text_part).strip())
        return "\n".join(p for p in parts if p)
    payload = msg.get_payload(decode=True)
    if not payload:
        return ""
    charset = msg.get_content_charset() or "utf-8"
    raw = payload.decode(charset, errors="replace")
    if msg.get_content_type() == "text/html":
        raw = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def scan_email_for_subscriptions(db: Session, user_id: int, max_messages: int = 100) -> dict[str, Any]:
    if not IMAP_USER or not IMAP_PASS:
        return {
            "scanned": False,
            "reason": "IMAP_USER or IMAP_PASS is not configured",
            "ingested_count": 0,
        }

    policy = get_or_create_policy(db, user_id)
    try:
        selected_senders = [s.strip().lower() for s in json.loads(policy.selected_senders_json or "[]") if s.strip()]
    except Exception:
        selected_senders = []

    ingested = 0
    matched = 0

    client = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, timeout=15)
    try:
        try:
            client.login(IMAP_USER, IMAP_PASS)
        except imaplib.IMAP4.error as exc:
            return {
                "scanned": False,
                "reason": f"IMAP authentication failed: {exc}",
                "ingested_count": 0,
            }

        status, _ = client.select(IMAP_MAILBOX, readonly=True)
        if status != "OK":
            return {"scanned": False, "reason": f"Could not open mailbox {IMAP_MAILBOX}", "ingested_count": 0}

        _, data = client.search(None, "ALL")
        msg_ids = (data[0] or b"").split()[-max_messages:]

        for mid in reversed(msg_ids):
            _, msg_data = client.fetch(mid, "(RFC822)")
            raw_bytes = None
            for item in msg_data or []:
                if isinstance(item, tuple) and len(item) >= 2:
                    raw_bytes = item[1]
                    break
            if not raw_bytes:
                continue

            parsed_msg = email.message_from_bytes(raw_bytes)
            sender = str(email.utils.parseaddr(parsed_msg.get("From", ""))[1] or "").strip().lower()
            subject = str(parsed_msg.get("Subject") or "").strip()
            body_text = _extract_email_text(parsed_msg)
            haystack = f"{sender} {subject} {body_text}".lower()

            sender_ok = not selected_senders or any(s in sender for s in selected_senders)
            billing_ok = any(
                kw in haystack
                for kw in (
                    "invoice",
                    "receipt",
                    "subscription",
                    "renewal",
                    "autopay",
                    "mandate",
                    "inr",
                    "₹",
                    "rs.",
                    "google",
                    "gemini",
                    "plan",
                    "payment",
                    "charged",
                    "billing",
                    "membership",
                )
            )
            if not (sender_ok and billing_ok):
                continue

            matched += 1
            res = ingest_billing_email(
                db,
                user_id,
                {
                    "sender": sender,
                    "subject": subject,
                    "raw_text": body_text[:3500],
                    "currency": "INR",
                },
            )
            print(f"IMAP MATCH: sender={sender} subject={subject!r} result={res}", flush=True)
            if res.get("accepted") and not res.get("deduplicated"):
                ingested += 1
    finally:
        try:
            client.logout()
        except Exception:
            pass

    return {
        "scanned": True,
        "mailbox": IMAP_MAILBOX,
        "matched_messages": matched,
        "ingested_count": ingested,
    }

def _monthly_equivalent(amount: float, billing_cycle: str) -> float:
    amt = float(amount or 0.0)
    cycle = (billing_cycle or "monthly").lower()
    if cycle == "yearly":
        return amt / 12.0
    if cycle == "quarterly":
        return amt / 3.0
    if cycle == "weekly":
        return amt * (52.0 / 12.0)
    return amt


def _try_dispatch_smtp(recipient: str | None, subject: str, body: str) -> tuple[bool, str]:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    if not host or not sender or not recipient:
        return False, "SMTP not configured; kept in Outbox as Draft_Ready"
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "").strip()
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, port, timeout=8) as server:
            server.starttls()
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return True, f"Dispatched via SMTP to {recipient}"
    except Exception as exc:
        return False, f"SMTP dispatch fallback ({exc}); stored in Outbox"


def _record_radar_signal_if_opted_in(
    db: Session,
    user_id: int,
    policy: AgentPolicy,
    *,
    merchant: str,
    billing_cycle: str,
    pct_hike: float,
    change_type: str,
    now: datetime,
) -> None:
    if not policy.radar_opt_in or pct_hike <= 0:
        return
    merchant_key = merchant.strip().lower()
    cohort_hash = hashlib.sha256(f"radar:{user_id}:{merchant_key}:{now.strftime('%Y-%m')}".encode()).hexdigest()
    existing = db.query(RadarSignal).filter(RadarSignal.cohort_hash == cohort_hash).first()
    if existing:
        existing.pct_hike = pct_hike
        existing.change_type = change_type
        existing.observed_at = now
        return
    db.add(
        RadarSignal(
            cohort_hash=cohort_hash,
            merchant_key=merchant_key,
            billing_cycle=billing_cycle,
            pct_hike=pct_hike,
            change_type=change_type,
            observed_at=now,
        )
    )


def get_radar_verdict(db: Session, sub: Subscription, policy: AgentPolicy) -> dict[str, Any]:
    hist = lookup_historical_price_evidence(sub.name)
    hist_hike = hist["documented_hikes"][-1] if (hist and hist.get("documented_hikes")) else None

    if not policy.radar_opt_in:
        return {
            "enabled": False,
            "scope": "Radar Opt-Out",
            "peer_count": 0,
            "median_hike_pct": 0.0,
            "historical_benchmark": hist_hike,
            "summary": "Opt in to Price-Change Radar to compare this bill against anonymized Indian cohorts.",
        }

    hike_pct = 0.0
    if sub.previous_amount and sub.previous_amount > 0 and sub.current_amount > sub.previous_amount:
        hike_pct = round(((float(sub.current_amount) - float(sub.previous_amount)) / float(sub.previous_amount)) * 100.0, 2)

    if hike_pct <= 0:
        return {
            "enabled": True,
            "scope": "Stable Bill",
            "peer_count": 0,
            "median_hike_pct": 0.0,
            "historical_benchmark": hist_hike,
            "summary": "No price increase detected on the latest billing email.",
        }

    cutoff = utc_now() - timedelta(days=90)
    peers = (
        db.query(RadarSignal)
        .filter(
            RadarSignal.merchant_key == sub.name.strip().lower(),
            RadarSignal.observed_at >= cutoff,
        )
        .all()
    )
    matching_peers = [p for p in peers if abs(float(p.pct_hike) - hike_pct) <= 5.0]
    peer_count = len(matching_peers)
    median_pct = round(sum(float(p.pct_hike) for p in matching_peers) / peer_count, 1) if peer_count else hike_pct

    hist_note = ""
    if hist_hike:
        hist_note = (
            f" Historical dataset also documents a {hist_hike['pct_increase']}% hike on "
            f"{sub.name} ({hist_hike['plan']}) effective {hist_hike['effective_from']}."
        )

    if peer_count >= 2 or hist_hike:
        return {
            "enabled": True,
            "scope": "Cohort-Wide Hike",
            "peer_count": peer_count,
            "median_hike_pct": median_pct,
            "historical_benchmark": hist_hike,
            "summary": f"Affecting other customers: {peer_count} opted-in accounts saw a ~{median_pct}% hike on {sub.name}.{hist_note}",
        }
    return {
        "enabled": True,
        "scope": "Isolated Hike",
        "peer_count": peer_count,
        "median_hike_pct": median_pct,
        "historical_benchmark": hist_hike,
        "summary": f"Isolated to your account so far ({sub.change_type}) — no widespread cohort hike recorded.",
    }


def _upsert_bill_from_invoice(
    db: Session,
    user_id: int,
    policy: AgentPolicy,
    *,
    merchant: str,
    amount: float | None,
    billing_cycle: str,
    change_driver: str,
    evidence_note: str,
    sender_domain: str | None,
    category: str | None,
    now: datetime,
) -> tuple[Subscription, str]:
    sub = (
        db.query(Subscription)
        .filter(Subscription.user_id == user_id, Subscription.name.ilike(merchant))
        .first()
    )
    resolved_cat = _infer_category(merchant, category)
    if not sub:
        amt = float(amount if amount is not None else 0.0)
        sub = Subscription(
            user_id=user_id,
            name=merchant,
            category=resolved_cat,
            payment_method="Selected Billing Email",
            billing_cycle=billing_cycle,
            current_amount=amt,
            previous_amount=None,
            baseline_amount=amt if amt > 0 else None,
            charge_count=1,
            change_type="Initial Baseline",
            change_evidence=evidence_note or f"Baseline invoice recorded at ₹{amt:.2f}/{billing_cycle}.",
            sender_domain=sender_domain,
            status="Active",
            agent_paused=False,
            last_billed_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(sub)
        db.flush()
        return sub, "created"

    amt = float(amount if amount is not None else sub.current_amount)
    prev = float(sub.current_amount or 0.0)
    if amt > 0 and prev > 0 and abs(amt - prev) > 1e-6:
        sub.previous_amount = prev
        delta = round(amt - prev, 2)
        pct = round((delta / prev) * 100.0, 2)
        if delta > 0:
            resolved_driver = change_driver if change_driver != "Standard Renewal" else "Unannounced Rate Hike"
            sub.change_type = resolved_driver
            detail_reason = f" {evidence_note}" if evidence_note else ""
            sub.change_evidence = (
                f"Invoice jumped from ₹{prev:.2f} to ₹{amt:.2f} (+₹{delta:.2f} / +{pct}%).{detail_reason}"
            )
            _record_radar_signal_if_opted_in(
                db,
                user_id,
                policy,
                merchant=sub.name,
                billing_cycle=billing_cycle or sub.billing_cycle,
                pct_hike=pct,
                change_type=resolved_driver,
                now=now,
            )
        else:
            sub.change_type = "Price Reduction"
            sub.change_evidence = f"Invoice decreased from ₹{prev:.2f} to ₹{amt:.2f} (-₹{abs(delta):.2f})."
    else:
        sub.change_type = "Unchanged Renewal"
        sub.change_evidence = f"Matched prior invoice amount of ₹{amt:.2f}/{billing_cycle or sub.billing_cycle}."

    if amt > 0:
        if sub.baseline_amount is None:
            sub.baseline_amount = amt
        sub.current_amount = amt
    sub.charge_count = int(sub.charge_count or 0) + 1
    sub.billing_cycle = billing_cycle or sub.billing_cycle
    if sender_domain:
        sub.sender_domain = sender_domain
    if resolved_cat != "subscription":
        sub.category = resolved_cat
    if sub.status == "Cancelled":
        sub.status = "Active"
    sub.last_billed_at = now
    sub.updated_at = now
    return sub, "updated"


def run_autonomous_cycle(db: Session, user_id: int) -> dict[str, Any]:
    with _DB_WRITE_LOCK:
        now = utc_now()
        policy = get_or_create_policy(db, user_id)
        mode = policy.autonomy_mode if policy.autonomy_mode in AUTONOMY_MODES else "auto_draft"
        try:
            protected_cats = {c.strip().lower() for c in json.loads(policy.protected_categories_json or "[]")}
        except Exception:
            protected_cats = set(PROTECTED_DEFAULT_CATEGORIES)

        subs = db.query(Subscription).filter(Subscription.user_id == user_id).order_by(Subscription.id.asc()).all()
        active_subs = [s for s in subs if s.status not in {"Cancelled"}]

        findings: list[dict[str, Any]] = []
        created_actions: list[dict[str, Any]] = []

        for sub in active_subs:
            if sub.agent_paused:
                continue

            is_protected = (sub.category or "").strip().lower() in protected_cats
            hike_pct = 0.0
            hike_delta = 0.0
            if sub.previous_amount and sub.previous_amount > 0 and sub.current_amount > sub.previous_amount:
                hike_delta = float(sub.current_amount) - float(sub.previous_amount)
                hike_pct = round((hike_delta / float(sub.previous_amount)) * 100.0, 2)

            if hike_delta <= 0 or hike_pct < float(policy.hike_min_pct) or is_protected:
                continue

            annual_hike_cost = round(_monthly_equivalent(hike_delta, sub.billing_cycle) * 12.0, 2)
            radar = get_radar_verdict(db, sub, policy)
            is_isolated = radar["scope"] == "Isolated Hike"
            desired_action = "refund_and_downgrade" if hike_pct >= float(policy.refund_hike_pct) else "dispute_hike"

            trace = [
                f"1. OBSERVE: Parsed {sub.name} billing email ({sub.sender_domain or 'selected source'}) & discarded raw email text.",
                f"2. DIFF: Prior ₹{sub.previous_amount:.2f} -> New ₹{sub.current_amount:.2f} (+₹{hike_delta:.2f} / +{hike_pct}%, ₹{annual_hike_cost:.2f}/yr). Driver: {sub.change_type}.",
                f"3. RADAR: {radar['scope']} ({radar['summary']})",
            ]

            reason = (
                f"{sub.name} increased by {hike_pct}% (+₹{hike_delta:.2f}/{sub.billing_cycle}, "
                f"₹{annual_hike_cost:.2f}/yr). Driver: {sub.change_type}. Radar: {radar['scope']}."
            )

            findings.append(
                {
                    "subscription_id": sub.id,
                    "service_name": sub.name,
                    "hike_pct": hike_pct,
                    "annual_hike_cost": annual_hike_cost,
                    "radar_scope": radar["scope"],
                    "reason": reason,
                }
            )

            existing = (
                db.query(AgentAction)
                .filter(
                    AgentAction.user_id == user_id,
                    AgentAction.subscription_id == sub.id,
                    AgentAction.trigger_type == "bill_creep_hike",
                    AgentAction.execution_status.in_(["Draft_Ready", "Flagged", "Escalated"]),
                )
                .first()
            )
            if existing:
                continue

            recipient = policy.contact_email or f"billing@{sub.sender_domain or 'merchant.com'}"
            subject_line = f"Bill Creep Dispute — {sub.name} (+₹{hike_delta:.2f} / +{hike_pct}%)"
            draft_msg = (
                f"Subject: Billing Increase Inquiry — {sub.name} (₹{sub.previous_amount:.2f} to ₹{sub.current_amount:.2f})\n\n"
                f"Hi {sub.name} Billing Support,\n"
                f"My latest {sub.billing_cycle} invoice increased from ₹{sub.previous_amount:.2f} to ₹{sub.current_amount:.2f} "
                f"(+₹{hike_delta:.2f} / +{hike_pct}%, adding ₹{annual_hike_cost:.2f}/year).\n"
                f"Detected cause: {sub.change_type}. {sub.change_evidence}\n"
                f"Please clarify why this increase was applied and restore my prior rate or confirm downgrade options."
            )

            if mode == "observe_only":
                exec_status = "Flagged"
                outbox_status = None
                trace.append("4. ACT (Observe-Only Policy): Flagged hike without modifying status or drafting outreach.")
            elif mode == "auto_escalate_isolated" and is_isolated:
                sent_ok, smtp_note = _try_dispatch_smtp(recipient, subject_line, draft_msg)
                exec_status = "Escalated" if sent_ok else "Draft_Ready"
                outbox_status = "Sent" if sent_ok else "Draft_Ready"
                trace.append(f"4. ACT (Auto-Escalate Isolated Hike): {smtp_note}.")
            else:
                if policy.auto_draft_disputes:
                    exec_status = "Draft_Ready"
                    outbox_status = "Draft_Ready"
                    trace.append(f"4. ACT (Auto-Draft Policy): Prepared dispute draft in Outbox for {recipient}.")
                else:
                    exec_status = "Flagged"
                    outbox_status = None
                    trace.append("4. ACT (Flag Policy): Flagged hike for manual review.")

            steps = [
                f"Verify invoice evidence: {sub.change_evidence}",
                f"Radar verdict ({radar['scope']}): {radar['summary']}",
                f"Review or send the prepared dispute email to {recipient}.",
            ]

            prev_status = sub.status
            if mode != "observe_only":
                sub.status = "Hike_Detected"
                sub.updated_at = now

            action_row = AgentAction(
                user_id=user_id,
                subscription_id=sub.id,
                service_name=sub.name,
                trigger_type="bill_creep_hike",
                action_type=desired_action,
                execution_status=exec_status,
                estimated_savings=annual_hike_cost,
                reason=reason,
                evidence_summary=sub.change_evidence,
                reasoning_trace_json=json.dumps(trace),
                draft_message=draft_msg,
                next_steps_json=json.dumps(steps),
                previous_sub_status=prev_status,
                created_at=now,
                updated_at=now,
            )
            db.add(action_row)
            db.flush()

            if outbox_status:
                db.add(
                    OutboxMessage(
                        user_id=user_id,
                        action_id=action_row.id,
                        channel="dispute_draft",
                        recipient=recipient,
                        subject=subject_line,
                        body=draft_msg,
                        status=outbox_status,
                        created_at=now,
                    )
                )

            db.add(
                AuditLog(
                    user_id=user_id,
                    subscription_id=sub.id,
                    event_type="AGENT_REASONING_COMPLETED",
                    detail=" | ".join(trace),
                    created_at=now,
                )
            )
            created_actions.append(action_to_dict(action_row))

        db.commit()
        return {
            "autonomy_mode": mode,
            "evaluated_bills": len(active_subs),
            "findings": findings,
            "actions": created_actions,
        }


def ingest_billing_email(
    db: Session,
    user_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with _DB_WRITE_LOCK:
        now = utc_now()
        policy = get_or_create_policy(db, user_id)
        try:
            allowed_senders = {s.strip().lower() for s in json.loads(policy.selected_senders_json or "[]") if s.strip()}
        except Exception:
            allowed_senders = set()

        sender = (payload.get("sender") or "").strip().lower()
        sender_domain = sender.split("@")[-1] if "@" in sender else (sender or None)
        if allowed_senders and sender and sender not in allowed_senders and (sender_domain not in allowed_senders):
            db.add(
                AuditLog(
                    user_id=user_id,
                    subscription_id=None,
                    event_type="UNSELECTED_SENDER_SKIPPED",
                    detail=f"Ignored email from '{sender}' (not in user's selected billing email sources).",
                    created_at=now,
                )
            )
            db.commit()
            return {"accepted": False, "reason": "Sender not in selected billing sources", "raw_persisted": False}

        parsed = parse_invoice_metadata(
            subject=payload.get("subject"),
            raw_text=payload.get("raw_text"),
            merchant=payload.get("merchant"),
            amount=payload.get("amount"),
            currency=payload.get("currency") or "INR",
            billing_cycle=payload.get("billing_cycle") or "monthly",
        )

        raw_digest = hashlib.sha256((payload.get("raw_text") or "").encode("utf-8")).hexdigest()[:16]
        subj_clean = (payload.get("subject") or "").strip().lower()
        fp = hashlib.sha256(
            f"email:{user_id}:{sender or ''}:{parsed['merchant'].lower()}:{parsed['amount']}:{parsed['currency']}:{parsed['billing_cycle']}:{subj_clean}:{raw_digest}".encode("utf-8")
        ).hexdigest()

        dedup_window = now - timedelta(minutes=5)
        recent_dup = (
            db.query(IngestedSignal)
            .filter(
                IngestedSignal.user_id == user_id,
                IngestedSignal.fingerprint == fp,
                IngestedSignal.created_at >= dedup_window,
            )
            .first()
        )
        if recent_dup:
            return {"accepted": True, "deduplicated": True, "raw_persisted": False}

        existing_fp = db.query(IngestedSignal).filter(IngestedSignal.fingerprint == fp).first()
        if existing_fp:
            fp = hashlib.sha256(f"{fp}:{now.timestamp()}".encode("utf-8")).hexdigest()

        db.add(
            IngestedSignal(
                user_id=user_id,
                fingerprint=fp,
                source="selected_billing_email",
                sender_domain=sender_domain,
                merchant=parsed["merchant"],
                amount=parsed["amount"],
                currency=parsed["currency"],
                raw_persisted=False,
                created_at=now,
            )
        )

        sub, mode = _upsert_bill_from_invoice(
            db,
            user_id,
            policy,
            merchant=parsed["merchant"],
            amount=parsed["amount"],
            billing_cycle=parsed["billing_cycle"],
            change_driver=parsed["change_driver"],
            evidence_note=parsed["evidence_note"],
            sender_domain=sender_domain,
            category=parsed["category"],
            now=now,
        )

        db.add(
            AuditLog(
                user_id=user_id,
                subscription_id=sub.id,
                event_type="INVOICE_COMPARED_RAW_DISCARDED",
                detail=(
                    f"Compared {sub.name} ({parsed['currency']} {sub.current_amount}) via {parsed['parsed_with']}; "
                    f"change='{sub.change_type}'. Raw email text discarded immediately."
                ),
                created_at=now,
            )
        )
        db.commit()
        cycle = run_autonomous_cycle(db, user_id)
        return {
            "accepted": True,
            "extracted": parsed,
            "subscription": sub_to_dict(sub, db=db, policy=policy),
            "mode": mode,
            "raw_persisted": False,
            "cycle": cycle,
        }


def simulate_billing_investigation(db: Session, user_id: int) -> dict[str, Any]:
    now = utc_now()
    for idx in range(3):
        ch = hashlib.sha256(f"seed-cohort-netflix-{idx}-{now.strftime('%Y-%m')}".encode()).hexdigest()
        if not db.query(RadarSignal).filter(RadarSignal.cohort_hash == ch).first():
            db.add(
                RadarSignal(
                    cohort_hash=ch,
                    merchant_key="netflix",
                    billing_cycle="monthly",
                    pct_hike=30.06,
                    change_type="Base Tariff Hike",
                    observed_at=now - timedelta(days=2),
                )
            )
    db.commit()

    baselines = [
        ("Netflix", "streaming", 499.0, "billing@netflix.com"),
        ("Spotify", "music", 119.0, "receipts@spotify.com"),
        ("Google One", "cloud", 130.0, "payments-noreply@google.com"),
    ]
    for name, cat, prev_amt, sender in baselines:
        sub = db.query(Subscription).filter(Subscription.user_id == user_id, Subscription.name.ilike(name)).first()
        if not sub:
            db.add(
                Subscription(
                    user_id=user_id,
                    name=name,
                    category=cat,
                    payment_method="Selected Billing Email",
                    billing_cycle="monthly",
                    current_amount=prev_amt,
                    previous_amount=None,
                    baseline_amount=prev_amt,
                    charge_count=1,
                    change_type="Initial Baseline",
                    change_evidence=f"Prior billing email baseline at ₹{prev_amt:.2f}/monthly.",
                    sender_domain=sender.split("@")[-1],
                    status="Active",
                    last_billed_at=now - timedelta(days=30),
                    created_at=now - timedelta(days=30),
                    updated_at=now - timedelta(days=30),
                )
            )
    db.commit()

    new_emails = [
        {
            "sender": "billing@netflix.com",
            "subject": "Netflix Invoice — Tariff Revision",
            "raw_text": "Your Netflix monthly plan tariff revised to INR 649.00 including GST.",
            "merchant": "Netflix",
            "amount": 649.0,
            "billing_cycle": "monthly",
        },
        {
            "sender": "receipts@spotify.com",
            "subject": "Spotify Premium Receipt — Introductory Offer Ended",
            "raw_text": "Your introductory promo offer ended. Billed INR 179.00 for Spotify Individual monthly.",
            "merchant": "Spotify",
            "amount": 179.0,
            "billing_cycle": "monthly",
        },
        {
            "sender": "payments-noreply@google.com",
            "subject": "Google One Monthly Receipt",
            "raw_text": "Thank you for your payment of INR 130.00 for Google One 100 GB.",
            "merchant": "Google One",
            "amount": 130.0,
            "billing_cycle": "monthly",
        },
    ]

    results = [ingest_billing_email(db, user_id, email) for email in new_emails]
    cycle = run_autonomous_cycle(db, user_id)
    return {"emails_processed": len(results), "cycle": cycle}


def sub_to_dict(
    sub: Subscription,
    latest_action: AgentAction | None = None,
    *,
    db: Session | None = None,
    policy: AgentPolicy | None = None,
) -> dict[str, Any]:
    hike_delta = 0.0
    hike_pct = 0.0
    if sub.previous_amount and sub.previous_amount > 0 and sub.current_amount > sub.previous_amount:
        hike_delta = round(float(sub.current_amount) - float(sub.previous_amount), 2)
        hike_pct = round((hike_delta / float(sub.previous_amount)) * 100.0, 2)

    annual_hike_cost = (
        round(_monthly_equivalent(hike_delta, sub.billing_cycle) * 12.0, 2)
        if hike_delta > 0 and sub.status != "Cancelled"
        else 0.0
    )
    annualized_spend = (
        round(_monthly_equivalent(sub.current_amount, sub.billing_cycle) * 12.0, 2)
        if sub.status != "Cancelled"
        else 0.0
    )

    creep_score = 0
    if hike_pct > 0:
        creep_score = min(100, int(round(hike_pct * 2.2)) + (15 if sub.change_type == "Promo Discount Expired" else 10))

    radar = (
        get_radar_verdict(db, sub, policy)
        if (db is not None and policy is not None)
        else {"enabled": True, "scope": "Unchecked", "peer_count": 0, "median_hike_pct": 0.0, "summary": ""}
    )

    return {
        "id": sub.id,
        "name": sub.name,
        "category": sub.category,
        "payment_method": sub.payment_method,
        "sender_domain": sub.sender_domain,
        "billing_cycle": sub.billing_cycle,
        "current_amount": round(float(sub.current_amount or 0.0), 2),
        "previous_amount": round(float(sub.previous_amount), 2) if sub.previous_amount is not None else None,
        "hike_delta": hike_delta,
        "pct_hike": hike_pct,
        "annual_hike_cost": annual_hike_cost,
        "annualized_leak": annual_hike_cost,
        "annualized_spend": annualized_spend,
        "change_type": sub.change_type,
        "change_evidence": sub.change_evidence,
        "radar": radar,
        "creep_score": creep_score,
        "status": sub.status,
        "agent_paused": bool(sub.agent_paused),
        "last_billed_at": iso_z(sub.last_billed_at),
        "latest_action": action_to_dict(latest_action) if latest_action else None,
    }


def action_to_dict(act: AgentAction) -> dict[str, Any]:
    try:
        steps = json.loads(act.next_steps_json or "[]")
    except Exception:
        steps = []
    try:
        trace = json.loads(act.reasoning_trace_json or "[]")
    except Exception:
        trace = []
    return {
        "id": act.id,
        "subscription_id": act.subscription_id,
        "service_name": act.service_name,
        "trigger_type": act.trigger_type,
        "action_type": act.action_type,
        "execution_status": act.execution_status,
        "estimated_savings": round(float(act.estimated_savings or 0.0), 2),
        "reason": act.reason,
        "evidence_summary": act.evidence_summary,
        "reasoning_trace": trace,
        "draft_message": act.draft_message,
        "next_steps": steps,
        "created_at": iso_z(act.created_at),
        "updated_at": iso_z(act.updated_at),
    }


def build_overview(db: Session, user_id: int) -> dict[str, Any]:
    policy = get_or_create_policy(db, user_id)
    seed_default_subscriptions_for_user(db, user_id)
    db.commit()

    subs = db.query(Subscription).filter(Subscription.user_id == user_id).order_by(Subscription.id.desc()).all()
    actions = db.query(AgentAction).filter(AgentAction.user_id == user_id).order_by(AgentAction.id.desc()).all()

    latest_by_sub: dict[int, AgentAction] = {}
    for act in actions:
        if act.subscription_id is not None and act.subscription_id not in latest_by_sub:
            latest_by_sub[act.subscription_id] = act

    sub_items = [sub_to_dict(s, latest_by_sub.get(s.id), db=db, policy=policy) for s in subs]
    active_items = [item for item in sub_items if item["status"] != "Cancelled"]

    total_monthly = round(
        sum(_monthly_equivalent(item["current_amount"], item["billing_cycle"]) for item in active_items),
        2,
    )
    total_annual_hike_cost = round(sum(item["annual_hike_cost"] for item in active_items), 2)
    top_creep = max([item["creep_score"] for item in sub_items], default=0)

    status_counts: dict[str, int] = {}
    identified_hike_savings = 0.0
    for act in actions:
        status_counts[act.execution_status] = status_counts.get(act.execution_status, 0) + 1
        if act.execution_status in {"Draft_Ready", "Flagged", "Escalated", "Resolved"}:
            identified_hike_savings += float(act.estimated_savings or 0.0)

    return {
        "top_creep_score": top_creep,
        "total_monthly_spend": total_monthly,
        "total_annualized_leak": total_annual_hike_cost,
        "agent": {
            "actions_by_status": status_counts,
            "annualized_savings_secured": round(identified_hike_savings, 2),
        },
        "subscriptions": sub_items,
    }


def apply_action_override(db: Session, user_id: int, action_id: int, mode: str, note: str | None = None) -> dict[str, Any]:
    with _DB_WRITE_LOCK:
        act = db.query(AgentAction).filter(AgentAction.id == action_id, AgentAction.user_id == user_id).first()
        if not act:
            raise LookupError("Action not found")

        now = utc_now()
        act.execution_status = "Resolved" if mode == "resolve" else "Dismissed"
        act.updated_at = now

        sub = (
            db.query(Subscription)
            .filter(Subscription.id == act.subscription_id, Subscription.user_id == user_id)
            .first()
            if act.subscription_id
            else None
        )
        if sub:
            sub.status = "Active"
            if mode == "pause":
                sub.agent_paused = True
            sub.updated_at = now

        db.add(
            AuditLog(
                user_id=user_id,
                subscription_id=sub.id if sub else None,
                event_type=f"FINDING_{mode.upper()}",
                detail=f"Marked finding #{act.id} ({act.service_name}) as '{mode}'. Note: {note or 'none'}",
                created_at=now,
            )
        )
        db.commit()
        return action_to_dict(act)


class BackgroundAgentWorker:
    def __init__(self, interval_seconds: int = 300) -> None:
        self.interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.running = False
        self.ticks = 0
        self.last_tick_at: datetime | None = None
        self.last_tick_users = 0
        self.last_tick_error: str | None = None

    def run_once(self) -> None:
        try:
            with SessionLocal() as db:
                user_ids = [row[0] for row in db.query(User.id).all()]
                for uid in user_ids:
                    run_autonomous_cycle(db, uid)
            self.ticks += 1
            self.last_tick_at = utc_now()
            self.last_tick_users = len(user_ids)
            self.last_tick_error = None
        except Exception as exc:
            self.ticks += 1
            self.last_tick_at = utc_now()
            self.last_tick_error = str(exc)

    def _loop(self) -> None:
        self.run_once()
        while not self._stop_event.wait(self.interval_seconds):
            self.run_once()

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self.running = True
        self._thread = threading.Thread(target=self._loop, name="bill-creep-finder-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def status_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "ticks": self.ticks,
            "last_tick_at": iso_z(self.last_tick_at),
            "last_tick_users": self.last_tick_users,
            "last_tick_error": self.last_tick_error,
        }



worker = BackgroundAgentWorker(interval_seconds=int(os.getenv("AGENT_TICK_SECONDS", "300")))