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

## Decisions

- **The model can't place orders.** It has no such tool. The app places an order only after its own preview and a plain "yes", and only if nothing changed in between.
- **A confirmation is single use** and tied to one cart version and total. Changing the cart makes it invalid.
- **If online payment is turned on, it is never taken on the browser's word.** The server sets the amount from a copy of the confirmed cart, checks Razorpay's signature, and asks Razorpay whether the money was captured.
- **Assistants connect with a sign-in page, not a copied key.** The user approves each app on our own page, which shows where it will send them back. Codes and refresh tokens work once and are stored only as hashes. Every MCP request checks that the connection still exists, so disconnecting takes effect at once.
- **Order progress has no background worker.** The step times are saved with the order and compared with the clock when it is read.
- **Slow calls don't block others.** Database work runs in threads, and connections are given back before waiting for Razorpay.
- **One instance.** Rate limits and the one-answer-at-a-time rule are in memory. Scaling out means moving both to a shared store first.
