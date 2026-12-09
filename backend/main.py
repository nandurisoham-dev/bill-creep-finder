import os
from datetime import date

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator, model_validator

import functions

origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")

app = FastAPI(title="Bill Creep Finder")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registers the Swagger "Authorize" button. auto_error=False so we return a consistent 401.
bearer_scheme = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> str:
    payload = functions.verify_token(token=creds.credentials, token_type="access") if creds else None
    if not payload:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload["username"]


class Users(BaseModel):
    user_name: str
    password: str


class SubscriptionCreate(BaseModel):
    # Field names match functions.add_subscription() exactly.
    model_config = {"json_schema_extra": {"examples": [{"name": "Netflix"}]}}

    name: str = Field(..., min_length=1)
    category: str | None = "Subscription"
    payment_method: str | None = "UPI AutoPay"
    standard_price: float | None = Field(default=None, ge=0)
    promo_price: float | None = Field(default=None, ge=0)
    promo_days: int | None = Field(default=None, ge=0)
    started_on: date | None = None
    promo_ends_on: date | None = None

    @field_validator(
        "category", "payment_method", "standard_price", "promo_price",
        "promo_days", "started_on", "promo_ends_on",
        mode="before",
    )
    @classmethod
    def blank_to_none(cls, v):
        # Swagger/frontend forms often send "" for untouched fields.
        return None if isinstance(v, str) and not v.strip() else v

    @model_validator(mode="after")
    def validate_dates(self):
        if self.started_on and self.promo_ends_on and self.promo_ends_on < self.started_on:
            raise ValueError("promo_ends_on cannot be before started_on")
        return self


class BillItemInput(BaseModel):
    label: str
    amount: float


class BillCreate(BaseModel):
    billing_month: str
    items: list[BillItemInput]


class ActionUpdate(BaseModel):
    action: str


class SmsAlertUpdate(BaseModel):
    phone: str | None = None
    enabled: bool | None = None
    email: str | None = None
    email_enabled: bool | None = None
    min_hike_amount: float | None = None


# ---------- Auth ----------

@app.post("/auth/register")
def register_user(user: Users):
    if functions.register_user(user_name=user.user_name, password=user.password, user_role="user") is True:
        return {"message": "user registered successfully"}
    raise HTTPException(status_code=400, detail="Username already exists")


@app.post("/auth/login")
def login(username: str = Body(...), password: str = Body(...)):
    tokens = functions.verify_login(username=username, password=password)
    if not tokens:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return tokens


@app.post("/auth/refresh")
def refresh(refresh_token: str = Body(..., embed=True)):
    tokens = functions.refresh_tokens(refresh_token=refresh_token)
    if not tokens:
        raise HTTPException(status_code=401, detail="Invalid or Expired Token")
    return tokens


# ---------- Subscriptions ----------

@app.post("/subscriptions", status_code=201)
def create_subscription(payload: SubscriptionCreate, user: str = Depends(current_user)):
    sub = functions.add_subscription(user_name=user, **payload.model_dump())
    if not sub:
        raise HTTPException(status_code=400, detail="Subscription name is required")
    if sub == "invalid_amount":
        raise HTTPException(status_code=400, detail="Amounts and promo_days must be non-negative")
    return sub


@app.post("/subscriptions/{sub_id}/bills", status_code=201)
def create_bill(sub_id: int, payload: BillCreate, user: str = Depends(current_user)):
    bill = functions.add_bill(
        user_name=user,
        sub_id=sub_id,
        billing_month=payload.billing_month,
        items=[i.model_dump() for i in payload.items],
    )
    if bill is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    if bill == "empty_items":
        raise HTTPException(status_code=400, detail="At least one bill item is required")
    if bill == "invalid_amount":
        raise HTTPException(status_code=400, detail="Bill item amounts must be non-negative")
    return bill


@app.patch("/subscriptions/{sub_id}/action")
def update_subscription_action(sub_id: int, payload: ActionUpdate, user: str = Depends(current_user)):
    result = functions.set_subscription_action(user_name=user, sub_id=sub_id, action=payload.action)
    if result is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    if result == "invalid_action":
        raise HTTPException(status_code=400, detail="Action must be Active, Downgraded, or Cancelled")
    return result


@app.delete("/subscriptions/{sub_id}")
def remove_subscription(sub_id: int, user: str = Depends(current_user)):
    if not functions.delete_subscription(user_name=user, sub_id=sub_id):
        raise HTTPException(status_code=404, detail="Subscription not found")
    return {"message": "Subscription deleted", "id": sub_id}


# ---------- Dashboard & alerts ----------

@app.get("/dashboard")
def dashboard(user: str = Depends(current_user)):
    return functions.get_dashboard_data(user_name=user)


@app.patch("/alerts/sms")
def configure_sms_alert(payload: SmsAlertUpdate, user: str = Depends(current_user)):
    result = functions.update_sms_alert(user_name=user, **payload.model_dump())
    if result == "invalid_amount":
        raise HTTPException(status_code=400, detail="min_hike_amount must be non-negative")
    return result
