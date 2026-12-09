from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..models.ai_recommendation import ActionType
from .money_view import MoneyViewConfig


class AIAnalyzeRequest(BaseModel):
    question: str | None = None
    include_plans: bool = True
    include_transactions: bool = True
    date_range_days: int = 90
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None


class AIForecastRequest(BaseModel):
    months_ahead: int = Field(default=3, ge=1, le=24)
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None


class AIRecommendationResponse(BaseModel):
    id: str
    plan_id: str | None
    recommendation: str
    confidence: float
    category: str
    action_type: ActionType
    accepted: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AIForecastResponse(BaseModel):
    projected_balance: float
    projected_income: float
    projected_expenses: float
    months_ahead: int
    insights: list[str]
    provider: str | None = None
    model: str | None = None


class CategorySpending(BaseModel):
    category: str
    amount: float


class WeeklySummaryResponse(BaseModel):
    period_start: str
    period_end: str
    total_income: float
    total_expenses: float
    net_savings: float
    income_change_percent: float
    expense_change_percent: float
    top_spending_categories: list[CategorySpending]
    transaction_count: int


class InsightItem(BaseModel):
    type: str  # "positive", "warning", "info"
    title: str
    message: str
    metric: str


class AIModelsResponse(BaseModel):
    """What the settings page and inline pickers need to render model selection."""

    provider: str
    # The model actually in effect right now: the stored override if the user
    # set one, otherwise the env default.
    current: str
    # The env default, so the UI can label the "use default" option and show
    # what clearing the override falls back to.
    default: str
    # None when the user has no override stored (i.e. `current == default`).
    override: str | None
    models: list[str]
    # True when the upstream list could not be fetched and `models` is just
    # the current model echoed back. The UI shows "couldn't list alternatives"
    # rather than an empty dropdown.
    stale: bool
    # Populated only when stale, for the UI to surface the reason.
    error: str | None = None
    base_url: str | None = None
    configured: bool = True
    supported_providers: list[str] = Field(default_factory=list)


class AIUsageModelRow(BaseModel):
    """Metered usage for one model over the requested window."""

    model: str
    provider: str
    calls: int
    input_tokens: int
    output_tokens: int
    # None when neither the provider nor the fallback table knows this model.
    # The UI shows the usage and omits the cost — never a fabricated number.
    estimated_cost_usd: float | None = None
    # "provider" (live, current) or "table" (static, see prices_as_of).
    cost_source: str | None = None

    model_config = {"protected_namespaces": ()}


class AIUsageResponse(BaseModel):
    period_days: int
    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    # Sum over rows that had a price. Rows without one are excluded here and
    # flagged via `models_missing_price`, so the total is never silently short
    # without the caller being able to tell.
    estimated_cost_usd: float | None = None
    models_missing_price: list[str] = []
    # Date stamp for any figure sourced from the static table.
    prices_as_of: str
    by_model: list[AIUsageModelRow] = []


class GenerateViewRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)
    current_config: dict[str, Any] | None = None
    current_title: str | None = None
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None


class GenerateViewResponse(BaseModel):
    title: str
    description: str | None = None
    config: MoneyViewConfig
    yaml: str
    provider: str | None = None
    model: str | None = None


class AgentChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=8000)


class AgentChatRequest(BaseModel):
    messages: list[AgentChatMessage] = Field(..., min_length=1, max_length=30)
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    active_view_slug: str | None = None


class AgentToolTrace(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    summary: str


class AgentProposedAction(BaseModel):
    id: str
    action_type: Literal["create_view", "create_budget", "create_goal", "create_plan"]
    title: str
    summary: str
    payload: dict[str, Any]


class AgentChatResponse(BaseModel):
    reply: str
    provider: str
    model: str
    tool_traces: list[AgentToolTrace] = Field(default_factory=list)
    proposed_actions: list[AgentProposedAction] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AgentApplyActionRequest(BaseModel):
    action_type: Literal["create_view", "create_budget", "create_goal", "create_plan"]
    payload: dict[str, Any]


class AgentApplyActionResponse(BaseModel):
    status: Literal["applied"] = "applied"
    action_type: str
    resource_id: str
    title: str
    slug: str | None = None
    link: str
