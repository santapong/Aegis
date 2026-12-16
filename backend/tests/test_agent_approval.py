"""Confirmation and saved-view regressions. Only fictional records and local databases."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.database import Base
from app.models import Budget, MoneyView, User
from app.models.finance_ledger import LedgerIdempotency
from app.services import ai_agent
from app.services.view_presets import default_overview_config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .conftest import _register
from .test_money_ledger import sessions as migrated_sessions  # noqa: F401


def approved(owner, kind="create_budget", **fields):
    action = {
        "id": str(uuid4()),
        "action_type": kind,
        "payload": fields or {"name": "Meals", "category": "food", "amount": 410.0},
    }
    ai_agent.seal_proposal(owner, action)
    return {"action_type": kind, "payload": action["payload"]}


@pytest.mark.parametrize(
    ("kind", "fields", "path"),
    [
        ("create_budget", {}, "/api/budgets/"),
        (
            "create_goal",
            {"name": "Bike", "target_amount": 1000.0},
            "/api/savings-goals/",
        ),
        (
            "create_plan",
            {"title": "Trip", "category": "expense", "amount": 200},
            "/api/plans/",
        ),
        (
            "create_view",
            {"title": "A view", "slug": "example", "config": {"widgets": []}},
            "/api/views",
        ),
    ],
)
def test_approval_retry_returns_first_result(client, kind, fields, path):
    headers, owner = _register(client)
    action = approved(owner, kind, **fields)
    first = client.post("/api/ai/agent/apply", headers=headers, json=action)
    assert first.status_code == 200, first.text
    replay = client.post("/api/ai/agent/apply", headers=headers, json=action)
    assert replay.status_code == 200 and replay.json() == first.json()
    assert len(client.get(path, headers=headers).json()) == 1


def test_proposal_is_tied_to_owner_and_effect(client, monkeypatch):
    headers, owner = _register(client)
    other, _ = _register(client, email="second@example.invalid", username="second")
    action = approved(owner)
    submit = "/api/ai/agent/apply"
    assert client.post(submit, headers=other, json=action).status_code == 409
    assert (
        client.post(
            submit, headers=headers, json={**action, "action_type": "create_goal"}
        ).status_code
        == 409
    )
    changed = {**action, "payload": {**action["payload"], "amount": 890}}
    assert client.post(submit, headers=headers, json=changed).status_code == 409
    unsigned = {
        **action,
        "payload": {k: v for k, v in action["payload"].items() if k != "_confirmation"},
    }
    assert client.post(submit, headers=headers, json=unsigned).status_code == 422
    assert client.get("/api/budgets/", headers=headers).json() == []
    assert client.get("/api/budgets/", headers=other).json() == []
    # A browser serializes a whole float as an integer.
    action["payload"]["amount"] = 410
    result = client.post(submit, headers=headers, json=action)
    assert result.status_code == 200
    pending = approved(owner)
    now = ai_agent.time.time()
    monkeypatch.setattr(ai_agent.time, "time", lambda: now + 1900)
    assert client.post(submit, headers=headers, json=pending).status_code == 409
    assert client.post(submit, headers=headers, json=action).json() == result.json()
    assert len(client.get("/api/budgets/", headers=headers).json()) == 1


def test_create_never_replaces_a_saved_view(client):
    headers, owner = _register(client)
    original = {
        "title": "My dashboard",
        "slug": "overview",
        "is_default": True,
        "config": default_overview_config().model_dump(mode="json"),
    }
    response = client.post("/api/views", headers=headers, json=original)
    assert response.status_code == 201, response.text
    saved = response.json()
    new = {"title": "Another", "slug": "overview", "config": {"widgets": []}}
    for url in ("/api/views", "/api/views/import"):
        assert client.post(url, headers=headers, json=new).status_code == 409
    assert (
        client.post("/api/views/presets/overview", headers=headers).status_code == 409
    )
    proposal = approved(owner, "create_view", **new)
    assert (
        client.post("/api/ai/agent/apply", headers=headers, json=proposal).status_code
        == 409
    )
    assert client.get("/api/views/overview", headers=headers).json() == saved
    updated = client.put(
        "/api/views/overview", headers=headers, json={"title": "Intentional edit"}
    )
    assert updated.status_code == 200 and updated.json()["id"] == saved["id"]
    assert updated.json()["title"] == "Intentional edit"
    other, _ = _register(client, email="other@example.invalid", username="other")
    assert client.post("/api/views", headers=other, json=new).status_code == 201


def test_rollback_includes_view_and_receipt(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            username="owner", email="user@example.invalid", hashed_password="synthetic"
        )
        db.add(user)
        db.commit()
        owner = user.id
        action = approved(
            owner, "create_view", slug="home", title="Home", config={"widgets": []}
        )

        def fail(*args):
            raise RuntimeError("simulated receipt failure")

        with monkeypatch.context() as ctx:
            ctx.setattr(ai_agent, "_save", fail)
            with pytest.raises(RuntimeError, match="receipt failure"):
                ai_agent.apply_proposed_action(db, owner, **action)
        assert db.query(MoneyView).count() == db.query(LedgerIdempotency).count() == 0
        ai_agent.apply_proposed_action(db, owner, **action)
        assert db.query(MoneyView).count() == db.query(LedgerIdempotency).count() == 1
    engine.dispose()


def test_preview_discloses_default_and_money_changes(monkeypatch):
    engine = SimpleNamespace(db=None, user_id="example")
    monkeypatch.setattr(ai_agent, "_user_currency", lambda *_: "THB")
    proposals = []
    args = {"title": "Another view", "config": {"widgets": []}}
    result = ai_agent._propose_create_view({**args, "is_default": "false"}, proposals)
    assert "error" in result and not proposals
    ai_agent._propose_create_view({**args, "is_default": True}, proposals)
    assert "default dashboard" in proposals[-1]["summary"]
    goal = {
        "name": "Trip",
        "target_amount": 500,
        "current_amount": 12.34,
        "deadline": "2027-09-08",
    }
    ai_agent._propose_create_goal(engine, goal, proposals)
    preview = proposals[-1]["summary"]
    assert "THB 500.00" in preview and "THB 12.34" in preview
    assert "2027-09-08" in preview and proposals[-1]["payload"]["currency"] == "THB"
    for bad in (False, -1, 0.001, "NaN", 10**10):
        result = ai_agent._propose_create_goal(
            engine, {**goal, "current_amount": bad}, proposals
        )
        assert "error" in result
    assert len(proposals) == 2


def test_currency_change_before_approval_requires_new_proposal(client):
    headers, owner = _register(client)
    action = approved(owner, name="Dining", category="food", amount=440, currency="THB")
    assert (
        client.put(
            "/api/preferences", headers=headers, json={"currency": "USD"}
        ).status_code
        == 200
    )
    result = client.post("/api/ai/agent/apply", headers=headers, json=action)
    assert result.status_code == 409 and "currency" in result.json()["detail"]
    assert not client.get("/api/budgets/", headers=headers).json()


@pytest.mark.skipif(
    not os.environ.get("AEGIS_LEDGER_TEST_DATABASE_URL"), reason="Needs real PostgreSQL"
)
def test_concurrent_confirmation_has_one_effect(migrated_sessions):  # noqa: F811
    with migrated_sessions() as db:
        user = User(
            username="confirmation",
            email="confirmation@example.invalid",
            hashed_password="synthetic",
        )
        db.add(user)
        db.commit()
        owner = user.id
    action = approved(owner)
    start = Barrier(2)

    def confirm(_):
        with migrated_sessions() as db:
            start.wait(timeout=5)
            return ai_agent.apply_proposed_action(db, owner, **action)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(confirm, range(2))
    assert first == second
    with migrated_sessions() as db:
        assert db.query(Budget).filter_by(user_id=owner).count() == 1
        assert db.query(LedgerIdempotency).filter_by(owner_id=owner).count() == 1
