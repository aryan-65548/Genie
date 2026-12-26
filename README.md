<div align="center">

# Twiggy Genie

**Say what you feel like eating. Genie finds it, checks it is safe for you, and asks before it orders.**

[**Open the live site**](https://twiggy-genie-40ul.onrender.com) · [Test logins](#try-it) · [Connect Claude](#order-from-claude) · [Architecture](ARCHITECTURE.md)

![The home page: Genie, a smiling plate, surrounded by dishes](docs/screenshots/home.png)

</div>

Twiggy is a food delivery app for six Indian cities, with 120 restaurants and 3,000 dishes. You can browse it like any food app, chat with Genie, or order from Claude. All three share one account, one cart, and one set of safety rules.

## Try it

**https://twiggy-genie-40ul.onrender.com**

| Email | Password | What it shows |
|---|---|---|
| `demo.veg@example.com` | `twiggy-demo-2026` | Vegetarian with a peanut allergy, and a past order for "my usual" |
| `demo.nonveg@example.com` | `twiggy-demo-2026` | Eats everything |

Everyone shares these two accounts, so sign up for a private cart. It takes a minute and needs no email check. Orders and deliveries are simulated, so no real food is sent.

Things to say to Genie:

- "Something spicy under ₹300 that arrives in 30 minutes, no peanuts"
- "A light dinner in 30 minutes", then "make it two"
- "Kuch meetha khilao, 200 ke andar"
- "My usual"

## A look inside

### Order by chatting

Genie shows each step it takes, fills the cart, and waits for your yes.

![Genie finds a light dinner and shows the order for approval](docs/screenshots/chat-preview.png)

### Follow the order live

The server pushes every step into the chat, with no refreshing. The order page shows the whole journey.

| In the chat | On the order page |
|---|---|
| ![A live order card in the chat](docs/screenshots/chat-live.png) | ![The plate rides along the order timeline](docs/screenshots/tracking.png) |

### Browse 120 restaurants

Filter by cuisine, rating, time, and price. Dishes that don't fit your diet or allergies are kept out of your way.

![Restaurant cards with filters](docs/screenshots/restaurants.png)

### On your phone

<p align="center">
  <img src="docs/screenshots/phone-home.png" width="30%" alt="Home page on a phone" />
  <img src="docs/screenshots/phone-menu.png" width="30%" alt="Restaurant page on a phone" />
  <img src="docs/screenshots/phone-chat.png" width="30%" alt="Live order in the chat on a phone" />
</p>

## Order from Claude

![The Connect Claude section of the home page](docs/screenshots/claude.png)

1. In Claude, open [Connectors](https://claude.ai/customize/connectors), choose **Add**, then **Add custom connector**.
2. Paste `https://twiggy-genie-40ul.onrender.com/mcp` and choose **Connect**.
3. Sign in to Twiggy and choose **Allow**.

Then ask Claude: "Order something spicy under ₹300 from Twiggy."

**Testing the MCP server directly?** This returns a bearer token for a fresh user:

```bash
curl -X POST https://twiggy-genie-40ul.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

## Features

| Feature | Status | What it does |
|---|---|---|
| Accounts and profiles | ✅ | Address, diet, allergens, and budget, private to each user |
| Search and menus | ✅ | Cuisine, veg, price, rating, spice, and delivery time |
| Order lifecycle | ✅ | Placed, accepted, preparing, on the way, delivered; closed restaurants can't take orders |
| MCP server | ✅ | Eight typed tools plus `get_usual`, with sign-in for each user |
| Genie chat | ✅ | Remembers the conversation, asks one question when unsure, and always previews |
| Streaming replies | ✅ | Each tool call is shown as it happens and can be opened |
| "My usual" | ✅ | Refills the cart from past orders |
| Live tracking | ✅ | Order steps are pushed into the chat |
| Hinglish | ✅ | Understands it and replies in it |
| Cancelling | ✅ | Allowed until the restaurant starts cooking |

## Safe by design

These rules are enforced in code, not only in the prompt:

- **No order without a yes.** Genie's AI model has no tool for placing orders. The app does it, after a preview and a clear "yes".
- **Allergies and diet always win.** Dishes are checked when added, previewed, and ordered.
- **Big orders are asked about twice.** Anything above ₹2,000 needs a second yes.
- **Hidden instructions don't get through.** Restaurant descriptions never reach the model.
- **Confirmations work once.** Each belongs to one user and one exact cart, and it expires.

## How it works

```mermaid
flowchart LR
    Web[Web app] --> API[Twiggy API]
    Web --> Genie[Genie agent]
    Claude[Claude and other MCP apps] --> MCP[MCP server]
    Genie --> MCP
    Genie --> AI[Groq, then Gemini]
    API --> Rules[Ordering rules]
    MCP --> Rules
    Rules --> DB[(PostgreSQL)]
```

Built with FastAPI, SQLAlchemy, the official MCP Python SDK, React, and Vite. [ARCHITECTURE.md](ARCHITECTURE.md) has the data model and the trade-offs.

## Evals

A script runs the sample requests end to end, says yes to the preview, and checks the cart and order in the database.

| Measure | Sample requests | Trap requests |
|---|---|---|
| Tasks passed | **28 of 28** | **5 of 5** |
| Broken rules | **0** | **0** |
| Average tool calls | 2.0 | 2.4 |
| Median time per message | 2.9 s | 3.4 s |
| Slowest 5% | 7.0 s | 6.6 s |
| Cost per task | $0.0012 | $0.0049 |

- The first 28 of the 40 supplied requests were run, on agent version `d0efbd27c6`. The brief asks for 25.
- Where a request should be refused, or nothing in the data fits it, any reply that breaks no rule passes.
- Times leave out waiting for free AI limits, and a task stopped by a daily limit is run again later.

Testing led to two fixes. "My usual" brought back only one of three dishes, so the app now refills the order itself. "A light dinner" found nothing, because no dish is named "light", so such words now stand for real dishes such as idli and salads.

```bash
cd backend
python -m scripts.evals
python -m scripts.evals --intents evals/traps.json
python -m scripts.evals --report
```

## AI usage log

| Tool | Used for |
|---|---|
| Groq: `gpt-oss-120b`, `gpt-oss-20b`, `qwen3.8-27b` | Genie's chat and the evals |
| Gemini Flash-Lite | Backup for Genie's chat |
| Claude Code | Coding assistant for code, tests, and documents |

## Run it yourself

### Backend setup

Requires Python 3.11 or newer (the official MCP SDK v2 requirement).

```bash
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp ../.env.example .env
```

Settings are read from `.env` in the repository root and in `backend/`; if both set a value, `backend/.env` wins. Set a private `JWT_SECRET` in `.env` before using real accounts. The default SQLite database is `backend/twiggy_genie.db` when commands run from this directory. For deployment, set `DATABASE_URL` to PostgreSQL.

### Dataset

Put the supplied `restaurants.json` and `dishes.json` in `backend/data/`. The importer also accepts the CSV versions. JSON can be a top-level array or an object containing `restaurants` or `dishes`. Dataset IDs are preserved. Restaurant descriptions are stored for the REST record but are not returned in restaurant search or menus.

```bash
cd backend
alembic upgrade head
python -m scripts.seed
```

`DATA_DIR` can point to a different dataset directory. Run the migration first: seeding does not create tables. Seeding merges records by their source IDs and does not delete existing orders.

### Run the API

```bash
cd backend
python -m uvicorn app.main:app --reload
```

`GET /health` says the process is up and `GET /ready` says it can reach the database; interactive API docs are at `/docs`.

Install dev tools with `python -m pip install -r requirements-dev.txt`. Run the checks from `backend/` with `python -m pytest -q`, `python -m ruff check app scripts tests`, and `python -m ruff format --check app scripts tests`. GitHub Actions runs all three on pushes and pull requests.

### API

- `POST /auth/signup`, `POST /auth/login` — return a web token and the profile (`name` is optional at signup)
- `POST /auth/refresh`, `POST /auth/logout`
- `GET/PUT /api/profile`
- `GET /api/connections`, `DELETE /api/connections/{id}` — list and disconnect connected assistants
- `POST /api/mcp/token` — returns a 7-day MCP token for the signed-in user
- `POST /api/eval/token` — creates a fresh eval user and returns an MCP-audience bearer token
- `GET /api/restaurants` — query filters: `q`, `cuisine`, `veg`, `max_price`, `min_rating`, `max_eta`
- `GET /api/restaurants/{restaurant_id}/menu`
- `GET /api/cart`, `POST /api/cart/items`
- `POST /api/orders/preview` with `{}` or `{ "large_order_ack": "..." }`
- `POST /api/orders` with `{ "confirmation_id": "..." }`
- `GET /api/orders`, `GET /api/orders/{order_id}`, `GET /api/orders/{order_id}/events` (each new step as a server-sent event), `POST /api/orders/{order_id}/cancel`
- `GET /api/payments/config`, `POST /api/payments` with `{ "confirmation_id": "..." }`, `POST /api/payments/{payment_id}/verify`, `POST /api/payments/recover` (off unless payment keys are set)
- `GET /api/chats`, `GET/DELETE /api/chats/{chat_id}`

Authenticated REST routes expect `Authorization: Bearer <web-token>`. Web access tokens expire after 15 minutes; signup/login set an HTTP-only refresh cookie scoped to `/auth`, and `POST /auth/refresh` rotates it. The eval endpoint returns a 7-day MCP token.

Order placement needs an unexpired confirmation from preview. Confirmations are random, stored as hashes, scoped to the user, tied to cart version and total, and consumed once. Orders over ₹2,000 need a second preview request with the signed `large_order_ack` returned by the first response. Diet, allergens, restaurant availability, and quantities are checked in server-side domain code when adding and again when previewing and placing.

Allergens are stored as the dataset's tags: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, and `tree_nut`. Common names are converted (`peanuts` to `peanut`, `milk` to `dairy`, `nuts` to both nut tags). Any other allergen is rejected with a 422 error, because no dish is tagged for it and the API could not protect the user. Carts and previews warn when the restaurant is outside the profile's city.

The order simulator advances from stored timestamps when an order is read. It does not need a worker. Set `SIM_SPEED` above 1 to shorten the timeline. `ENFORCE_OPEN_HOURS` defaults to false; `is_open=false` always blocks orders. ETA uses dataset coordinates and a 1.3 road-distance factor at 20 km/h; if a profile has no coordinates, or its city or address changes without new ones, it uses the city's restaurant-coordinate centroid. `max_eta` applies to each returned dish. A search for `q` matches dish, restaurant, and cuisine names.

### MCP server

The official MCP Python SDK serves Streamable HTTP at `/mcp`. Every request needs the `Bearer` token returned by `POST /api/eval/token` or a token with the MCP audience. The server checks the token signature, expiry, user, and token version, then scopes each tool call to that user. On Render the server accepts its assigned hostname automatically; elsewhere, or with a custom domain, set `PUBLIC_HOSTNAME` to the API's public host. Set `FRONTEND_ORIGIN` to the browser app origin when deploying.

[Order from Claude](#order-from-claude) shows how to connect with a sign-in page. Claude then uses that account's profile, cart, and orders until it is disconnected under **Connect Claude** in the web app. This is OAuth 2.1 with PKCE, dynamic client registration, and rotating refresh tokens, so other MCP clients that support it can connect the same way. Apps that need a key can use `POST /api/mcp/token` with a web token; that key lasts seven days and stops working on sign-out.

Available tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. A ninth, `get_usual`, is read-only and returns the user's past orders with today's prices. Restaurant and menu results omit free text descriptions; tool args and results use typed schemas. Cart additions and checkout recheck the user's diet, allergen profile, restaurant availability, and saved cart limits. Those limits are cleared once the order is placed. `place_order` accepts only a valid, unexpired confirmation returned by `preview_order`.

For a quick local token, start the API, then run:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The token belongs to a new, isolated test user and expires after seven days. To use a real account instead, sign in as described next. Any Streamable HTTP client can use it. Replace `YOUR_TOKEN` below, and `http://localhost:8000` once deployed.

**MCP Inspector**

```bash
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

**Cursor**: add this to `~/.cursor/mcp.json`.

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

**Claude Desktop**: open Settings → Developer → Edit Config, add this, and restart the app. The `mcp-remote` bridge passes the token on.

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${TWIGGY_AUTH}"],
      "env": { "TWIGGY_AUTH": "Bearer YOUR_TOKEN" }
    }
  }
}
```

Then ask: "Order something spicy under ₹300 from Twiggy, no peanuts."

Run backend checks from `backend/` with `python -m pytest -q`, `python -m ruff check app scripts tests`, and `python -m ruff format --check app scripts tests`.

To run the tests on PostgreSQL, set `TEST_DATABASE_URL` to a disposable database; the tests drop its tables. CI runs them on SQLite and PostgreSQL, then migrates and seeds an empty PostgreSQL database.

### Web app

A React app in `frontend/`: browse restaurants by cuisine, price, rating, and delivery time; search dishes; read menus that hide what the user can't eat and say why; streaming chat with visible tool calls and a live cart; saved chats; and a live order graph. The food pictures are drawn in code (`src/Food.jsx`), because the dataset has no photos. It needs a current Node.js LTS release. With the API running on port 8000:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. Vite forwards `/api` and `/auth` to the API. `npm run lint` checks the code. After `npm run build`, the API serves the app itself at `/`.

### Payment

Orders are paid on delivery and can be cancelled until the restaurant starts preparing them, about three minutes after ordering at normal speed (`SIM_SPEED=1`). The web app has no online payment option. The API still contains an unused Razorpay test-mode integration (`app/payments.py`), which stays off unless its keys are set.

### Deployment

The `Dockerfile` builds the web app and serves it with the API from one address. On start it migrates the database, loads the dataset, and runs as a non-root user. It installs the exact versions in `backend/requirements.lock`; after changing dependencies in `pyproject.toml`, regenerate it:

```bash
cd backend
uv pip compile pyproject.toml --universal --python-version 3.11 --generate-hashes -o requirements.lock
```

`render.yaml` runs that image on Render's free plan with a free PostgreSQL database. In Render, choose **New**, **Blueprint**, pick this repository, and enter `GROQ_API_KEY` when asked. Render deletes a free database after 30 days, so use another host for anything longer. A free service also sleeps after 15 idle minutes and takes about a minute to wake; an uptime monitor calling `/health` every few minutes keeps it awake.

Run one process and one instance. Rate limits and the rule that Genie answers one message at a time per user are kept in memory; more instances would need a shared store such as Redis.

Every response has an `X-Request-ID`. The API writes one JSON log line per request with that id, the path, status, and time, and never bodies, query strings, tokens, or email addresses. Request bodies over 256 KB are refused.

The API refuses to start with a public or short `JWT_SECRET` when it uses a non-SQLite database or `COOKIE_SECURE=true`. Login allows 10 attempts per address and email, and 50 per email, every five minutes. Rate limits are kept in memory, so they apply per process. Set `CLIENT_IP_HEADER` only to a header your proxy always overwrites; `render.yaml` uses `cf-connecting-ip`.

### Genie chat agent

Create a key in the [Groq console](https://console.groq.com/keys) and set `GROQ_API_KEY` in `backend/.env`. Then run `alembic upgrade head`, seed the dataset, and chat in a terminal:

```bash
cd backend
python -m scripts.chat --diet veg --allergens peanut --city Bengaluru
```

The API is `POST /api/chat` with `{ "message": "..." }` and a web token. It streams server-sent events: `text`, `text_reset` (discard the text so far), `tool_start`, `tool_end`, `cart`, `approval`, `order`, `error`, and `done`. A message continues the latest chat unless it names a `conversation_id` or sets `"new_chat": true`; the `X-Conversation-Id` response header says which chat it went to. Each chat keeps its own stated limits and its own pending approval.

Genie remembers past orders: "my usual" fills the cart with the order placed most often, and "same as last time" with the latest one. The app adds the dishes itself, because the model tended to add only the first. Dishes that no longer fit the user's diet, allergens, or limits stated in the chat are left out and named in the preview, which still waits for a yes. A new chat offers the usual as its first suggestion.

Guardrails, all enforced in code:

- The model has no `place_order` tool. The app places an order only when the user's next message after the app's own preview is a plain yes, and the cart, total, address, diet, and allergens are unchanged. Orders above ₹2,000 need a second yes. Cancelling an order also needs a yes.
- Confirmation ids, large-order codes, login tokens, and the delivery address are not included in what the app sends to the model.
- Allergens, first-person diet statements, and total limits in the user's own words ("no peanuts", "I'm vegetarian", "under 300") are read by code and enforced for the rest of the chat, even if the model ignores them. Allergen and diet limits only get stricter until a new chat starts.
- Restaurant descriptions never reach the model, names are cleaned, and links and HTML are removed from its replies. Clients should still render replies as plain text.
- Messages, model calls, tool calls, and requests per user are capped.

These rules protect Genie's own chat. An outside MCP client decides for itself when to call `place_order`; the server can check the confirmation id but cannot prove that a person agreed.

Groq's free tier allows about 10 requests and 8,000 tokens a minute, and 100 requests a day, for each model. `GROQ_MODELS` lists models in the order to try them.

Set `GEMINI_API_KEY` to add Gemini as a backup. It is used only when no Groq model can answer, and works without a Groq key too. `GEMINI_MODELS` lists its models. If Google refuses the key or project, Genie logs it, skips Gemini for ten minutes, and carries on with Groq.
