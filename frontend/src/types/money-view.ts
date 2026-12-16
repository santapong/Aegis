export type WidgetType =
  | "kpi_card"
  | "bar_chart"
  | "line_area_chart"
  | "donut_chart"
  | "budget_progress"
  | "goal_tracker"
  | "gantt_timeline"
  | "transactions_table"
  | "ai_summary";

export type DateRangePreset = "7d" | "30d" | "90d" | "6m" | "12m" | "ytd";

export interface CustomDateRange {
  start: string;
  end: string;
}

export interface GlobalFilters {
  date_range: DateRangePreset | CustomDateRange;
  currency?: string | null;
  categories: string[];
  exclude_categories: string[];
  tags: string[];
  trip_id?: string | null;
  transaction_type: "all" | "income" | "expense";
}

export interface WidgetQuery {
  metric?:
    | "total_income"
    | "total_expense"
    | "net_savings"
    | "savings_rate"
    | "burn_rate"
    | "budget_remaining"
    | "debt_total"
    | "savings_total"
    | null;
  compare_previous?: boolean;
  group_by?:
    | "category"
    | "category_group"
    | "month"
    | "week"
    | "tag"
    | "trip"
    | "budget_vs_actual"
    | "debt"
    | "investment"
    | null;
  series?:
    | "income_vs_expense"
    | "net_cashflow"
    | "cumulative_balance"
    | "forecast_projection"
    | null;
  granularity?: "day" | "week" | "month";
  transaction_type?: "all" | "income" | "expense";
  date_range?: DateRangePreset | CustomDateRange | null;
  categories?: string[];
  limit?: number;
  sort_by?: "date_desc" | "date_asc" | "amount_desc" | "amount_asc";
  forecast_months?: number;
  prompt_focus?: string | null;
}

export interface WidgetConfig {
  id: string;
  title: string;
  type: WidgetType;
  span: 4 | 6 | 8 | 12;
  query: WidgetQuery;
  subtitle?: string | null;
}

export interface LayoutConfig {
  columns: 12;
}

export interface MoneyViewConfig {
  schema_version: 1;
  global_filters: GlobalFilters;
  category_groups: Record<string, string[]>;
  layout: LayoutConfig;
  widgets: WidgetConfig[];
}

export interface MoneyViewSummary {
  id: string;
  slug: string;
  title: string;
  description: string | null;
  is_default: boolean;
  schema_version: number;
  updated_at: string;
}

export interface MoneyViewResponse {
  id: string;
  slug: string;
  title: string;
  description: string | null;
  is_default: boolean;
  schema_version: number;
  config: MoneyViewConfig;
  yaml: string;
  created_at: string;
  updated_at: string;
}

export interface MoneyViewValidationError {
  loc: string;
  message: string;
}

export interface MoneyViewValidateResponse {
  valid: boolean;
  config: MoneyViewConfig | null;
  yaml: string | null;
  errors: MoneyViewValidationError[];
}

export interface RenderedWidget {
  id: string;
  title: string;
  subtitle?: string | null;
  type: WidgetType;
  span: number;
  basis: "actual" | "planned" | "forecast" | "mixed";
  period: string;
  currency: string;
  filter_scope: string;
  data: Record<string, unknown>;
}

export interface RenderedViewResponse {
  slug: string;
  title: string;
  description: string | null;
  schema_version: number;
  currency: string;
  date_range: { start: string; end: string; preset?: string };
  widgets: RenderedWidget[];
}

export interface ViewPresetResponse {
  id: string;
  slug: string;
  title: string;
  description: string;
  config: MoneyViewConfig;
  yaml: string;
}

export interface CapabilitiesResponse {
  cashflow_workspaces: boolean;
  finance_ledger: boolean;
  ai_provider: string;
  ai_configured: boolean;
  openai_configured: boolean;
  supported_ai_providers: string[];
}
