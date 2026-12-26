# Architecture

Twiggy Genie takes food orders from three places: a website, a chat agent called Genie, and outside assistants such as Claude. The design follows one idea:

> **The AI suggests. The code decides.** Every rule about diet, allergies, money, and consent is enforced on the server, so it holds whichever AI is talking to it, and even when that AI is wrong or has been tricked.

**Contents:** [System](#system) · [How an order happens](#how-an-order-happens) · [Guardrails](#guardrails) · [Data model](#data-model) · [Search and delivery time](#search-and-delivery-time) · [Order lifecycle](#order-lifecycle) · [Sign-in](#sign-in) · [Genie](#genie) · [Deployment](#deployment) · [Testing](#testing) · [Trade-offs](#trade-offs)

## System

```mermaid
flowchart TB
    Browser["Web app<br/>React"]
    Claude["Claude and other<br/>MCP clients"]
    subgraph Server["One FastAPI process"]
        API["REST API and<br/>event streams"]
        Genie["Genie agent"]
        MCP["MCP server<br/>/mcp"]
        Rules["Ordering rules<br/>domain.py"]
    end
    LLM["Groq, then Gemini"]
    DB[("PostgreSQL")]

    Browser -->|web token| API
    Claude -->|MCP token| MCP
    API --> Genie
    API --> Rules
    Genie <-->|prompt and tool requests| LLM
    Genie -->|same MCP tools| MCP
    MCP --> Rules
    Rules --> DB
```

All paths meet in `domain.py`. A dish that is blocked on the website is blocked for Genie and for Claude too, because it is the same function.

| Part | Where | Job |
|---|---|---|
| Ordering rules | `backend/app/domain.py` | Search, cart checks, confirmations, orders, delivery time |
| REST API | `backend/app/api.py` | Accounts, browsing, cart, orders, chat and order streams |
| MCP server | `backend/app/mcp/` | The eight required tools plus `get_usual`, and sign-in for assistants |
| Genie | `backend/app/agent/` | Conversation loop, stated limits, choice of AI model |
| HTTP protections | `backend/app/web.py` | Request ids, JSON logs, size limit, security headers |
| Web app | `frontend/src/` | Browsing, chat, cart, live order tracking |
| Evals | `backend/scripts/evals.py` | Runs sample requests end to end and scores them |

Genie calls the MCP tools inside the same process. It gets the same schemas and checks as Claude, without a network hop.

## How an order happens

```mermaid
sequenceDiagram
    actor User
    participant App as Genie (code)
    participant AI as AI model
    participant Tools as MCP tools

    User->>App: "something spicy under 300, no peanuts"
    App->>App: Read the limits: max 300, avoid peanut
    App->>AI: Message, cart, allowed tools
    AI->>App: search_restaurants
    App->>Tools: Search, with the limits added
    Tools-->>AI: Safe dishes only, no descriptions
    AI->>App: add_to_cart, then preview_order
    App->>Tools: Check diet, allergens, limits
    App-->>User: Preview written by code, with the total
    User->>App: "yes"
    Note over App,AI: The AI is not involved from here
    App->>Tools: Preview again, compare, place_order
    Tools-->>User: Order placed, live updates begin
```

Three details matter:

1. **The AI has no `place_order` tool.** Code matches the user's "yes" and places the order.
2. **The preview is written by code**, from the database. The AI can't misstate the price or the items.
3. **"Yes" applies to what was shown.** If the cart, total, address, diet, or allergens changed since the preview, the user sees a new one.

## Guardrails

| Threat | What stops it |
|---|---|
| A dish with the user's allergen, or against their diet | Checked when added, when previewed, and when ordered |
| "No peanuts" said only in chat | Code reads it from the user's own words and applies it for the rest of the chat. MCP clients pass `exclude_allergens`, which stays with the cart |
| Going over a stated limit | `max_total` is saved, and checkout refuses a higher total |
| An expensive mistake | Above ₹2,000, a second approval is needed, signed for that exact cart and total |
| Instructions hidden in restaurant data | Descriptions are never sent to an AI. Names are flattened to plain text and shortened |
| An AI that tries to order by itself | `place_order` needs a confirmation id. Genie's model never sees one |
| Reused, old, or guessed confirmations | Random, stored as a hash, valid for 10 minutes, usable once, tied to one user, cart version, and total |
| Two orders sent at the same moment | The cart is locked, and a conditional update lets one request claim the confirmation |
| Links or markup in a reply | Removed as the reply streams, even when split between pieces |
| A runaway conversation | At most 6 model calls and 8 tool calls for each message, plus rate limits |

**Where this ends:** an outside assistant runs its own conversation. The server can prove that a confirmation is valid, but not that a person said yes. That is why the tool descriptions ask for a clear yes, and why diet, allergen, and closed-restaurant checks don't depend on the assistant at all.

## Data model

```mermaid
erDiagram
    users ||--|| profiles : has
    users ||--o| carts : has
    users ||--o{ orders : places
    users ||--o{ confirmations : receives
    users ||--o{ conversations : has
    users ||--o{ oauth_grants : approves
    oauth_clients ||--o{ oauth_grants : receives
    conversations ||--o{ chat_turns : contains
    restaurants ||--o{ dishes : serves
    restaurants ||--o{ orders : receives
    carts ||--o{ cart_items : holds
    dishes ||--o{ cart_items : "is in"
    orders ||--o{ order_items : contains

    profiles {
        string city
        string diet
        json allergens
        int budget
    }
    dishes {
        string veg_type
        bool jain_friendly
        json allergens
        int price
        int prep_minutes
    }
    carts {
        string restaurant_id
        int version
        json exclude_allergens
        int max_total
    }
    confirmations {
        string token_hash
        int cart_version
        int total
        datetime expires_at
        datetime used_at
    }
    orders {
        string status
        int total
        string address_snapshot
        datetime deliver_at
    }
```

- **`carts.version`** goes up with every change. A confirmation remembers the version it was made for, so any edit cancels it.
- **Orders are copies.** Address, dish names, and prices are saved with the order, so later menu changes don't rewrite the past.
- **Each user has one cart, from one restaurant.** The database enforces one row for each dish in it.
- **`conversations`** stores the limits stated in that chat and the one question waiting for a yes.
- A `payments` table supports an online payment module that is switched off. Orders are paid on delivery.

## Search and delivery time

Search runs inside the user's city. It removes dishes that break their diet or allergies, applies the filters, and drops restaurants with nothing left.

```
delivery time = slowest dish's prep time + travel time
travel time   = straight-line distance × 1.3 ÷ 20 km/h
```

The 1.3 accounts for roads not being straight. If an address has no coordinates, the centre of the city's restaurants is used.

Users say "light" or "meetha", but no dish has those names. Genie's code turns such words into searches for real food, such as idli, salads, or desserts.

## Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED : 1 minute
    ACCEPTED --> PREPARING : 2 minutes
    PREPARING --> OUT_FOR_DELIVERY : prep time
    OUT_FOR_DELIVERY --> DELIVERED : travel time
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

There is no background worker. The time of every step is saved when the order is placed, and the status is worked out from the clock when someone looks. A restart can't lose or delay an order. `SIM_SPEED` makes the clock run faster for demos.

While an order is on screen, the browser keeps one connection open and the server pushes each new step as a server-sent event. If the connection drops, the browser reconnects.

## Sign-in

| Who | How | Lasts |
|---|---|---|
| Website | Access token kept in memory, renewed by an HTTP-only cookie | 15 minutes, renewed for up to 7 days |
| Claude and other apps | OAuth 2.1 with PKCE and an "Allow" page | 1 hour, renewed on use. Ends when disconnected or after 30 days unused |
| Tests and scripts | `POST /api/eval/token` | 7 days |

- Passwords are hashed with PBKDF2-SHA256 (310,000 rounds).
- Website and MCP tokens have different audiences, so one can't be used as the other.
- Authorization codes and refresh tokens work once and are stored only as hashes.
- Disconnecting an app works at once, because each request checks that the connection still exists.
- Every cart, order, and chat query is limited to the signed-in user.

## Genie

**Choosing a model.** Models are tried in order: three on Groq, then Gemini. Each has its own free limit, so when one runs out, the next answers. For a short per-minute limit, Genie waits up to a minute. If every model fails after food is already in the cart, code shows the preview itself, so the order isn't lost.

**Memory.** The model gets the last few turns, the current cart, and the limits stated so far. Its system prompt is short, because the rules live in code.

**"My usual".** Code refills the whole past order. When this was left to the model, it tended to add only the first dish.

**Streaming.** Replies arrive as events for text, tool calls, cart changes, and approvals. The web app shows each tool call as it happens.

## Deployment

```mermaid
flowchart LR
    Push["git push"] --> CI["GitHub Actions<br/>lint, tests, image build"]
    Push --> Render["Render<br/>Docker build"]
    Render --> Start["On start:<br/>migrate, load dataset"]
    Start --> Live["Website, API, and MCP<br/>on one address"]
    Live --> PG[("Render PostgreSQL")]
```

One Docker image serves everything, so there is one address and no cross-site setup. It runs as a non-root user with hash-locked Python packages, and refuses to start in production with a weak signing secret. `/health` reports on the process and `/ready` on the database. Logs never contain message text, tokens, or email addresses.

## Testing

- **Automated tests** cover the rules, the API, MCP over HTTP, sign-in, and concurrent orders. They run on SQLite and PostgreSQL.
- **A scripted model** stands in for the AI in agent tests, including one that has been hijacked and tries to order, reach another user's data, or break a limit.
- **Evals** use real models and check the resulting cart and order in the database. Results are in the [README](README.md#evals).

## Trade-offs

| Choice | Gain | Cost | When to change it |
|---|---|---|---|
| One process, limits kept in memory | Simple, free to host | Can't run several copies | More traffic: move limits to Redis |
| Order status from the clock | Nothing to run or crash | Real kitchens don't follow a clock | Real restaurants: use their updates |
| Order stream checks the database every 1.5 seconds | Works on any database | A small query for each open order | Many viewers: PostgreSQL `LISTEN/NOTIFY` |
| Filtering dishes in Python | One rule shared by every path | Loads a whole city's menus | Large catalogues: filter in SQL first |
| Reading "yes" and limits with patterns | Predictable and testable | Unusual phrasing isn't recognised | It fails safely: no order is placed |
| Free AI models with fallbacks | No running cost | Daily limits and varying quality | Real users: one paid model |
| Leaving out restaurant descriptions | Closes the main injection route | The AI can't quote them | Show them on the website only |
