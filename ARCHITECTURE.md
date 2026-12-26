# Architecture

```
Browser (React) ──/api, /auth──┐
                               ├─> FastAPI ──> domain.py ──> PostgreSQL (SQLite locally)
MCP clients ─────/mcp──────────┘      │            ▲
                                      ├─ Genie ────┘  through the same MCP tools
                                      └─> Groq, then Gemini
```

One process serves the web app, the API, and the MCP server.

| Part | Where | Job |
| --- | --- | --- |
| Ordering rules | `backend/app/domain.py` | Search, cart, confirmations, orders. Every entry point goes through it, so the rules can't differ. |
| API | `backend/app/api.py` | Accounts, REST routes, chat stream |
| MCP server | `backend/app/mcp/` (sign-in for assistants in `oauth.py`) | The brief's eight typed tools plus `get_usual`, each scoped to the token's user |
| Genie | `backend/app/agent/` | The conversation loop, stated limits, model providers |
| Payments | `backend/app/payments.py` | Unused by the web app and off without keys: Razorpay orders, verification, recovery, refunds |
| HTTP protections | `backend/app/web.py` | Request ids, logs, size limit, security headers, asset caching |
| Web app | `frontend/src/` | Browsing, menus, search, chat, cart, orders, saved chats |

## Data model

```mermaid
erDiagram
    users ||--|| profiles : has
    users ||--o| carts : has
    users ||--o{ orders : places
    users ||--o{ confirmations : "is given"
    users ||--o{ conversations : has
    users ||--o{ oauth_grants : approves
    oauth_clients ||--o{ oauth_grants : receives
    conversations ||--o{ chat_turns : contains
    restaurants ||--o{ dishes : serves
    restaurants ||--o{ orders : receives
    carts ||--o{ cart_items : holds
    dishes ||--o{ cart_items : "is in"
    orders ||--o{ order_items : contains
```

- **`profiles`** holds the city, address, diet, allergens, and default budget that every search and order is checked against.
- **`carts`** has one row per user, tied to one restaurant. Its version goes up with each change, which cancels older confirmations.
- **`confirmations`** stores a hash of the id, the cart version, the total, an expiry time, and when it was used.
- **`orders` and `order_items`** copy the address, dish names, and prices, so later menu changes don't alter past orders. The time of each step is saved with the order.
- **`conversations`** keeps the limits stated in a chat and the question waiting for a yes.
- A `payments` table also exists for the unused online payment code.

## Decisions and trade-offs

- **The model can't place orders.** It has no such tool. The app places an order only after its own preview and a plain "yes", and only if nothing changed in between.
- **A confirmation is single use** and tied to one cart version and total. Changing the cart makes it invalid.
- **If online payment is turned on, it is never taken on the browser's word.** The server sets the amount from a copy of the confirmed cart, checks Razorpay's signature, and asks Razorpay whether the money was captured.
- **Assistants connect with a sign-in page, not a copied key.** The user approves each app on our own page, which shows where it will send them back. Codes and refresh tokens work once and are stored only as hashes. Every MCP request checks that the connection still exists, so disconnecting takes effect at once.
- **Order progress has no background worker.** The step times are saved with the order and compared with the clock when it is read. While an order is on screen, one open connection pushes each new step to the browser.
- **Slow calls don't block others.** Database work runs in threads, and connections are given back before waiting for Razorpay.
- **One instance.** Rate limits and the one-answer-at-a-time rule are in memory. Scaling out means moving both to a shared store first.
