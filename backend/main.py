from fastapi import Body, FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator
import functions
from datetime import date
from typing import Optional
import os

origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Users(BaseModel):
    user_name: str
    password: str


class SubscriptionCreate(BaseModel):
    name: str = Field(..., min_length=1)
    category: str = Field(default="Subscription", min_length=1)
    payment_method: str = Field(default="UPI AutoPay", min_length=1)
    standard_price: float | None = Field(default=None, ge=0)
    promo_price: Optional[float] = Field(default=None, ge=0)
    promo_days: int | None = Field(default=None, ge=0)
    promo_start_date: Optional[date] = None
    promo_end_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_promo_dates(self):
        if self.promo_end_date and self.promo_start_date and self.promo_end_date < self.promo_start_date:
            raise ValueError("promo_end_date cannot be before promo_start_date")
        return self

class BillItemInput(BaseModel):
    label: str
    amount: float


class BillCreate(BaseModel):
    billing_month: str
    items: list[BillItemInput]


class ActionUpdate(BaseModel):
    action: str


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


@app.post("/subscriptions", status_code=201)
def create_subscription(payload: SubscriptionCreate, authorization: str = Header(...)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    sub = functions.add_subscription(
        user_name=user_payload["username"],
        name=payload.name,
        category=payload.category,
        payment_method=payload.payment_method,
        promo_price=payload.promo_price,
        standard_price=payload.standard_price,
        promo_days=payload.promo_days,
        started_on=payload.promo_start_date,
        promo_ends_on=payload.promo_end_date,
    )
    if not sub:
        raise HTTPException(status_code=400, detail="Subscription name is required")
    if sub == "invalid_amount":
        raise HTTPException(status_code=400, detail="Amounts and promo_days must be non-negative")
    return sub


@app.post("/subscriptions/{sub_id}/bills", status_code=201)
def create_bill(sub_id: int, payload: BillCreate, authorization: str = Header(...)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    items_data = [{"label": i.label, "amount": i.amount} for i in payload.items]
    bill = functions.add_bill(
        user_name=user_payload["username"],
        sub_id=sub_id,
        billing_month=payload.billing_month,
        items=items_data,
    )
    if bill is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    if bill == "empty_items":
        raise HTTPException(status_code=400, detail="At least one bill item is required")
    if bill == "invalid_amount":
        raise HTTPException(status_code=400, detail="Bill item amounts must be non-negative")
    return bill


@app.get("/dashboard")
def dashboard(authorization: str = Header(...)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    return functions.get_dashboard_data(user_name=user_payload["username"])


@app.patch("/subscriptions/{sub_id}/action")
def update_subscription_action(
    sub_id: int,
    payload: ActionUpdate,
    authorization: str = Header(...),
):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    result = functions.set_subscription_action(
        user_name=user_payload["username"],
        sub_id=sub_id,
        action=payload.action,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Subscription not found")
    if result == "invalid_action":
        raise HTTPException(status_code=400, detail="Action must be Active, Downgraded, or Cancelled")
    return result


class SmsAlertUpdate(BaseModel):
    phone: str | None = None
    enabled: bool | None = None
    email: str | None = None
    email_enabled: bool | None = None
    min_hike_amount: float | None = None


@app.delete("/subscriptions/{sub_id}")
def remove_subscription(sub_id: int, authorization: str = Header(...)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    deleted = functions.delete_subscription(user_name=user_payload["username"], sub_id=sub_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return {"message": "Subscription deleted", "id": sub_id}


@app.patch("/alerts/sms")
def configure_sms_alert(payload: SmsAlertUpdate, authorization: str = Header(...)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    result = functions.update_sms_alert(
        user_name=user_payload["username"],
        phone=payload.phone,
        enabled=payload.enabled,
        email=payload.email,
        email_enabled=payload.email_enabled,
        min_hike_amount=payload.min_hike_amount,
    )
    if result == "invalid_amount":
        raise HTTPException(status_code=400, detail="min_hike_amount must be non-negative")
    return result