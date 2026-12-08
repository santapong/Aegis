"""Pydantic v2 contracts for config-driven YAML/JSON money visualization views."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

WidgetType = Literal[
    "kpi_card",
    "bar_chart",
    "line_area_chart",
    "donut_chart",
    "budget_progress",
    "goal_tracker",
    "gantt_timeline",
    "transactions_table",
    "ai_summary",
]

DateRangePreset = Literal["7d", "30d", "90d", "6m", "12m", "ytd"]


class CustomDateRange(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _validate_order(self) -> CustomDateRange:
        if self.end < self.start:
            raise ValueError("CustomDateRange end date must be on or after start date")
        return self


class GlobalFilters(BaseModel):
    date_range: DateRangePreset | CustomDateRange = "30d"
    currency: str | None = Field(default=None, max_length=8)
    categories: list[str] = Field(default_factory=list)
    exclude_categories: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    trip_id: str | None = None
    transaction_type: Literal["all", "income", "expense"] = "all"


class WidgetQuery(BaseModel):
    metric: (
        Literal[
            "total_income",
            "total_expense",
            "net_savings",
            "savings_rate",
            "burn_rate",
            "budget_remaining",
            "debt_total",
            "savings_total",
        ]
        | None
    ) = None
    compare_previous: bool = False
    group_by: (
        Literal[
            "category",
            "category_group",
            "month",
            "week",
            "tag",
            "trip",
            "budget_vs_actual",
            "debt",
            "investment",
        ]
        | None
    ) = None
    series: (
        Literal[
            "income_vs_expense",
            "net_cashflow",
            "cumulative_balance",
            "forecast_projection",
        ]
        | None
    ) = None
    granularity: Literal["day", "week", "month"] = "month"
    transaction_type: Literal["all", "income", "expense"] = "all"
    date_range: DateRangePreset | CustomDateRange | None = None
    categories: list[str] = Field(default_factory=list)
    limit: int = Field(default=10, ge=1, le=100)
    sort_by: Literal["date_desc", "date_asc", "amount_desc", "amount_asc"] = (
        "date_desc"
    )
    forecast_months: int = Field(default=6, ge=1, le=24)
    prompt_focus: str | None = None


class WidgetConfig(BaseModel):
    id: str = Field(..., pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    title: str = Field(..., min_length=1, max_length=120)
    type: WidgetType
    span: Literal[4, 6, 8, 12] = 6
    query: WidgetQuery = Field(default_factory=WidgetQuery)
    subtitle: str | None = Field(default=None, max_length=200)


class LayoutConfig(BaseModel):
    columns: Literal[12] = 12


class MoneyViewConfig(BaseModel):
    schema_version: Literal[1] = 1
    global_filters: GlobalFilters = Field(default_factory=GlobalFilters)
    category_groups: dict[str, list[str]] = Field(default_factory=dict)
    layout: LayoutConfig = Field(default_factory=LayoutConfig)
    widgets: list[WidgetConfig] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def _validate_unique_widget_ids(self) -> MoneyViewConfig:
        seen: set[str] = set()
        for w in self.widgets:
            if w.id in seen:
                raise ValueError(f"Duplicate widget id {w.id!r}")
            seen.add(w.id)
        return self


class MoneyViewSummary(BaseModel):
    id: str
    slug: str
    title: str
    description: str | None = None
    is_default: bool
    schema_version: int
    updated_at: datetime

    model_config = {"from_attributes": True}


class MoneyViewResponse(BaseModel):
    id: str
    slug: str
    title: str
    description: str | None = None
    is_default: bool
    schema_version: int
    config: MoneyViewConfig
    yaml: str
    created_at: datetime
    updated_at: datetime


class MoneyViewUpsertRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    is_default: bool | None = None
    config: MoneyViewConfig | None = None
    raw: str | None = None
    format: Literal["auto", "yaml", "json"] = "auto"


class MoneyViewCreateRequest(MoneyViewUpsertRequest):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    title: str = Field(..., min_length=1, max_length=120)


class MoneyViewValidateRequest(BaseModel):
    config: dict[str, Any] | None = None
    raw: str | None = None
    format: Literal["auto", "yaml", "json"] = "auto"


class MoneyViewValidationError(BaseModel):
    loc: str
    message: str


class MoneyViewValidateResponse(BaseModel):
    valid: bool
    config: MoneyViewConfig | None = None
    yaml: str | None = None
    errors: list[MoneyViewValidationError] = Field(default_factory=list)


class RenderedWidget(BaseModel):
    id: str
    title: str
    subtitle: str | None = None
    type: WidgetType
    span: int
    basis: Literal["actual", "planned", "forecast", "mixed"]
    period: str
    currency: str
    filter_scope: str
    data: dict[str, Any]


class RenderedViewResponse(BaseModel):
    slug: str
    title: str
    description: str | None = None
    schema_version: int
    currency: str
    date_range: dict[str, str]
    widgets: list[RenderedWidget]


class ViewPresetResponse(BaseModel):
    id: str
    slug: str
    title: str
    description: str
    config: MoneyViewConfig
    yaml: str


class CapabilitiesResponse(BaseModel):
    cashflow_workspaces: bool
    finance_ledger: bool
    ai_provider: str
    ai_configured: bool
    openai_configured: bool
    supported_ai_providers: list[str]
