"""MCP tools for savings goals and debts."""
from __future__ import annotations

import json
from typing import Any

from mcp import types

from ...cache import invalidate_user_all
from ...models.debt import Debt, DebtType
from ...models.savings_goal import SavingsGoal
from ...schemas.debt import DebtCreate, DebtResponse, DebtUpdate
from ...schemas.savings_goal import (
    ContributeRequest,
    SavingsGoalCreate,
    SavingsGoalResponse,
)
from ..schemas import pydantic_to_mcp_schema
from ..session import resolve_user_id, session_scope


def _serialize_goal(goal: SavingsGoal) -> dict[str, Any]:
    return json.loads(SavingsGoalResponse.model_validate(goal).model_dump_json())


def _serialize_debt(debt: Debt) -> dict[str, Any]:
    return json.loads(DebtResponse.model_validate(debt).model_dump_json())


async def list_savings_goals(args: dict[str, Any]) -> str:
    """List the authenticated user's savings goals."""
    user_id = resolve_user_id()
    limit = min(max(int(args.get("limit", 50)), 1), 200)
    with session_scope() as db:
        q = db.query(SavingsGoal).filter(SavingsGoal.user_id == user_id)
        if category := args.get("category"):
            q = q.filter(SavingsGoal.category == category)
        rows = q.order_by(SavingsGoal.created_at.desc()).limit(limit).all()
        return json.dumps([_serialize_goal(g) for g in rows], default=str)


async def create_savings_goal(args: dict[str, Any]) -> str:
    """Create a new savings goal validated with SavingsGoalCreate."""
    payload = SavingsGoalCreate.model_validate(args)
    user_id = resolve_user_id()
    with session_scope() as db:
        goal = SavingsGoal(**payload.model_dump(), user_id=user_id)
        db.add(goal)
        db.commit()
        invalidate_user_all(user_id)
        db.refresh(goal)
        return json.dumps(_serialize_goal(goal), default=str)


async def contribute_savings_goal(args: dict[str, Any]) -> str:
    """Add a positive contribution amount to an existing savings goal."""
    goal_id = args.get("goal_id")
    if not isinstance(goal_id, str) or not goal_id.strip():
        raise ValueError("goal_id is required")
    req = ContributeRequest.model_validate({"amount": args.get("amount")})
    user_id = resolve_user_id()
    with session_scope() as db:
        goal = (
            db.query(SavingsGoal)
            .filter(SavingsGoal.id == goal_id, SavingsGoal.user_id == user_id)
            .first()
        )
        if goal is None:
            raise ValueError(f"Savings goal {goal_id} not found")
        goal.current_amount = float(goal.current_amount) + req.amount
        db.commit()
        invalidate_user_all(user_id)
        db.refresh(goal)
        return json.dumps(_serialize_goal(goal), default=str)


async def list_debts(args: dict[str, Any]) -> str:
    """List the authenticated user's debts ordered by interest rate descending."""
    user_id = resolve_user_id()
    limit = min(max(int(args.get("limit", 50)), 1), 200)
    with session_scope() as db:
        q = db.query(Debt).filter(Debt.user_id == user_id)
        if debt_type := args.get("debt_type"):
            q = q.filter(Debt.debt_type == DebtType(debt_type))
        rows = q.order_by(Debt.interest_rate.desc()).limit(limit).all()
        return json.dumps([_serialize_debt(d) for d in rows], default=str)


async def create_debt(args: dict[str, Any]) -> str:
    """Create a new debt record validated with DebtCreate."""
    payload = DebtCreate.model_validate(args)
    user_id = resolve_user_id()
    with session_scope() as db:
        debt = Debt(**payload.model_dump(), user_id=user_id)
        db.add(debt)
        db.commit()
        invalidate_user_all(user_id)
        db.refresh(debt)
        return json.dumps(_serialize_debt(debt), default=str)


async def update_debt(args: dict[str, Any]) -> str:
    """Update an existing debt record validated with DebtUpdate."""
    debt_id = args.get("debt_id")
    if not isinstance(debt_id, str) or not debt_id.strip():
        raise ValueError("debt_id is required")
    update = DebtUpdate.model_validate({k: v for k, v in args.items() if k != "debt_id"})
    user_id = resolve_user_id()
    with session_scope() as db:
        debt = (
            db.query(Debt)
            .filter(Debt.id == debt_id, Debt.user_id == user_id)
            .first()
        )
        if debt is None:
            raise ValueError(f"Debt {debt_id} not found")
        for key, val in update.model_dump(exclude_unset=True).items():
            setattr(debt, key, val)
        db.commit()
        invalidate_user_all(user_id)
        db.refresh(debt)
        return json.dumps(_serialize_debt(debt), default=str)


TOOLS = [
    types.Tool(
        name="list_savings_goals",
        description="List the authenticated user's savings goals. Optionally filter by category.",
        inputSchema={
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
        },
    ),
    types.Tool(
        name="create_savings_goal",
        description="Create a new savings goal.",
        inputSchema=pydantic_to_mcp_schema(SavingsGoalCreate),
    ),
    types.Tool(
        name="contribute_savings_goal",
        description="Contribute a positive amount toward an existing savings goal.",
        inputSchema={
            "type": "object",
            "properties": {
                "goal_id": {"type": "string"},
                "amount": {"type": "number", "exclusiveMinimum": 0},
            },
            "required": ["goal_id", "amount"],
        },
    ),
    types.Tool(
        name="list_debts",
        description="List the authenticated user's debts ordered by interest rate descending.",
        inputSchema={
            "type": "object",
            "properties": {
                "debt_type": {
                    "type": "string",
                    "enum": [t.value for t in DebtType],
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
        },
    ),
    types.Tool(
        name="create_debt",
        description="Create a new debt record.",
        inputSchema=pydantic_to_mcp_schema(DebtCreate),
    ),
    types.Tool(
        name="update_debt",
        description="Update an existing debt record. Pass debt_id plus fields to change.",
        inputSchema={
            "type": "object",
            "properties": {
                "debt_id": {"type": "string"},
                **pydantic_to_mcp_schema(DebtUpdate).get("properties", {}),
            },
            "required": ["debt_id"],
        },
    ),
]


HANDLERS = {
    "list_savings_goals": list_savings_goals,
    "create_savings_goal": create_savings_goal,
    "contribute_savings_goal": contribute_savings_goal,
    "list_debts": list_debts,
    "create_debt": create_debt,
    "update_debt": update_debt,
}
