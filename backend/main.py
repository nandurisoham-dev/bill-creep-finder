from __future__ import annotations

import json
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from functions import (
    AUTONOMY_MODES,
    AgentAction,
    AuditLog,
    IngestedSignal,
    OutboxMessage,
    RadarSignal,
    SessionLocal,
    Subscription,
    User,
    action_to_dict,
    apply_action_override,
    build_forwarding_alias,
    build_overview,
    check_db_health,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_or_create_policy,
    hash_password,
    ingest_billing_email,
    init_db,
    is_valid_email,
    iso_z,
    lookup_historical_price_evidence,
    policy_to_dict,
    price_history_stats,
    run_autonomous_cycle,
    seed_default_subscriptions_for_user,
    simulate_billing_investigation,
    sub_to_dict,
    utc_now,
    verify_password,
    worker,
    scan_email_for_subscriptions
)

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()

raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
AGENT_API_KEY = os.getenv("AGENT_API_KEY", "").strip()

security = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    worker.run_once()
    worker.start()
    try:
        yield
    finally:
        worker.stop()


app = FastAPI(title="Bill Creep Finder Autonomous Agent API", version="2.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def verify_optional_agent_key(x_api_key: str | None = Header(default=None)) -> str | None:
    if AGENT_API_KEY and x_api_key != AGENT_API_KEY:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid X-API-Key")
    return x_api_key


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    email = decode_token(credentials.credentials, "access")
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token")
    user = db.query(User).filter(User.user_name == email).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=4, max_length=200)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=10)


class GoogleLoginIn(BaseModel):
    credential: str = Field(min_length=20, max_length=10000)


class BillingEmailIn(BaseModel):
    sender: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=200)
    raw_text: str | None = Field(default=None, max_length=4000)
    merchant: str | None = Field(default=None, max_length=120)
    amount: float | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", max_length=10)
    billing_cycle: str = Field(default="monthly", max_length=30)


class PolicyUpdateIn(BaseModel):
    autonomy_mode: str = Field(default="auto_draft")
    radar_opt_in: bool = True
    auto_draft_disputes: bool = True
    hike_min_pct: float = Field(default=1.0, ge=0.0, le=500.0)
    refund_hike_pct: float = Field(default=15.0, ge=0.0, le=500.0)
    selected_senders: list[str] = Field(default_factory=list)
    protected_categories: list[str] = Field(default_factory=list)
    contact_email: str | None = Field(default=None, max_length=255)


class SubscriptionStatusIn(BaseModel):
    action: str = Field(min_length=1, max_length=40)


class SubscriptionAgentStateIn(BaseModel):
    agent_paused: bool


class OverrideIn(BaseModel):
    mode: str = Field(default="resolve", pattern="^(resolve|pause|dismiss)$")
    note: str | None = Field(default=None, max_length=300)

class LoginIn(BaseModel):
    email: str | None = Field(default=None, max_length=120)
    username: str | None = Field(default=None, max_length=120)
    password: str = Field(min_length=1, max_length=200)

@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "Bill Creep Finder Autonomous Agent (India)",
        "db": "connected" if check_db_health() else "error",
        "price_history_dataset": price_history_stats(),
        "worker": worker.status_dict(),
    }


@app.get("/radar/history/{merchant}")
def merchant_price_history(merchant: str, _: User = Depends(get_current_user)):
    result = lookup_historical_price_evidence(merchant)
    if not result:
        return {"found": False, "merchant": merchant, "dataset": price_history_stats()}
    return {"found": True, **result}


@app.post("/auth/register")
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    clean_email = payload.email.strip().lower()
    if not is_valid_email(clean_email):
        raise HTTPException(status_code=422, detail="Please enter a valid email address")
    if db.query(User).filter(User.user_name == clean_email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(user_name=clean_email, password_hash=hash_password(payload.password), created_at=utc_now())
    db.add(user)
    db.flush()
    get_or_create_policy(db, user.id, default_email=clean_email)
    seed_default_subscriptions_for_user(db, user.id)
    db.commit()
    return {
        "message": "user registered successfully",
        "email": clean_email,
        "forwarding_alias": build_forwarding_alias(user.id),
    }


@app.post("/auth/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    raw_identifier = (payload.email or payload.username or "").strip().lower()
    if not is_valid_email(raw_identifier):
        raise HTTPException(status_code=422, detail="Please enter a valid email address")

    user = db.query(User).filter(User.user_name == raw_identifier).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    get_or_create_policy(db, user.id, default_email=user.user_name)
    seed_default_subscriptions_for_user(db, user.id)
    db.commit()
    return {
        "email": user.user_name,
        "user_name": user.user_name,
        "access_token": create_access_token(user.user_name),
        "refresh_token": create_refresh_token(user.user_name),
        "token_type": "bearer",
    }


@app.post("/auth/google")
def google_login(payload: GoogleLoginIn, db: Session = Depends(get_db)):
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Google sign-in is not configured")

    try:
        claims = google_id_token.verify_oauth2_token(
            payload.credential,
            google_requests.Request(),
            GOOGLE_CLIENT_ID,
        )
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google sign-in token")

    if claims.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google token issuer")

    google_sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    if not google_sub or not email or claims.get("email_verified") is not True:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google did not provide a verified email")

    user = db.query(User).filter(User.google_sub == google_sub).first()
    if not user:
        user = db.query(User).filter(User.user_name == email).first()
        if user:
            is_authoritative_email = email.endswith("@gmail.com") or bool(claims.get("hd"))
            if not is_authoritative_email:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Sign in to your existing account before linking Google",
                )
            if user.google_sub and user.google_sub != google_sub:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account is linked to another Google account")
            user.google_sub = google_sub
        else:
            user = User(
                user_name=email,
                password_hash=hash_password(secrets.token_urlsafe(32)),
                google_sub=google_sub,
                created_at=utc_now(),
            )
            db.add(user)
            db.flush()

    get_or_create_policy(db, user.id, default_email=email)
    seed_default_subscriptions_for_user(db, user.id)
    db.commit()
    return {
        "email": user.user_name,
        "user_name": user.user_name,
        "access_token": create_access_token(user.user_name),
        "refresh_token": create_refresh_token(user.user_name),
        "token_type": "bearer",
    }


@app.post("/auth/refresh")
def refresh(payload: RefreshIn, db: Session = Depends(get_db)):
    email = decode_token(payload.refresh_token, "refresh")
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    user = db.query(User).filter(User.user_name == email).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return {
        "email": user.user_name,
        "user_name": user.user_name,
        "access_token": create_access_token(user.user_name),
        "refresh_token": create_refresh_token(user.user_name),
        "token_type": "bearer",
    }


@app.get("/agent/ingestion-channels")
def ingestion_channels(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    policy = get_or_create_policy(db, current_user.id, default_email=current_user.user_name)
    db.commit()
    return {
        "forwarding_alias": build_forwarding_alias(current_user.id),
        "v1_scope": "Selected billing email sources only",
        "upi_integration_status": "Pending confirmed integration access (v2)",
        "radar_opt_in": bool(policy.radar_opt_in),
        "price_history_dataset": price_history_stats(),
        "privacy_guarantees": [
            "Monitors only user-selected billing email senders or forwarded invoices",
            "Raw email bodies are compared in memory and discarded immediately — never stored",
            "Opt-in Price-Change Radar shares only anonymized (merchant, cycle, % hike) signals",
        ],
    }


@app.post("/agent/ingest/billing-email")
def ingest_email_webhook(
    payload: BillingEmailIn,
    _: str | None = Depends(verify_optional_agent_key),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return ingest_billing_email(db, current_user.id, payload.model_dump())

@app.post("/agent/scan-email")
def scan_email_inbox(
    _: str | None = Depends(verify_optional_agent_key),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = scan_email_for_subscriptions(db, current_user.id)
    if not result.get("scanned") and result.get("reason", "").startswith("IMAP_USER"):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=result["reason"])
    return result

@app.post("/agent/simulate-cycle")
def simulate_cycle(
    _: str | None = Depends(verify_optional_agent_key),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return simulate_billing_investigation(db, current_user.id)


@app.post("/agent/tick")
def run_tick(
    _: str | None = Depends(verify_optional_agent_key),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return run_autonomous_cycle(db, current_user.id)


@app.get("/agent/status")
def agent_status(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    policy = get_or_create_policy(db, current_user.id, default_email=current_user.user_name)
    db.commit()
    events_count = db.query(IngestedSignal).filter(IngestedSignal.user_id == current_user.id).count()
    radar_signals_count = db.query(RadarSignal).count()
    actions = db.query(AgentAction).filter(AgentAction.user_id == current_user.id).all()
    counts: dict[str, int] = {}
    identified_cost = 0.0
    for a in actions:
        counts[a.execution_status] = counts.get(a.execution_status, 0) + 1
        if a.execution_status in {"Draft_Ready", "Flagged", "Escalated", "Resolved"}:
            identified_cost += float(a.estimated_savings or 0.0)
    return {
        "agent_mode": policy.autonomy_mode,
        "forwarding_alias": build_forwarding_alias(current_user.id),
        "events_ingested": events_count,
        "radar_cohort_signals": radar_signals_count,
        "price_history_dataset": price_history_stats(),
        "worker": worker.status_dict(),
        "settings": policy_to_dict(policy),
        "actions": {
            "by_status": counts,
            "annualized_savings_secured": round(identified_cost, 2),
        },
    }


@app.put("/agent/settings")
def update_agent_settings(
    payload: PolicyUpdateIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.autonomy_mode not in AUTONOMY_MODES:
        raise HTTPException(status_code=400, detail="Invalid autonomy_mode")
    policy = get_or_create_policy(db, current_user.id, default_email=current_user.user_name)
    policy.autonomy_mode = payload.autonomy_mode
    policy.radar_opt_in = payload.radar_opt_in
    policy.auto_draft_disputes = payload.auto_draft_disputes
    policy.hike_min_pct = payload.hike_min_pct
    policy.refund_hike_pct = payload.refund_hike_pct
    policy.selected_senders_json = json.dumps([s.strip().lower() for s in payload.selected_senders if s.strip()])
    policy.protected_categories_json = json.dumps([c.strip().lower() for c in payload.protected_categories if c.strip()])
    policy.contact_email = payload.contact_email.strip() if payload.contact_email else None
    policy.updated_at = utc_now()
    db.commit()
    return policy_to_dict(policy)


@app.get("/agent/actions")
def list_agent_actions(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(AgentAction).filter(AgentAction.user_id == current_user.id)
    if status_filter:
        q = q.filter(AgentAction.execution_status.ilike(status_filter.strip()))
    rows = q.order_by(AgentAction.id.desc()).all()
    return [action_to_dict(r) for r in rows]


@app.post("/agent/override/{action_id}")
def override_action(
    action_id: int,
    payload: OverrideIn = Body(default=OverrideIn()),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return apply_action_override(db, current_user.id, action_id, payload.mode, payload.note)
    except LookupError:
        raise HTTPException(status_code=404, detail="Finding not found")


@app.get("/agent/outbox")
def list_outbox(
    limit: int = Query(default=30, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(OutboxMessage)
        .filter(OutboxMessage.user_id == current_user.id)
        .order_by(OutboxMessage.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "action_id": r.action_id,
            "channel": r.channel,
            "recipient": r.recipient,
            "subject": r.subject,
            "body": r.body,
            "status": r.status,
            "created_at": iso_z(r.created_at),
        }
        for r in rows
    ]


@app.get("/agent/audit")
def list_audit(
    limit: int = Query(default=40, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == current_user.id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "subscription_id": r.subscription_id,
            "event_type": r.event_type,
            "detail": r.detail,
            "created_at": iso_z(r.created_at),
        }
        for r in rows
    ]


@app.get("/subscriptions/overview")
def subscriptions_overview(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return build_overview(db, current_user.id)


@app.patch("/subscriptions/{subscription_id}/action")
def update_subscription_status(
    subscription_id: int,
    payload: SubscriptionStatusIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = db.query(Subscription).filter(Subscription.id == subscription_id, Subscription.user_id == current_user.id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="Bill not found")
    sub.status = payload.action.strip()
    sub.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=current_user.id,
            subscription_id=sub.id,
            event_type="BILL_STATUS_UPDATED",
            detail=f"Set {sub.name} status to '{sub.status}'.",
            created_at=utc_now(),
        )
    )
    db.commit()
    return sub_to_dict(sub)


@app.patch("/subscriptions/{subscription_id}/agent")
def toggle_subscription_agent(
    subscription_id: int,
    payload: SubscriptionAgentStateIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = db.query(Subscription).filter(Subscription.id == subscription_id, Subscription.user_id == current_user.id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="Bill not found")
    sub.agent_paused = bool(payload.agent_paused)
    sub.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=current_user.id,
            subscription_id=sub.id,
            event_type="BILL_MONITORING_TOGGLED",
            detail=f"{'Paused' if sub.agent_paused else 'Resumed'} agent monitoring for {sub.name}.",
            created_at=utc_now(),
        )
    )
    db.commit()
    return sub_to_dict(sub)


@app.delete("/subscriptions/{subscription_id}")
def delete_subscription(
    subscription_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sub = db.query(Subscription).filter(Subscription.id == subscription_id, Subscription.user_id == current_user.id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="Bill not found")
    name = sub.name
    db.delete(sub)
    db.add(
        AuditLog(
            user_id=current_user.id,
            subscription_id=None,
            event_type="BILL_REMOVED",
            detail=f"Removed tracked bill '{name}'.",
            created_at=utc_now(),
        )
    )
    db.commit()
    return {"deleted": True, "id": subscription_id}