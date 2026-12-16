"use client";

import type { CSSProperties } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  AlertCircle,
  AreaChart as AreaChartIcon,
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  Calendar,
  GanttChartSquare,
  List,
  Minus,
  PieChart as PieChartIcon,
  Sparkles,
  Target,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { cn, formatCurrency } from "@/lib/utils";
import type { RenderedWidget, WidgetType } from "@/types/money-view";

const CHART_COLORS = [
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
];

const WIDGET_ICON: Record<WidgetType, LucideIcon> = {
  kpi_card: Activity,
  bar_chart: BarChart3,
  line_area_chart: AreaChartIcon,
  donut_chart: PieChartIcon,
  budget_progress: Wallet,
  goal_tracker: Target,
  gantt_timeline: GanttChartSquare,
  transactions_table: List,
  ai_summary: Sparkles,
};

const BASIS_STYLES: Record<
  RenderedWidget["basis"],
  { bg: string; color: string; border: string }
> = {
  actual: {
    bg: "color-mix(in oklab, var(--ok) 12%, transparent)",
    color: "var(--ok)",
    border: "color-mix(in oklab, var(--ok) 28%, transparent)",
  },
  planned: {
    bg: "var(--pane-2)",
    color: "var(--fg-2)",
    border: "var(--pane-edge)",
  },
  forecast: {
    bg: "color-mix(in oklab, var(--warn) 14%, transparent)",
    color: "var(--warn)",
    border: "color-mix(in oklab, var(--warn) 30%, transparent)",
  },
  mixed: {
    bg: "var(--accent-soft)",
    color: "var(--accent)",
    border: "var(--pane-edge)",
  },
};

const TOOLTIP_STYLE: CSSProperties = {
  background: "var(--pane)",
  border: "1px solid var(--pane-edge)",
  borderRadius: "12px",
  boxShadow: "0 10px 28px -8px color-mix(in oklab, var(--fg) 14%, transparent)",
  color: "var(--fg)",
  fontFamily: "var(--font-ui)",
  fontVariantNumeric: "tabular-nums",
  fontSize: "12px",
  padding: "10px 14px",
};

const AXIS_TICK_STYLE = {
  fontSize: 11,
  fill: "var(--dim)",
  fontFamily: "var(--font-ui)",
};

const LEGEND_STYLE: CSSProperties = {
  paddingTop: "12px",
  fontSize: "12px",
  fontFamily: "var(--font-ui)",
  color: "var(--fg-2)",
};

type JsonRecord = Record<string, unknown>;

function asRecord(val: unknown): JsonRecord | null {
  return val && typeof val === "object" && !Array.isArray(val)
    ? (val as JsonRecord)
    : null;
}

function asRecords(val: unknown): JsonRecord[] {
  if (!Array.isArray(val)) return [];
  return val.filter((item): item is JsonRecord => asRecord(item) !== null);
}

function asNum(val: unknown): number | null {
  if (typeof val === "number" && Number.isFinite(val)) return val;
  if (typeof val === "string" && val.trim() !== "") {
    const parsed = Number(val);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function asStr(val: unknown): string | null {
  return typeof val === "string" && val.trim().length > 0 ? val : null;
}

function firstArray(data: JsonRecord, keys: string[]): JsonRecord[] {
  for (const key of keys) {
    const found = asRecords(data[key]);
    if (found.length > 0) return found;
  }
  return [];
}

function formatCompactAxis(value: number, currency: string): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (abs >= 10_000) return `${(value / 1_000).toFixed(0)}k`;
  return formatCurrency(value, currency);
}

function formatTooltipValue(
  value: unknown,
  currency: string,
  isPercent = false,
): string {
  const num = asNum(value);
  if (num === null) return String(value ?? "");
  return isPercent ? `${num.toFixed(1)}%` : formatCurrency(num, currency);
}

function EmptyWidgetBody({ message = "No records in this scope yet." }: { message?: string }) {
  return (
    <div
      className="flex items-center justify-center rounded-xl border border-dashed py-10 px-4 text-center font-sans text-xs"
      style={{
        borderColor: "var(--pane-edge)",
        background: "var(--pane-2)",
        color: "var(--dim)",
      }}
    >
      {message}
    </div>
  );
}

function KpiCardBody({ widget }: { widget: RenderedWidget }) {
  const data = widget.data;
  const metric = asStr(data.metric) ?? "";
  const isPercent =
    data.unit === "percent" ||
    data.format === "percent" ||
    data.is_percent === true ||
    data.is_percentage === true ||
    metric === "savings_rate" ||
    (widget.title.toLowerCase().includes("savings rate") &&
      data.unit !== "currency");

  const value = asNum(data.value ?? data.current ?? data.total ?? data.amount);
  const formatted = asStr(data.formatted);
  const previous = asNum(
    data.previous_value ?? data.previous ?? data.prev_value,
  );
  const deltaRaw = asNum(data.delta);
  let deltaPct = asNum(
    data.change_percent ??
      data.delta_percent ??
      data.delta_pct ??
      data.change_pct,
  );
  if (deltaPct === null && value !== null && previous !== null && previous !== 0) {
    deltaPct = ((value - previous) / Math.abs(previous)) * 100;
  }

  const lowerIsBetter =
    data.higher_is_better === false ||
    metric === "total_expense" ||
    metric === "burn_rate" ||
    metric === "debt_total";

  const deltaPositive = deltaPct !== null && deltaPct > 0;
  const deltaNegative = deltaPct !== null && deltaPct < 0;
  const isGoodDelta =
    deltaPct === null
      ? true
      : lowerIsBetter
        ? deltaPct <= 0
        : deltaPct >= 0;

  const subtext =
    asStr(data.note) ?? asStr(data.sublabel) ?? asStr(data.label);
  const count = asNum(data.count ?? data.transaction_count);

  if (value === null && !formatted) {
    return <EmptyWidgetBody message="No metric value available." />;
  }

  const displayValue =
    formatted ??
    (value !== null
      ? isPercent
        ? `${value.toFixed(1)}%`
        : formatCurrency(value, widget.currency)
      : "—");

  return (
    <div className="flex flex-col justify-between gap-4 py-2">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div
          className="text-3xl font-semibold tracking-tight tabular-nums leading-none"
          style={{ color: "var(--fg)" }}
        >
          {displayValue}
        </div>
        {deltaPct !== null ? (
          <span
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-sans text-xs font-medium tabular-nums"
            style={{
              background: isGoodDelta
                ? "color-mix(in oklab, var(--ok) 14%, transparent)"
                : "color-mix(in oklab, var(--warn) 16%, transparent)",
              color: isGoodDelta ? "var(--ok)" : "var(--warn)",
            }}
          >
            {deltaPositive ? (
              <ArrowUpRight size={13} />
            ) : deltaNegative ? (
              <ArrowDownRight size={13} />
            ) : (
              <Minus size={13} />
            )}
            {deltaPositive ? "+" : ""}
            {deltaPct.toFixed(1)}%
          </span>
        ) : deltaRaw !== null ? (
          <span
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-sans text-xs font-medium tabular-nums"
            style={{
              background: "var(--pane-2)",
              color: "var(--fg-2)",
            }}
          >
            {deltaRaw > 0 ? "+" : ""}
            {isPercent
              ? `${deltaRaw.toFixed(1)}%`
              : formatCurrency(deltaRaw, widget.currency)}
          </span>
        ) : null}
      </div>

      <div
        className="flex flex-wrap items-center gap-x-3 gap-y-1 font-sans text-xs tabular-nums"
        style={{ color: "var(--dim)" }}
      >
        {previous !== null && (
          <span>
            Previous:{" "}
            <span className="font-medium tabular-nums" style={{ color: "var(--fg-2)" }}>
              {isPercent
                ? `${previous.toFixed(1)}%`
                : formatCurrency(previous, widget.currency)}
            </span>
          </span>
        )}
        {count !== null && (
          <span>
            {count.toLocaleString()} {count === 1 ? "entry" : "entries"}
          </span>
        )}
        {subtext && <span>{subtext}</span>}
      </div>
    </div>
  );
}

function BarChartBody({ widget }: { widget: RenderedWidget }) {
  const rawRows = firstArray(widget.data, [
    "items",
    "bars",
    "series",
    "categories",
    "points",
    "data",
  ]);
  if (rawRows.length === 0) {
    return <EmptyWidgetBody message="No bar chart data for this period." />;
  }

  const hasBudgetActual = rawRows.some(
    (r) =>
      asNum(r.budget ?? r.budget_amount ?? r.planned) !== null &&
      asNum(r.actual ?? r.spent ?? r.actual_spent) !== null,
  );
  const hasIncomeExpense = rawRows.some(
    (r) =>
      asNum(r.income) !== null && asNum(r.expense ?? r.expenses) !== null,
  );
  const hasTargetCurrent = rawRows.some(
    (r) => asNum(r.target) !== null && asNum(r.current) !== null,
  );

  const normalized = rawRows.map((row) => {
    const label =
      asStr(
        row.label ??
          row.name ??
          row.category ??
          row.month ??
          row.period ??
          row.group ??
          row.x,
      ) ?? "Item";
    const color = asStr(row.color);
    if (hasBudgetActual) {
      return {
        label,
        planned: asNum(row.budget ?? row.budget_amount ?? row.planned) ?? 0,
        actual: asNum(row.actual ?? row.spent ?? row.actual_spent) ?? 0,
      };
    }
    if (hasIncomeExpense) {
      return {
        label,
        income: asNum(row.income) ?? 0,
        expenses: asNum(row.expense ?? row.expenses) ?? 0,
      };
    }
    if (hasTargetCurrent) {
      return {
        label,
        target: asNum(row.target) ?? 0,
        current: asNum(row.current) ?? 0,
      };
    }
    return {
      label,
      value:
        asNum(
          row.value ?? row.amount ?? row.total ?? row.spent ?? row.balance ?? row.y,
        ) ?? 0,
      color,
    };
  });

  const barKeys = hasBudgetActual
    ? [
        { key: "planned", name: "Planned", color: "var(--chart-2)" },
        { key: "actual", name: "Actual", color: "var(--chart-1)" },
      ]
    : hasIncomeExpense
      ? [
          { key: "income", name: "Income", color: "var(--chart-1)" },
          { key: "expenses", name: "Expenses", color: "var(--chart-5)" },
        ]
      : hasTargetCurrent
        ? [
            { key: "target", name: "Target", color: "var(--chart-2)" },
            { key: "current", name: "Current", color: "var(--chart-1)" },
          ]
        : null;

  return (
    <div className="chart-responsive">
      <ResponsiveContainer width="100%" height={240}>
        <BarChart
          data={normalized}
          margin={{ top: 10, right: 8, left: 0, bottom: 2 }}
          barCategoryGap="24%"
        >
          <CartesianGrid
            stroke="var(--pane-edge)"
            strokeOpacity={0.75}
            strokeDasharray="4 4"
            vertical={false}
          />
          <XAxis
            dataKey="label"
            tick={AXIS_TICK_STYLE}
            tickLine={false}
            axisLine={false}
            dy={6}
          />
          <YAxis
            tick={AXIS_TICK_STYLE}
            tickFormatter={(v: number) => formatCompactAxis(v, widget.currency)}
            tickLine={false}
            axisLine={false}
            width={68}
          />
          <Tooltip
            formatter={(v) => formatTooltipValue(v, widget.currency)}
            contentStyle={TOOLTIP_STYLE}
            itemStyle={{ color: "var(--fg)", fontVariantNumeric: "tabular-nums" }}
            labelStyle={{ color: "var(--dim)", fontWeight: 600, marginBottom: 4 }}
            cursor={{ fill: "var(--pane-2)", opacity: 0.65 }}
          />
          {barKeys ? (
            <>
              <Legend
                wrapperStyle={LEGEND_STYLE}
                iconType="circle"
                iconSize={8}
              />
              {barKeys.map((series) => (
                <Bar
                  key={series.key}
                  dataKey={series.key}
                  name={series.name}
                  fill={series.color}
                  radius={[8, 8, 0, 0]}
                  maxBarSize={42}
                  isAnimationActive={false}
                />
              ))}
            </>
          ) : (
            <Bar
              dataKey="value"
              radius={[8, 8, 0, 0]}
              maxBarSize={44}
              isAnimationActive={false}
            >
              {normalized.map((entry, idx) => (
                <Cell
                  key={`${entry.label}-${idx}`}
                  fill={
                    ("color" in entry && entry.color) ||
                    CHART_COLORS[idx % CHART_COLORS.length]
                  }
                />
              ))}
            </Bar>
          )}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

const SERIES_META: Record<string, { label: string; color: string }> = {
  income: { label: "Income", color: "var(--chart-1)" },
  projected_income: { label: "Projected income", color: "var(--chart-2)" },
  expense: { label: "Expenses", color: "var(--chart-5)" },
  expenses: { label: "Expenses", color: "var(--chart-5)" },
  projected_expenses: { label: "Projected expenses", color: "var(--chart-5)" },
  net: { label: "Net", color: "var(--chart-2)" },
  net_cashflow: { label: "Net cashflow", color: "var(--chart-2)" },
  cumulative: { label: "Cumulative balance", color: "var(--chart-1)" },
  balance: { label: "Balance", color: "var(--chart-1)" },
  cumulative_balance: { label: "Cumulative balance", color: "var(--chart-1)" },
  projected_balance: { label: "Projected balance", color: "var(--chart-1)" },
  actual: { label: "Actual", color: "var(--chart-1)" },
  projected: { label: "Projected", color: "var(--chart-3)" },
  value: { label: "Value", color: "var(--chart-1)" },
};

function LineAreaChartBody({ widget }: { widget: RenderedWidget }) {
  const rawRows = firstArray(widget.data, [
    "points",
    "series",
    "items",
    "forecast",
    "data",
  ]);
  if (rawRows.length === 0) {
    return <EmptyWidgetBody message="No trend points for this period." />;
  }

  const ignoredKeys = new Set([
    "date",
    "period",
    "month",
    "week",
    "label",
    "x",
    "is_forecast",
    "projected_flag",
    "assumptions",
  ]);

  const discoveredKeys: string[] = [];
  for (const row of rawRows) {
    for (const [key, val] of Object.entries(row)) {
      if (ignoredKeys.has(key)) continue;
      if (asNum(val) !== null && !discoveredKeys.includes(key)) {
        discoveredKeys.push(key);
      }
    }
  }

  const preferredOrder = Object.keys(SERIES_META);
  const seriesKeys = discoveredKeys.sort((a, b) => {
    const ia = preferredOrder.indexOf(a);
    const ib = preferredOrder.indexOf(b);
    if (ia === -1 && ib === -1) return a.localeCompare(b);
    if (ia === -1) return 1;
    if (ib === -1) return -1;
    return ia - ib;
  });

  if (seriesKeys.length === 0) {
    return <EmptyWidgetBody message="No numeric series to plot." />;
  }

  const chartData = rawRows.map((row) => {
    const xLabel =
      asStr(row.date ?? row.period ?? row.month ?? row.week ?? row.label ?? row.x) ??
      "";
    const entry: Record<string, string | number> = { xLabel };
    for (const key of seriesKeys) {
      const n = asNum(row[key]);
      if (n !== null) entry[key] = n;
    }
    return entry;
  });

  const assumptions = asStr(widget.data.assumptions);
  const safeId = widget.id.replace(/[^a-zA-Z0-9_-]/g, "_");

  return (
    <div className="space-y-2.5">
      {assumptions && (
        <p className="font-sans text-xs" style={{ color: "var(--dim)" }}>
          {assumptions}
        </p>
      )}
      <div className="chart-responsive">
        <ResponsiveContainer width="100%" height={240}>
          <AreaChart data={chartData} margin={{ top: 10, right: 8, left: 0, bottom: 2 }}>
            <defs>
              {seriesKeys.map((key, idx) => {
                const color =
                  SERIES_META[key]?.color ?? CHART_COLORS[idx % CHART_COLORS.length];
                return (
                  <linearGradient
                    key={key}
                    id={`grad-${safeId}-${key}`}
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="1"
                  >
                    <stop offset="0%" stopColor={color} stopOpacity={0.24} />
                    <stop offset="95%" stopColor={color} stopOpacity={0.01} />
                  </linearGradient>
                );
              })}
            </defs>
            <CartesianGrid
              stroke="var(--pane-edge)"
              strokeOpacity={0.75}
              strokeDasharray="4 4"
              vertical={false}
            />
            <XAxis
              dataKey="xLabel"
              tick={AXIS_TICK_STYLE}
              tickLine={false}
              axisLine={false}
              dy={6}
            />
            <YAxis
              tick={AXIS_TICK_STYLE}
              tickFormatter={(v: number) => formatCompactAxis(v, widget.currency)}
              tickLine={false}
              axisLine={false}
              width={68}
            />
            <Tooltip
              formatter={(v) => formatTooltipValue(v, widget.currency)}
              contentStyle={TOOLTIP_STYLE}
              itemStyle={{ color: "var(--fg)", fontVariantNumeric: "tabular-nums" }}
              labelStyle={{ color: "var(--dim)", fontWeight: 600, marginBottom: 4 }}
              cursor={{ stroke: "var(--pane-edge-2)", strokeDasharray: "4 4" }}
            />
            {seriesKeys.length > 1 && (
              <Legend
                wrapperStyle={LEGEND_STYLE}
                iconType="circle"
                iconSize={8}
              />
            )}
            {seriesKeys.map((key, idx) => {
              const meta = SERIES_META[key];
              const color = meta?.color ?? CHART_COLORS[idx % CHART_COLORS.length];
              const label = meta?.label ?? key.replace(/_/g, " ");
              return (
                <Area
                  key={key}
                  type="monotone"
                  dataKey={key}
                  name={label}
                  stroke={color}
                  fill={`url(#grad-${safeId}-${key})`}
                  strokeWidth={2.25}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  dot={false}
                  activeDot={{ r: 4, fill: color, stroke: "var(--pane)", strokeWidth: 2 }}
                  isAnimationActive={false}
                />
              );
            })}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function DonutChartBody({ widget }: { widget: RenderedWidget }) {
  const rawSlices = firstArray(widget.data, [
    "slices",
    "items",
    "segments",
    "categories",
    "data",
  ]);
  if (rawSlices.length === 0) {
    return <EmptyWidgetBody message="No breakdown slices for this period." />;
  }

  const slices = rawSlices
    .map((row, idx) => {
      const label =
        asStr(row.label ?? row.name ?? row.category ?? row.group) ??
        `Group ${idx + 1}`;
      const value =
        asNum(row.value ?? row.amount ?? row.total ?? row.spent) ?? 0;
      const color =
        asStr(row.color) ?? CHART_COLORS[idx % CHART_COLORS.length];
      const pct = asNum(
        row.share_percent ?? row.percent ?? row.percentage ?? row.share,
      );
      return { label, value, color, pct };
    })
    .filter((s) => s.value > 0);

  if (slices.length === 0) {
    return <EmptyWidgetBody message="All categories are zero in this scope." />;
  }

  const total =
    asNum(widget.data.total) ?? slices.reduce((sum, s) => sum + s.value, 0);

  return (
    <div className="grid grid-cols-1 sm:grid-cols-[190px_1fr] items-center gap-4">
      <div className="h-[190px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="label"
              cx="50%"
              cy="50%"
              innerRadius={48}
              outerRadius={78}
              paddingAngle={3}
              isAnimationActive={false}
            >
              {slices.map((s, idx) => (
                <Cell key={`${s.label}-${idx}`} fill={s.color} />
              ))}
            </Pie>
            <Tooltip
              formatter={(v) => formatTooltipValue(v, widget.currency)}
              contentStyle={TOOLTIP_STYLE}
              itemStyle={{ color: "var(--fg)", fontVariantNumeric: "tabular-nums" }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="space-y-2.5 max-h-[210px] overflow-y-auto pr-1">
        {slices.map((slice, idx) => {
          const share =
            slice.pct ?? (total > 0 ? (slice.value / total) * 100 : 0);
          return (
            <div
              key={`${slice.label}-${idx}`}
              className="flex items-center justify-between gap-3 font-sans text-xs"
            >
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className="h-2.5 w-2.5 rounded-full shrink-0"
                  style={{ background: slice.color }}
                />
                <span
                  className="truncate capitalize font-medium"
                  style={{ color: "var(--fg)" }}
                >
                  {slice.label}
                </span>
              </div>
              <div className="flex items-center gap-2.5 shrink-0 font-sans tabular-nums">
                <span className="font-medium" style={{ color: "var(--fg-2)" }}>
                  {formatCurrency(slice.value, widget.currency)}
                </span>
                <span
                  className="w-10 text-right"
                  style={{ color: "var(--dim)" }}
                >
                  {share.toFixed(0)}%
                </span>
              </div>
            </div>
          );
        })}
        <div
          className="flex items-center justify-between pt-2.5 mt-1 border-t font-sans text-xs"
          style={{ borderColor: "var(--pane-edge)", color: "var(--dim)" }}
        >
          <span>Total</span>
          <span className="font-semibold tabular-nums" style={{ color: "var(--fg)" }}>
            {formatCurrency(total, widget.currency)}
          </span>
        </div>
      </div>
    </div>
  );
}

function BudgetProgressBody({ widget }: { widget: RenderedWidget }) {
  const rows = firstArray(widget.data, [
    "items",
    "budgets",
    "buckets",
    "comparisons",
    "rows",
  ]);
  if (rows.length === 0) {
    return <EmptyWidgetBody message="No budgets or buckets configured yet." />;
  }

  return (
    <div className="space-y-3.5">
      {rows.map((row, idx) => {
        const name =
          asStr(row.name ?? row.category ?? row.label ?? row.bucket ?? row.group) ??
          `Budget ${idx + 1}`;
        const limit = asNum(
          row.budget ??
            row.limit ??
            row.budget_amount ??
            row.target ??
            row.allocated,
        );
        const spent = asNum(
          row.spent ?? row.actual ?? row.actual_spent ?? row.used ?? row.amount,
        );
        const targetPct = asNum(row.target_pct);
        const actualPct = asNum(row.actual_pct);
        let pct = asNum(row.percent ?? row.usage_percent ?? row.pct ?? row.ratio);
        if (pct === null && limit !== null && limit > 0 && spent !== null) {
          pct = (spent / limit) * 100;
        } else if (pct === null && actualPct !== null) {
          pct = actualPct;
        }
        const safePct = pct ?? 0;
        const overBudget =
          row.over_budget === true ||
          row.is_over === true ||
          (limit !== null && spent !== null && spent > limit) ||
          (targetPct !== null && actualPct !== null && actualPct > targetPct) ||
          safePct > 100;

        const barColor = overBudget
          ? "var(--bad)"
          : safePct >= 80
            ? "var(--warn)"
            : "var(--accent)";

        return (
          <div key={`${name}-${idx}`} className="space-y-1.5">
            <div className="flex items-baseline justify-between gap-2 font-sans text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className="font-medium capitalize truncate"
                  style={{ color: "var(--fg)" }}
                >
                  {name}
                </span>
                {targetPct !== null && (
                  <span
                    className="rounded-full px-2 py-0.5 font-sans text-[11px] tabular-nums"
                    style={{
                      background: "var(--pane-2)",
                      color: "var(--dim)",
                    }}
                  >
                    target {targetPct.toFixed(0)}%
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 font-sans text-xs tabular-nums shrink-0">
                {spent !== null && limit !== null ? (
                  <span style={{ color: "var(--fg-2)" }}>
                    {formatCurrency(spent, widget.currency)} /{" "}
                    {formatCurrency(limit, widget.currency)}
                  </span>
                ) : spent !== null ? (
                  <span style={{ color: "var(--fg-2)" }}>
                    {formatCurrency(spent, widget.currency)}
                  </span>
                ) : null}
                <span
                  className="font-medium"
                  style={{
                    color: overBudget ? "var(--bad)" : "var(--dim)",
                  }}
                >
                  {safePct.toFixed(0)}%
                </span>
              </div>
            </div>
            <div
              className="h-2 w-full rounded-full overflow-hidden"
              style={{ background: "var(--pane-2)" }}
            >
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.min(Math.max(safePct, 0), 100)}%`,
                  background: barColor,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function GoalTrackerBody({ widget }: { widget: RenderedWidget }) {
  const goalRows = asRecords(widget.data.goals);
  const debtRows = asRecords(widget.data.debts);
  const genericRows =
    goalRows.length === 0 && debtRows.length === 0
      ? firstArray(widget.data, ["items", "rows"])
      : [];

  const renderGoalCard = (row: JsonRecord, idx: number, kind: "goal" | "debt") => {
    const name =
      asStr(row.name ?? row.title ?? row.goal ?? row.label) ??
      `${kind === "debt" ? "Debt" : "Goal"} ${idx + 1}`;
    const isDebt =
      kind === "debt" ||
      (asNum(row.balance) !== null && asNum(row.original_balance) !== null);

    const originalBalance = asNum(row.original_balance);
    const balance = asNum(row.balance);

    const current = isDebt && originalBalance !== null && balance !== null
      ? Math.max(originalBalance - balance, 0)
      : (asNum(
          row.current_amount ??
            row.current ??
            row.saved ??
            row.paid ??
            row.progress_amount,
        ) ?? 0);
    const target = isDebt && originalBalance !== null
      ? originalBalance
      : (asNum(row.target_amount ?? row.target ?? row.goal_amount ?? row.total) ??
          0);

    let pct = asNum(
      row.paid_percent ?? row.percent ?? row.progress ?? row.progress_percent ?? row.pct,
    );
    if (pct === null) {
      pct = target > 0 ? (current / target) * 100 : 0;
    }

    const deadline = asStr(
      row.deadline ?? row.target_date ?? row.eta ?? row.due_date,
    );
    const monthsLeft = asNum(row.months_remaining);
    const apr = asNum(row.interest_rate);
    const minPayment = asNum(row.minimum_payment);
    const status = asStr(row.status);
    const barColor =
      pct >= 100
        ? "var(--ok)"
        : status === "at_risk"
          ? "var(--warn)"
          : isDebt
            ? "var(--chart-2)"
            : "var(--accent)";

    return (
      <div
        key={`${kind}-${asStr(row.id) ?? name}-${idx}`}
        className="rounded-xl border p-3.5 space-y-2.5"
        style={{
          borderColor: "var(--pane-edge)",
          background: "var(--pane-2)",
        }}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div
              className="text-sm font-medium truncate"
              style={{ color: "var(--fg)" }}
            >
              {name}
            </div>
            {(deadline ||
              monthsLeft !== null ||
              apr !== null ||
              minPayment !== null ||
              status) && (
              <div
                className="flex flex-wrap items-center gap-2 mt-1 font-sans text-xs tabular-nums"
                style={{ color: "var(--dim)" }}
              >
                {deadline && (
                  <span className="inline-flex items-center gap-1">
                    <Calendar size={11} /> {deadline}
                  </span>
                )}
                {monthsLeft !== null && <span>{monthsLeft} mo runway</span>}
                {apr !== null && <span>{apr.toFixed(1)}% APR</span>}
                {minPayment !== null && (
                  <span>min {formatCurrency(minPayment, widget.currency)}</span>
                )}
                {status && (
                  <span className="capitalize">
                    {status.replace(/_/g, " ")}
                  </span>
                )}
              </div>
            )}
          </div>
          <span
            className="font-sans text-xs font-semibold tabular-nums shrink-0"
            style={{ color: barColor }}
          >
            {pct.toFixed(0)}%
          </span>
        </div>

        <div
          className="h-2 w-full rounded-full overflow-hidden"
          style={{ background: "var(--pane)" }}
        >
          <div
            className="h-full rounded-full transition-all duration-300"
            style={{
              width: `${Math.min(Math.max(pct, 0), 100)}%`,
              background: barColor,
            }}
          />
        </div>

        <div
          className="flex items-center justify-between font-sans text-xs tabular-nums"
          style={{ color: "var(--dim)" }}
        >
          {isDebt && balance !== null ? (
            <>
              <span className="font-medium" style={{ color: "var(--fg-2)" }}>
                {formatCurrency(balance, widget.currency)} left
              </span>
              <span>of {formatCurrency(target, widget.currency)}</span>
            </>
          ) : (
            <>
              <span className="font-medium" style={{ color: "var(--fg-2)" }}>
                {formatCurrency(current, widget.currency)}
              </span>
              <span>target {formatCurrency(target, widget.currency)}</span>
            </>
          )}
        </div>
      </div>
    );
  };

  if (
    goalRows.length === 0 &&
    debtRows.length === 0 &&
    genericRows.length === 0
  ) {
    return <EmptyWidgetBody message="No goals or debt targets tracked yet." />;
  }

  const showSectionLabels = goalRows.length > 0 && debtRows.length > 0;

  return (
    <div className="space-y-3">
      {goalRows.length > 0 && (
        <div className="space-y-2.5">
          {showSectionLabels && (
            <div
              className="font-sans text-xs font-semibold"
              style={{ color: "var(--dim)" }}
            >
              Savings Goals
            </div>
          )}
          {goalRows.map((row, idx) => renderGoalCard(row, idx, "goal"))}
        </div>
      )}
      {debtRows.length > 0 && (
        <div className="space-y-2.5">
          {showSectionLabels && (
            <div
              className="font-sans text-xs font-semibold"
              style={{ color: "var(--dim)" }}
            >
              Debt Paydown
            </div>
          )}
          {debtRows.map((row, idx) => renderGoalCard(row, idx, "debt"))}
        </div>
      )}
      {genericRows.length > 0 && (
        <div className="space-y-2.5">
          {genericRows.map((row, idx) => renderGoalCard(row, idx, "goal"))}
        </div>
      )}
    </div>
  );
}

function GanttTimelineBody({ widget }: { widget: RenderedWidget }) {
  const rows = firstArray(widget.data, ["tasks", "items", "timeline", "rows"]);
  if (rows.length === 0) {
    return <EmptyWidgetBody message="No timeline tasks in this scope." />;
  }

  const parsed = rows.map((row, idx) => {
    const title =
      asStr(row.title ?? row.name ?? row.label) ?? `Task ${idx + 1}`;
    const startStr = asStr(row.start ?? row.start_date) ?? "";
    const endStr = asStr(row.end ?? row.end_date) ?? startStr;
    const startMs = startStr ? Date.parse(startStr) : Number.NaN;
    const endMs = endStr ? Date.parse(endStr) : startMs;
    const rawProgress = asNum(row.progress) ?? 0;
    const progress =
      rawProgress > 0 && rawProgress <= 1 && row.progress_unit !== "percent"
        ? rawProgress * 100
        : rawProgress;
    const status = asStr(row.status);
    const priority = asStr(row.priority);
    const amount = asNum(row.amount);
    return {
      title,
      startStr,
      endStr,
      startMs,
      endMs,
      currency: asStr(row.currency) ?? widget.currency,
      progress: Math.min(Math.max(progress, 0), 100),
      status,
      priority,
      amount,
    };
  });

  const validTimes = parsed.filter(
    (p) => Number.isFinite(p.startMs) && Number.isFinite(p.endMs),
  );
  const minMs =
    validTimes.length > 0
      ? Math.min(...validTimes.map((p) => p.startMs))
      : 0;
  const maxMs =
    validTimes.length > 0
      ? Math.max(...validTimes.map((p) => Math.max(p.endMs, p.startMs)))
      : 1;
  const spanMs = Math.max(maxMs - minMs, 86_400_000);

  return (
    <div className="space-y-3">
      {validTimes.length > 0 && (
        <div
          className="flex items-center justify-between font-sans text-xs tabular-nums"
          style={{ color: "var(--dim)" }}
        >
          <span>{new Date(minMs).toISOString().slice(0, 10)}</span>
          <span>{new Date(maxMs).toISOString().slice(0, 10)}</span>
        </div>
      )}
      <div className="space-y-2.5">
        {parsed.map((task, idx) => {
          const valid =
            Number.isFinite(task.startMs) && Number.isFinite(task.endMs);
          const leftPct = valid ? ((task.startMs - minMs) / spanMs) * 100 : 0;
          const rawWidth = valid
            ? ((Math.max(task.endMs, task.startMs) - task.startMs) / spanMs) *
              100
            : 100;
          const widthPct = Math.min(Math.max(rawWidth, 6), 100 - leftPct);
          const atRisk =
            task.status === "at_risk" || task.priority === "critical";

          return (
            <div key={`${task.title}-${idx}`} className="space-y-1">
              <div className="flex items-center justify-between gap-2 font-sans text-xs">
                <span
                  className="font-medium truncate"
                  style={{ color: "var(--fg)" }}
                >
                  {task.title}
                </span>
                <div
                  className="flex items-center gap-2 font-sans text-xs tabular-nums shrink-0"
                  style={{ color: "var(--dim)" }}
                >
                  {task.amount !== null && (
                    <span className="font-medium" style={{ color: "var(--fg-2)" }}>
                      {formatCurrency(task.amount, task.currency)}
                    </span>
                  )}
                  {task.startStr && (
                    <span>
                      {task.startStr}
                      {task.endStr && task.endStr !== task.startStr
                        ? ` → ${task.endStr}`
                        : ""}
                    </span>
                  )}
                  <span>{task.progress.toFixed(0)}%</span>
                </div>
              </div>
              <div
                className="relative h-4 w-full rounded-lg overflow-hidden"
                style={{ background: "var(--pane-2)" }}
              >
                <div
                  className="absolute top-0.5 bottom-0.5 rounded transition-all"
                  style={{
                    left: `${leftPct}%`,
                    width: `${widthPct}%`,
                    background: atRisk
                      ? "color-mix(in oklab, var(--warn) 35%, transparent)"
                      : "color-mix(in oklab, var(--accent) 28%, transparent)",
                    border: `1px solid ${atRisk ? "var(--warn)" : "var(--accent)"}`,
                  }}
                >
                  <div
                    className="h-full rounded-sm"
                    style={{
                      width: `${task.progress}%`,
                      background: atRisk ? "var(--warn)" : "var(--accent)",
                    }}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function TransactionsTableBody({ widget }: { widget: RenderedWidget }) {
  const rows = firstArray(widget.data, ["rows", "transactions", "items"]);
  if (rows.length === 0) {
    return <EmptyWidgetBody message="No transactions match this view's filters." />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left border-collapse font-sans">
        <thead>
          <tr
            className="border-b font-sans text-xs font-medium"
            style={{ borderColor: "var(--pane-edge)", color: "var(--dim)" }}
          >
            <th className="py-2 pr-3 font-medium">Date</th>
            <th className="py-2 pr-3 font-medium">Description</th>
            <th className="py-2 pr-3 font-medium">Category</th>
            <th className="py-2 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => {
            const id = asStr(row.id) ?? String(idx);
            const date = asStr(row.date) ?? "—";
            const desc =
              asStr(row.description ?? row.title ?? row.merchant ?? row.memo) ??
              "—";
            const category = asStr(row.category) ?? "uncategorized";
            const type = asStr(row.type) ?? "expense";
            const amount = asNum(row.amount) ?? 0;
            const rowCurrency = asStr(row.currency) ?? widget.currency;
            const isIncome = (type === "income") === (amount >= 0);

            return (
              <tr
                key={id}
                className="border-b last:border-b-0 text-xs transition-colors hover:bg-[var(--pane-2)]/60"
                style={{ borderColor: "var(--pane-edge)" }}
              >
                <td
                  className="py-2.5 pr-3 font-sans text-xs tabular-nums whitespace-nowrap"
                  style={{ color: "var(--dim)" }}
                >
                  {date.slice(0, 10)}
                </td>
                <td
                  className="py-2.5 pr-3 max-w-[240px] truncate font-medium"
                  style={{ color: "var(--fg)" }}
                >
                  {desc}
                </td>
                <td className="py-2.5 pr-3">
                  <span
                    className="inline-block rounded-full px-2.5 py-0.5 font-sans text-[11px] font-medium capitalize"
                    style={{
                      background: "var(--pane-2)",
                      color: "var(--fg-2)",
                    }}
                  >
                    {category}
                  </span>
                </td>
                <td
                  className="py-2.5 text-right font-sans text-xs font-semibold tabular-nums whitespace-nowrap"
                  style={{ color: isIncome ? "var(--ok)" : "var(--fg)" }}
                >
                  {isIncome ? "+" : "-"}
                  {formatCurrency(Math.abs(amount), rowCurrency)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function AISummaryBody({ widget }: { widget: RenderedWidget }) {
  const data = widget.data;
  const errorMsg = asStr(data.error ?? data.unavailable_reason);
  if (data.configured === false || data.unavailable === true) {
    return (
      <div
        className="flex items-start gap-2.5 rounded-xl border p-3.5 text-xs"
        style={{
          borderColor: "var(--pane-edge)",
          background: "var(--pane-2)",
          color: "var(--dim)",
        }}
      >
        <AlertCircle size={15} className="shrink-0 mt-0.5" style={{ color: "var(--warn)" }} />
        <div>
          <p className="font-medium" style={{ color: "var(--fg)" }}>
            AI summary unavailable
          </p>
          <p className="mt-1">
            {errorMsg ??
              "Configure an AI provider and API key in Settings to generate live commentary for this view."}
          </p>
        </div>
      </div>
    );
  }

  const headline = asStr(data.headline);
  const summary = asStr(
    data.summary ?? data.text ?? data.narrative ?? data.message,
  );
  const bulletsRaw = data.bullets ?? data.highlights ?? data.points;
  const bullets = Array.isArray(bulletsRaw)
    ? bulletsRaw
        .map((b) =>
          typeof b === "string"
            ? b
            : asStr(asRecord(b)?.text ?? asRecord(b)?.message ?? asRecord(b)?.title),
        )
        .filter((s): s is string => Boolean(s))
    : [];
  const insightItems = firstArray(data, ["insights", "recommendations"]);

  if (!headline && !summary && bullets.length === 0 && insightItems.length === 0) {
    return (
      <EmptyWidgetBody
        message={errorMsg ?? "No AI summary generated for this view yet."}
      />
    );
  }

  return (
    <div className="space-y-3 text-sm">
      {headline && (
        <div
          className="flex items-center gap-2 font-medium"
          style={{ color: "var(--fg)" }}
        >
          <Sparkles size={14} style={{ color: "var(--accent)" }} />
          <span>{headline}</span>
        </div>
      )}
      {summary && (
        <p className="leading-relaxed text-xs sm:text-sm" style={{ color: "var(--fg-2)" }}>
          {summary}
        </p>
      )}
      {bullets.length > 0 && (
        <ul className="space-y-1.5 text-xs" style={{ color: "var(--fg-2)" }}>
          {bullets.map((item, idx) => (
            <li key={idx} className="flex items-start gap-2">
              <span style={{ color: "var(--accent)" }}>•</span>
              <span>{item}</span>
            </li>
          ))}
        </ul>
      )}
      {insightItems.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {insightItems.map((item, idx) => {
            const title = asStr(item.title ?? item.category) ?? `Note ${idx + 1}`;
            const body = asStr(item.message ?? item.recommendation ?? item.detail) ?? "";
            const metric = asStr(item.metric);
            return (
              <div
                key={idx}
                className="rounded-xl border p-3.5 text-xs space-y-1"
                style={{
                  borderColor: "var(--pane-edge)",
                  background: "var(--pane-2)",
                }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium" style={{ color: "var(--fg)" }}>
                    {title}
                  </span>
                  {metric && (
                    <span
                      className="font-sans text-xs font-semibold tabular-nums"
                      style={{ color: "var(--accent)" }}
                    >
                      {metric}
                    </span>
                  )}
                </div>
                {body && <p style={{ color: "var(--dim)" }}>{body}</p>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function renderWidgetBody(widget: RenderedWidget) {
  switch (widget.type) {
    case "kpi_card":
      return <KpiCardBody widget={widget} />;
    case "bar_chart":
      return <BarChartBody widget={widget} />;
    case "line_area_chart":
      return <LineAreaChartBody widget={widget} />;
    case "donut_chart":
      return <DonutChartBody widget={widget} />;
    case "budget_progress":
      return <BudgetProgressBody widget={widget} />;
    case "goal_tracker":
      return <GoalTrackerBody widget={widget} />;
    case "gantt_timeline":
      return <GanttTimelineBody widget={widget} />;
    case "transactions_table":
      return <TransactionsTableBody widget={widget} />;
    case "ai_summary":
      return <AISummaryBody widget={widget} />;
  }
}

export function WidgetCard({
  widget,
  className,
}: {
  widget: RenderedWidget;
  className?: string;
}) {
  const basisStyle = BASIS_STYLES[widget.basis] ?? BASIS_STYLES.actual;
  const Icon = WIDGET_ICON[widget.type] ?? Activity;

  return (
    <Card
      className={cn("h-full flex flex-col overflow-hidden rounded-2xl", className)}
      style={{
        background: "var(--pane)",
        borderColor: "var(--pane-edge)",
      }}
    >
      <CardContent className="p-5 flex-1 flex flex-col gap-4">
        {/* Header */}
        <div
          className="flex items-start justify-between gap-3 pb-3 border-b"
          style={{ borderColor: "var(--pane-edge)" }}
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <span
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg mt-0.5"
              style={{
                background: "var(--accent-soft)",
                color: "var(--accent)",
              }}
              aria-hidden="true"
            >
              <Icon size={15} />
            </span>
            <div className="min-w-0 space-y-0.5">
              <h3
                className="font-sans text-sm font-semibold leading-snug truncate m-0"
                style={{ color: "var(--fg)" }}
              >
                {widget.title}
              </h3>
              {widget.subtitle && (
                <p className="font-sans text-xs truncate" style={{ color: "var(--dim)" }}>
                  {widget.subtitle}
                </p>
              )}
            </div>
          </div>
          <span
            className="shrink-0 rounded-full border px-2.5 py-0.5 font-sans text-[11px] font-medium capitalize"
            style={{
              background: basisStyle.bg,
              color: basisStyle.color,
              borderColor: basisStyle.border,
            }}
          >
            {widget.basis}
          </span>
        </div>

        {/* Visualization */}
        <div className="flex-1 min-w-0">
          {typeof widget.data.notice === "string"
            ? <EmptyWidgetBody message={widget.data.notice} />
            : renderWidgetBody(widget)}
        </div>

        {/* Truthful metadata footer */}
        <div
          className="pt-3 border-t flex flex-wrap items-center gap-x-2 gap-y-1.5 font-sans text-xs tabular-nums"
          style={{ borderColor: "var(--pane-edge)", color: "var(--dim)" }}
        >
          <span className="font-medium" style={{ color: "var(--fg-2)" }}>
            {widget.period}
          </span>
          <span aria-hidden="true">·</span>
          <span>{widget.currency}</span>
          <span aria-hidden="true">·</span>
          <span
            className="inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize leading-none"
            style={{
              background: basisStyle.bg,
              color: basisStyle.color,
              borderColor: basisStyle.border,
            }}
          >
            {widget.basis}
          </span>
          <span aria-hidden="true">·</span>
          <span className="truncate" style={{ color: "var(--dim)" }}>
            {widget.filter_scope || "all"}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}
