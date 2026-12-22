# Twiggy Genie

Twiggy Genie is a natural-language food ordering project. Day 1 adds the FastAPI commerce foundation, user profiles, dataset seeding, carts, safe order previews, and a time-driven order lifecycle.

## Backend setup

Requires Python 3.9 or newer.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp ../.env.example .env
```

Set a private `JWT_SECRET` in `.env` before using real accounts. The default SQLite database is `backend/twiggy_genie.db` when commands run from this directory. For deployment, set `DATABASE_URL` to PostgreSQL.

## Add and seed the dataset

Put the supplied `restaurants.json` and `dishes.json` in `backend/data/`. The importer also accepts the CSV versions. JSON can be a top-level array or an object containing `restaurants` or `dishes`. Dataset IDs are preserved. Restaurant descriptions are stored for the REST record but are not returned in restaurant search or menus.

```bash
cd backend
alembic upgrade head
python -m scripts.seed
```

`DATA_DIR` can point to a different dataset directory. Seeding merges records by their source IDs and does not delete existing orders.

## Run the API

```bash
cd backend
python -m uvicorn app.main:app --reload
```

The liveness endpoint is `GET /health`; interactive API docs are at `/docs`.

Install dev tools with `python -m pip install -r requirements-dev.txt`. Run the Day 1 checks from `backend/` with `python -m pytest -q`, `python -m ruff check app scripts tests`, and `python -m ruff format --check app scripts tests`. GitHub Actions runs all three on pushes and pull requests.

## Day 1 API

- `POST /auth/signup`, `POST /auth/login`, `POST /auth/refresh`
- `GET/PUT /api/profile`
- `POST /api/eval/token` — creates a fresh eval user and returns an MCP-audience bearer token
- `GET /api/restaurants` — query filters: `q`, `cuisine`, `veg`, `max_price`, `min_rating`, `max_eta`
- `GET /api/restaurants/{restaurant_id}/menu`
- `GET /api/cart`, `POST /api/cart/items`
- `POST /api/orders/preview` with `{}` or `{ "large_order_ack": "..." }`
- `POST /api/orders` with `{ "confirmation_id": "..." }`
- `GET /api/orders`, `GET /api/orders/{order_id}`, `POST /api/orders/{order_id}/cancel`

Authenticated REST routes expect `Authorization: Bearer <web-token>`. Web access tokens expire after 15 minutes; signup/login set an HTTP-only refresh cookie scoped to `/auth`, and `POST /auth/refresh` rotates it. The eval endpoint returns a 7-day MCP token for the Day 2 server.

Order placement needs an unexpired confirmation from preview. Confirmations are random, stored as hashes, scoped to the user, tied to cart version and total, and consumed once. Orders over ₹2,000 need a second preview request with the signed `large_order_ack` returned by the first response. Diet, allergens, restaurant availability, and quantities are checked in server-side domain code when adding and again when previewing and placing.

The order simulator advances from stored timestamps when an order is read. It does not need a worker. Set `SIM_SPEED` above 1 to shorten the timeline. `ENFORCE_OPEN_HOURS` defaults to false; `is_open=false` always blocks orders. ETA uses dataset coordinates and a 1.3 road-distance factor at 20 km/h; if a profile has no coordinates, it uses a 20-minute travel estimate. Eval profiles default to their city's restaurant-coordinate centroid.

## Scope

The MCP endpoint and natural-language agent are Day 2 and Day 3 work. The source dataset is checked in under `backend/data/`, including the 40 sample intents for the eval work on Day 4.
