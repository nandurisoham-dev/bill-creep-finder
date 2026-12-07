# Bill Creep Finder

**Your Recurring Bills, Under Your Control.**

Bill Creep Finder is a cross-platform recurring-bill and subscription intelligence web application designed for Indian consumers. It detects silent month-over-month price hikes, newly added administrative fees, and expiring introductory offers across UPI AutoPay, Google Play, Apple App Store, and card mandates—while calculating annualized cashflow leaks (`₹/yr`), tracking monthly Creep Score history, providing actionable resolution playbooks, and configuring SMS hike alerts.

---

## Key Features

* **Authentication & Token Rotation:** Stateless JWT authentication (`HS256`) with 15-minute access tokens, 7-day refresh tokens with rotation, and Argon2 password hashing (`argon2-cffi`).
* **Deterministic Creep Score & Annual Leak:** Compares sequential monthly invoices at the line-item level to compute exact rupee deltas (`+₹/mo`), percentage hikes (`%`), annualized yearly impact (`monthly_delta * 12`), a `0–100` Creep Score (`Stable`, `Low`, `Medium`, `High`), and surfaces the highest-risk subscription (`top_creep_score`) first.
* **Monthly Creep Score History:** Tracks historical bill-by-bill score progression and renders a lightweight, dependency-free SVG chart directly in the UI.
* **Promo Expiration Intelligence:** Monitors introductory pricing windows (`promo_price` vs. `standard_price` and `promo_days_left`) and flags upcoming monthly and annual step-up jumps before auto-renewal.
* **Action Center & Smart Suggestions:** Generates tailored next steps based on billing severity and payment rail (UPI AutoPay mandate revocation, Google Play / Apple subscription management, plan downgrades) and lets users log decisions (`Active`, `Downgraded`, `Cancelled`) or delete subscriptions.
* **SMS Alert Preferences & Preview:** Allows users to configure a mobile number, enable/disable alerts, set a minimum hike threshold (`₹`), and preview triggered alert messages for active price hikes or expiring promos.
* **Cross-Platform & Installable PWA:** Responsive layout supporting **iOS**, **Android**, **Windows**, **macOS**, and **Linux** browsers with standalone home-screen/desktop installation (`manifest.json`).
* **Persistent SQLite Storage:** Configured for Docker and EC2 deployments with volume mounting at `/app/data/bill_creep.db`.

---

## Tech Stack

* **Backend:** Python 3.12, FastAPI, SQLAlchemy ORM, SQLite (`/app/data/bill_creep.db`), Pydantic, PyJWT, `argon2-cffi`, `python-dotenv`, Uvicorn
* **Frontend:** React (Vite JSX), Fetch API, custom responsive CSS (`App.css` / `index.css`), standalone PWA `manifest.json`, and in-memory JWT state (no `localStorage`)

---

## Project Structure

```text
bill-creep-finder/
├── backend/
│   ├── main.py          # FastAPI routes, CORS middleware, and Pydantic request schemas
│   ├── functions.py     # SQLAlchemy models, Argon2/JWT auth, creep & history engine, SMS alerts
│   └── .env             # Environment variables (SECRET_KEY, DB_PATH)
└── frontend/
    ├── index.html       # Cross-platform viewport & mobile web app metadata
    ├── public/
    │   └── manifest.json # PWA standalone installation manifest
    └── src/
        ├── App.jsx      # Auth flow, KPI dashboard, subscription/bill forms, SVG chart & Action Center
        ├── App.css      # Responsive mobile/desktop component styling
        └── index.css    # Cross-OS system font stack, safe-area insets & theme variables
```

---

## Setup & Running

### 1. Backend Setup (Local Development)

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS / Linux:
source venv/bin/activate

pip install fastapi uvicorn sqlalchemy pydantic PyJWT argon2-cffi python-dotenv
```

Create a `.env` file inside `backend/`:

```env
SECRET_KEY=your-production-secret-key
DB_PATH=./bill_creep.db
```

Run the API server (accessible across your local network for mobile testing):

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive Swagger documentation is available at `http://127.0.0.1:8000/docs`.

### 2. Persistent Database Mount (Docker / AWS EC2)

By default, `DB_PATH` points to `/app/data/bill_creep.db`. Mount a host directory to `/app/data` so user accounts, subscriptions, bills, and alert preferences persist across container restarts and rebuilds:

```bash
docker run -d \
  -p 8000:8000 \
  -v /path/on/host/data:/app/data \
  -e SECRET_KEY="your-production-secret-key" \
  bill-creep-finder-backend
```

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

* **Desktop (Windows / macOS / Linux):** Open `http://localhost:5173` in your browser (or install via the browser address bar as a standalone app).
* **Mobile (iOS / Android on same Wi-Fi):** Open the Vite Network URL (`http://<your-local-ip>:5173`) in Safari or Chrome and use **Add to Home Screen** / **Install App** for a native mobile experience.

---

## API Contracts

Protected endpoints require the `token` header containing a valid JWT `access_token`.

| Method | Endpoint | Auth | Request Body / Params | Response (`200`) & Error Codes |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/auth/register` | None | `{"user_name": "str", "password": "str"}` | `200`: `{"message": "user registered successfully"}` · `400` (exists/empty), `422` |
| `POST` | `/auth/login` | None | `{"username": "str", "password": "str"}` | `200`: `{"access_token": "str", "refresh_token": "str"}` · `401` (invalid), `422` |
| `POST` | `/auth/refresh` | None | `{"refresh_token": "str"}` | `200`: `{"access_token": "str", "refresh_token": "str"}` · `401` (invalid/expired), `422` |
| `GET` | `/dashboard` | `token` header | None | `200`: `total_annual_leak`, `flagged_count`, `promo_warnings_count`, `top_creep_score`, `average_creep_score`, `subscriptions[]`, `sms_alert` · `401` |
| `POST` | `/subscriptions` | `token` header | `{"name": "str", "category"?: "str", "payment_method"?: "str", "promo_price"?: float, "standard_price"?: float, "promo_days_left"?: int}` | `200`: Analyzed subscription object · `401`, `422` |
| `POST` | `/subscriptions/{sub_id}/bills` | `token` header | `{"billing_month": "str", "items": [{"label": "str", "amount": float}]}` | `200`: Updated analyzed subscription object · `401`, `404` (not found/not owned), `422` |
| `PATCH` | `/subscriptions/{sub_id}/action` | `token` header | `{"status": "Active" \| "Downgraded" \| "Cancelled"}` | `200`: Updated analyzed subscription object · `400` (invalid status), `401`, `404`, `422` |
| `DELETE` | `/subscriptions/{sub_id}` | `token` header | Path param: `sub_id` (`int`) | `200`: `{"message": "Subscription deleted"}` · `401`, `404` (not found/not owned), `422` |
| `PATCH` | `/alerts/sms` | `token` header | `{"phone": "str", "enabled": bool, "min_hike_amount"?: float}` | `200`: Saved SMS alert config & triggered alert previews · `401`, `422` |

---

## Team Division of Work

| Member | Ownership | Responsibilities |
| :--- | :--- | :--- |
| **Soham** (Lead & Integration) | `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh` | SQLAlchemy schema (`Users`, `Subscription`, `Bill`, `BillItem`, `SmsAlert`), Argon2 + JWT auth, `/app/data/bill_creep.db` volume mount, and final merge |
| **Abrar** | `POST /subscriptions`, `POST /subscriptions/{sub_id}/bills` | Subscription creation form (category, payment method, promo pricing, days left), monthly bill/line-item logging, and input validation testing |
| **Tanush** | `GET /dashboard`, `PATCH /subscriptions/{sub_id}/action` | Creep Score & annualized leak calculation, `top_creep_score` prioritization, monthly score history SVG chart, and suggestions/playbook rendering |
| **Hemanth** | `DELETE /subscriptions/{sub_id}`, `PATCH /alerts/sms` | Subscription status actions, delete flow, SMS alert configuration/preview UI, and cross-platform (iOS/Android/Desktop) QA |
