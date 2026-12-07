from fastapi import Body, FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import functions

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class Users(BaseModel):
    user_name: str
    password: str

class SubscriptionCreate(BaseModel):
    name: str
    category: str = "Subscription"
    payment_method: str = "UPI AutoPay"
    promo_price: float | None = None
    standard_price: float | None = None
    promo_days_left: int | None = None


class BillItemInput(BaseModel):
    label: str
    amount: float


class BillCreate(BaseModel):
    billing_month: str
    items: list[BillItemInput]


class SubscriptionCreate(BaseModel):
    name: str
    category: str = "Subscription"
    payment_method: str = "UPI AutoPay"
    promo_price: float | None = None
    standard_price: float | None = None
    promo_days: int | None = None


class BillItemInput(BaseModel):
    label: str
    amount: float


class BillCreate(BaseModel):
    billing_month: str
    items: list[BillItemInput]


@app.post("/auth/register")
def register_user(user: Users):
    if functions.register_user(user_name=user.user_name, password=user.password, user_role="user") is True:
        return {"message": "user registered successfully"}
    raise HTTPException(status_code=400, detail="Username already exists")


@app.post("/auth/login")
def login(username=Body(), password=Body()):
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
def create_subscription(payload: SubscriptionCreate, authorization: str | None = Header(default=None)):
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
        promo_days_left=payload.promo_days_left,
    )
    if not sub:
        raise HTTPException(status_code=400, detail="Subscription name is required")
    return sub


@app.post("/subscriptions/{sub_id}/bills", status_code=201)
def create_bill(sub_id: int, payload: BillCreate, authorization: str | None = Header(default=None)):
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
    return bill

class ActionUpdate(BaseModel):
    action: str


@app.get("/dashboard")
def dashboard(authorization: str | None = Header(default=None)):
    user_payload = functions.verify_token(token=authorization, token_type="access")
    if not user_payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    return functions.get_dashboard_data(user_name=user_payload["username"])


@app.patch("/subscriptions/{sub_id}/action")
def update_subscription_action(
    sub_id: int,
    payload: ActionUpdate,
    authorization: str | None = Header(default=None),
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