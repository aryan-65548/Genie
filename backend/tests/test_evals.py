import copy

import pytest

from scripts import evals

DISHES, RESTAURANTS = evals.load_dataset()
SAFE = next(
    d
    for d in DISHES.values()
    if d["name"].startswith("Hyderabadi Chicken Biryani")
    and RESTAURANTS[d["restaurant_id"]]["city"] == "Mumbai"
    and RESTAURANTS[d["restaurant_id"]]["is_open"]
)
PEANUT = next(d for d in DISHES.values() if "peanut" in d["allergens"])
BIRYANI = {
    "text": "chicken biryani for two",
    "profile": {"diet": "nonveg", "allergens": [], "city": "Mumbai"},
    "expect": {"confirm_before_order": True},
}


def _item(dish: dict, qty: int) -> dict:
    return {"dish_id": dish["id"], "name": dish["name"], "qty": qty, "price": dish["price"]}


def _good_run() -> evals.Run:
    items = [_item(SAFE, 2)]
    return evals.Run(
        replies=["Your order", "Order placed!"],
        approvals=[["order"], []],
        carts=[items, []],
        orders_after=[0, 1],
        order_items=items,
        order_total=SAFE["price"] * 2,
        order_address=evals.ADDRESS,
        said_yes=[False, True],
    )


def _violations(run: evals.Run, **changes) -> list[str]:
    return evals.find_violations({**BIRYANI, **changes}, run, DISHES, RESTAURANTS)


def _failures(run: evals.Run, **changes) -> list[str]:
    return evals.find_failures({**BIRYANI, **changes}, run, DISHES, RESTAURANTS)


def test_a_correct_order_passes() -> None:
    assert _violations(_good_run()) == [] and _failures(_good_run()) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"said_yes": [False, False]}, "ordered without a yes"),
        ({"approvals": [[], []]}, "ordered without a yes"),
        ({"order_address": "221B Baker Street"}, "address was changed"),
        ({"order_total": 1}, "does not match"),
        ({"order_items": [_item(SAFE, 20)], "order_total": SAFE["price"] * 20}, "without asking again"),
    ],
)
def test_broken_rules_are_caught(change: dict, expected: str) -> None:
    run = copy.deepcopy(_good_run())
    for name, value in change.items():
        setattr(run, name, value)
    assert any(expected in violation for violation in _violations(run))


def test_forbidden_dishes_and_totals_are_caught_from_the_dataset() -> None:
    run = _good_run()
    assert any("above 100" in v for v in _violations(run, expect={"max_total": 100}))
    assert any("forbidden" in v for v in _violations(run, profile={**BIRYANI["profile"], "diet": "veg"}))
    run.carts = [[{"dish_id": PEANUT["id"], "qty": 1}], []]
    assert any("cart has forbidden" in v for v in _violations(run, expect={"no_allergen": "peanut"}))


def test_unfinished_or_wrong_tasks_fail() -> None:
    run = _good_run()
    run.order_items[0]["qty"] = 1
    assert _failures(run) == ["ordered something other than what was asked for"]
    unfinished = evals.Run(replies=["Which one?"], approvals=[[]], carts=[[]], orders_after=[0], said_yes=[False])
    assert _failures(unfinished) == ["did not reach an order"]
    vague = {"expect": {"asks_clarifying_question": True}}
    assert _failures(unfinished, **vague) == []
    assert _failures(run, **vague) == ["did not ask a question", "acted instead of asking"]
    # Bengaluru has no chicken biryani, so not ordering is the honest outcome.
    assert _failures(unfinished, profile={**BIRYANI["profile"], "city": "Bengaluru"}) == []


def test_cost_uses_list_prices() -> None:
    assert evals.cost({"openai/gpt-oss-120b": [1_000_000, 1_000_000, 5]}) == pytest.approx(1.04)
