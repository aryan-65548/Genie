"""Chat with Genie in the terminal, using a throwaway local user: python -m scripts.chat --help"""

import argparse
import asyncio
import json
import secrets

from fastapi import HTTPException
from sqlalchemy import func, inspect, select

from app.agent.genie import respond
from app.agent.llm import get_llm
from app.allergens import normalize_allergens
from app.auth import new_user_id
from app.db import SessionLocal, engine
from app.models import Conversation, Profile, Restaurant, User


def create_user(diet: str, allergens: list[str], city: str, budget: int) -> str:
    if not inspect(engine).has_table(Conversation.__tablename__):
        raise SystemExit("The database is not up to date. Run `alembic upgrade head` first.")
    with SessionLocal.begin() as db:
        in_city = func.lower(Restaurant.city) == city.lower()
        lat, lng = db.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(in_city)).one()
        if lat is None:
            raise SystemExit("No restaurants in {}. Seed the database or choose another city.".format(city))
        # "!" is not a valid hash, so nobody can log in as this user.
        email = "local-{}@twiggy.invalid".format(secrets.token_hex(8))
        user = User(id=new_user_id(), email=email, password_hash="!", is_eval=True)
        user.profile = Profile(
            city=city,
            address_line="1 Test Street, {}".format(city),
            diet=diet,
            allergens_json=json.dumps(normalize_allergens(allergens)),
            budget=budget,
            lat=lat,
            lng=lng,
        )
        db.add(user)
        return user.id


async def _chat(user_id: str) -> None:
    llm = get_llm()
    print("Chat with Genie. Press Ctrl+D to stop.")
    while True:
        try:
            message = (await asyncio.to_thread(input, "\nYou: ")).strip()
        except EOFError:
            print()
            return
        if not message:
            continue
        print("Genie: ", end="", flush=True)
        async for event in respond(user_id, message[:1000], llm):
            if event["type"] == "text":
                print(event["text"], end="", flush=True)
            elif event["type"] == "tool_start":
                print("\n  [{} {}]".format(event["name"], json.dumps(event["arguments"], ensure_ascii=False)))
            elif event["type"] == "tool_end" and not event["ok"]:
                print("  [{}: {}]".format(event["result"]["error"], event["result"]["message"]))
            elif event["type"] == "error":
                print(event["message"], end="")
            elif event["type"] == "done":
                usage = event["usage"]
                print(
                    "\n  ({} model calls, {} tool calls, {} tokens, {}s)".format(
                        usage["model_calls"],
                        usage["tool_calls"],
                        usage["prompt_tokens"] + usage["completion_tokens"],
                        event["seconds"],
                    )
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Chat with Genie in the terminal.")
    parser.add_argument("--diet", choices=["veg", "jain", "eggetarian", "nonveg"], default="veg")
    parser.add_argument("--allergens", nargs="*", default=[])
    parser.add_argument("--city", default="Bengaluru")
    parser.add_argument("--budget", type=int, default=500)
    options = parser.parse_args()
    try:
        get_llm()
    except HTTPException as exc:
        raise SystemExit(exc.detail["message"]) from None
    try:
        asyncio.run(_chat(create_user(**vars(options))))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
