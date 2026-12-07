from fastapi import Body, FastAPI, HTTPException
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