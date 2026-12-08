export const mcpTools = [
  {
    "name": "ai_analyze",
    "description": "Ask the Aegis AI advisor to analyze recent spending and return structured recommendations. Optional `question` to focus the analysis.",
    "group": "ai",
    "effect": "provider",
    "source": "backend/app/mcp/tools/ai.py"
  },
  {
    "name": "ai_forecast",
    "description": "Forecast finances N months ahead based on recent history.",
    "group": "ai",
    "effect": "provider",
    "source": "backend/app/mcp/tools/ai.py"
  },
  {
    "name": "ai_recommend",
    "description": "Get general financial recommendations without a specific question.",
    "group": "ai",
    "effect": "provider",
    "source": "backend/app/mcp/tools/ai.py"
  },
  {
    "name": "get_budgets",
    "description": "List the authenticated user's budgets. Filter by category or active=true.",
    "group": "budgets",
    "effect": "read",
    "source": "backend/app/mcp/tools/budgets.py"
  },
  {
    "name": "get_budget_comparison",
    "description": "Compare budgeted amounts vs actual spending for a period. Defaults to month-to-date when no dates are provided.",
    "group": "budgets",
    "effect": "read",
    "source": "backend/app/mcp/tools/budgets.py"
  },
  {
    "name": "create_budget",
    "description": "Create a new budget. Use trip_id to attach a budget line to a trip.",
    "group": "budgets",
    "effect": "write",
    "source": "backend/app/mcp/tools/budgets.py"
  },
  {
    "name": "update_budget",
    "description": "Update an existing budget. Pass budget_id plus the fields to change.",
    "group": "budgets",
    "effect": "write",
    "source": "backend/app/mcp/tools/budgets.py"
  },
  {
    "name": "get_plans",
    "description": "List the user's financial plans. Filter by status (planned/in_progress/completed/cancelled).",
    "group": "plans",
    "effect": "read",
    "source": "backend/app/mcp/tools/plans.py"
  },
  {
    "name": "create_plan",
    "description": "Create a new financial plan.",
    "group": "plans",
    "effect": "write",
    "source": "backend/app/mcp/tools/plans.py"
  },
  {
    "name": "update_plan",
    "description": "Update an existing plan. Pass plan_id plus the fields to change.",
    "group": "plans",
    "effect": "write",
    "source": "backend/app/mcp/tools/plans.py"
  },
  {
    "name": "get_dashboard",
    "description": "Return a quick financial dashboard for the period (week/month/year): income, expenses, net, savings rate, and spending by category.",
    "group": "reports",
    "effect": "read",
    "source": "backend/app/mcp/tools/reports.py"
  },
  {
    "name": "list_transactions",
    "description": "List the authenticated user's transactions, with optional filters (type, category, date range, trip, free-text). Returns JSON array.",
    "group": "transactions",
    "effect": "read",
    "source": "backend/app/mcp/tools/transactions.py"
  },
  {
    "name": "create_transaction",
    "description": "Create a new transaction for the authenticated user. Triggers budget-overrun notifications when the affected budget crosses 80% or 100% of its cap.",
    "group": "transactions",
    "effect": "write",
    "source": "backend/app/mcp/tools/transactions.py"
  },
  {
    "name": "update_transaction",
    "description": "Update an existing transaction (the 'correct useful data' loop). Pass the transaction_id plus only the fields you want to change. Re-evaluates budget thresholds after the change.",
    "group": "transactions",
    "effect": "write",
    "source": "backend/app/mcp/tools/transactions.py"
  },
  {
    "name": "list_trips",
    "description": "List the user's trips. Filter by status (planned/active/completed).",
    "group": "trips",
    "effect": "read",
    "source": "backend/app/mcp/tools/trips.py"
  },
  {
    "name": "create_trip",
    "description": "Create a new trip. Attach budget lines and transactions to it via trip_id on create_budget / create_transaction for rolled-up trip spending.",
    "group": "trips",
    "effect": "write",
    "source": "backend/app/mcp/tools/trips.py"
  },
  {
    "name": "update_trip",
    "description": "Update an existing trip. Pass trip_id plus the fields to change.",
    "group": "trips",
    "effect": "write",
    "source": "backend/app/mcp/tools/trips.py"
  },
  {
    "name": "get_trip_summary",
    "description": "Return a rolled-up summary for one trip: total budgeted, total spent, per-category breakdown, and linked transaction count.",
    "group": "trips",
    "effect": "read",
    "source": "backend/app/mcp/tools/trips.py"
  },
  {
    "name": "list_views",
    "description": "List the user's saved Money Views (creating a default view if none exists) along with available built-in view presets.",
    "group": "views",
    "effect": "read",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "get_view_config",
    "description": "Fetch a saved Money View's metadata and YAML or JSON config text by slug.",
    "group": "views",
    "effect": "read",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "upsert_view_config",
    "description": "Create or update a Money View from a YAML string (`config_yaml`) or JSON object (`config`). Validates against MoneyViewConfig and returns saved summary + YAML.",
    "group": "views",
    "effect": "write",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "delete_view",
    "description": "Delete a saved Money View by slug.",
    "group": "views",
    "effect": "write",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "preview_view_data",
    "description": "Render live KPI and chart data for a view config (`config_yaml` or `config`), a saved `slug`, or the user's default view so you can verify computed outputs.",
    "group": "views",
    "effect": "read",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "apply_view_preset",
    "description": "Apply a built-in Money View preset by `preset_id`, optionally customizing `slug` or marking it as the default view (`set_default`).",
    "group": "views",
    "effect": "write",
    "source": "backend/app/mcp/tools/views.py"
  },
  {
    "name": "list_savings_goals",
    "description": "List the authenticated user's savings goals. Optionally filter by category.",
    "group": "goals_debts",
    "effect": "read",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "create_savings_goal",
    "description": "Create a new savings goal.",
    "group": "goals_debts",
    "effect": "write",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "contribute_savings_goal",
    "description": "Contribute a positive amount toward an existing savings goal.",
    "group": "goals_debts",
    "effect": "write",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "list_debts",
    "description": "List the authenticated user's debts ordered by interest rate descending.",
    "group": "goals_debts",
    "effect": "read",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "create_debt",
    "description": "Create a new debt record.",
    "group": "goals_debts",
    "effect": "write",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "update_debt",
    "description": "Update an existing debt record. Pass debt_id plus fields to change.",
    "group": "goals_debts",
    "effect": "write",
    "source": "backend/app/mcp/tools/goals_debts.py"
  },
  {
    "name": "get_preferences",
    "description": "Get the authenticated user's non-secret preferences (currency, default_date_range_days, items_per_page, ai_auto_suggestions, ai_provider, ai_model).",
    "group": "setup",
    "effect": "read",
    "source": "backend/app/mcp/tools/setup.py"
  },
  {
    "name": "update_preferences",
    "description": "Update user preferences (currency, default_date_range_days, items_per_page, ai_auto_suggestions, ai_provider, ai_model). Pass '' to clear ai_provider or ai_model.",
    "group": "setup",
    "effect": "write",
    "source": "backend/app/mcp/tools/setup.py"
  },
  {
    "name": "bulk_setup_workspace",
    "description": "Validate and atomically bootstrap an Aegis workspace (preferences, budgets, savings_goals, debts, plans, and YAML/JSON views). Set dry_run=true to validate all inputs and inspect the summary without writing to the database.",
    "group": "setup",
    "effect": "write",
    "source": "backend/app/mcp/tools/setup.py"
  }
] as const;
