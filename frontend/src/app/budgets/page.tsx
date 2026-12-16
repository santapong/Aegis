"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { endOfMonth, format } from "date-fns";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { budgetsAPI } from "@/lib/api";
import { financeAPI } from "@/lib/finance-api";
import { useAuthStore } from "@/stores/auth-store";
import { cn, formatCurrency } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { staggerContainer, staggerItem } from "@/lib/animations";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { BudgetCurrencyReview } from "@/components/finance/budget-currency-review";
import {
  Plus,
  Trash2,
  AlertTriangle,
  Pencil,
  Wallet,
  LayoutTemplate,
  Calendar,
} from "lucide-react";
import type { Budget, BudgetComparisonResponse, BudgetTemplate } from "@/types";

// Recharts stays out of this page's static bundle — same split as the
// dashboard charts. ssr:false because Recharts needs ResizeObserver /
// window APIs unavailable during SSR.
const BudgetComparisonChart = dynamic(
  () =>
    import("@/components/charts/budget-comparison-chart").then(
      (m) => m.BudgetComparisonChart
    ),
  { ssr: false, loading: () => <Skeleton height={350} className="rounded-xl" /> }
);

// Render a template's category split. When categories carry a `tier`
// (50/30/20: needs / wants / savings) we group them under tier headers so 9
// rows stay readable; otherwise (zero-based) we show a flat chip list. The
// per-category amount is previewed once the user enters their income.
function TemplateCategories({
  template,
  income,
}: {
  template: BudgetTemplate;
  income: number | null;
}) {
  const chip = (c: BudgetTemplate["categories"][number]) => (
    <span
      key={c.category}
      className="inline-flex items-center gap-1.5 rounded-full bg-card border border-border/70 px-3 py-1 text-xs tabular-nums"
    >
      <span className="capitalize font-medium text-foreground">{c.category}</span>
      <span className="text-muted-foreground">{Math.round(c.pct * 100)}%</span>
      {income !== null && (
        <span className="font-semibold text-foreground">
          {formatCurrency(Math.round(income * c.pct * 100) / 100)}
        </span>
      )}
    </span>
  );

  const tiers = template.categories.some((c) => c.tier)
    ? Array.from(
        template.categories.reduce((acc, c) => {
          const key = c.tier ?? "other";
          (acc.get(key) ?? acc.set(key, []).get(key)!).push(c);
          return acc;
        }, new Map<string, BudgetTemplate["categories"]>())
      )
    : null;

  if (!tiers) {
    return <div className="mt-4 flex flex-wrap gap-2">{template.categories.map(chip)}</div>;
  }

  return (
    <div className="mt-4 space-y-3">
      {tiers.map(([tier, cats]) => (
        <div key={tier}>
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-1.5 tabular-nums">
            {tier} · {Math.round(cats.reduce((s, c) => s + c.pct, 0) * 100)}%
          </p>
          <div className="flex flex-wrap gap-2">{cats.map(chip)}</div>
        </div>
      ))}
    </div>
  );
}

const newBudget = (today = new Date()) => ({
  name: "",
  amount: "",
  category: "",
  period_start: format(today, "yyyy-MM-dd"),
  period_end: format(endOfMonth(today), "yyyy-MM-dd"),
});

export default function BudgetsPage() {
  const queryClient = useQueryClient();
  const owner = useAuthStore((state) => state.user?.id);
  const financeStatus = useQuery({
    queryKey: ["finance", owner, "status"],
    queryFn: financeAPI.status,
    enabled: !!owner,
    retry: false,
  });
  const trackedTHB = !!financeStatus.data?.enabled && !!financeStatus.data?.cutover_active;
  const financeBudgets = useQuery({
    queryKey: ["finance", owner, "budgets"],
    queryFn: financeAPI.budgets,
    enabled: trackedTHB,
    retry: false,
  });
  const reviewed = new Set(
    financeBudgets.data?.filter((row) => row.budget_currency_confirmed).map((row) => row.id)
  );
  const formatBudgetCurrency = (amount: number, id?: string) => {
    if (trackedTHB && id && !reviewed.has(id)) {
      return `${amount.toLocaleString()} (currency unreviewed)`;
    }
    return formatCurrency(amount, trackedTHB ? "THB" : undefined);
  };
  const { toast } = useToast();
  const [showForm, setShowForm] = useState(false);
  const [editingBudget, setEditingBudget] = useState<Budget | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [form, setForm] = useState(() => newBudget());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [showTemplates, setShowTemplates] = useState(false);
  const [templateIncome, setTemplateIncome] = useState("");
  const [templateError, setTemplateError] = useState<string | null>(null);

  const {
    data: budgets,
    isPending: budgetsLoading,
    isError: budgetsFailed,
    refetch: reloadBudgets,
  } = useQuery<Budget[]>({
    queryKey: ["budgets"],
    queryFn: () => budgetsAPI.list({ active: "true" }) as Promise<Budget[]>,
  });

  const { data: comparison } = useQuery<BudgetComparisonResponse>({
    queryKey: ["budget-comparison"],
    queryFn: () => budgetsAPI.comparison() as Promise<BudgetComparisonResponse>,
  });

  const { data: templates } = useQuery<BudgetTemplate[]>({
    queryKey: ["budget-templates"],
    queryFn: async () => (await budgetsAPI.listTemplates()).templates,
    // The catalog is static — no need to refetch on focus.
    staleTime: Infinity,
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({
      queryKey: ["finance"],
      predicate: (query) => query.queryKey[2] === "budgets",
    });
    queryClient.invalidateQueries({ queryKey: ["budgets"] });
    queryClient.invalidateQueries({ queryKey: ["budget-comparison"] });
  };

  const createMutation = useMutation({
    mutationFn: (data: Record<string, unknown>) => budgetsAPI.create(data),
    onSuccess: () => {
      invalidateAll();
      closeForm();
      toast.success("Budget created");
    },
    onError: () => toast.error("Failed to create budget"),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Record<string, unknown> }) =>
      budgetsAPI.update(id, data),
    onSuccess: () => {
      invalidateAll();
      closeForm();
      toast.success("Budget updated");
    },
    onError: () => toast.error("Failed to update budget"),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => budgetsAPI.delete(id),
    onSuccess: () => {
      invalidateAll();
      setDeleteId(null);
      toast.success("Budget deleted");
    },
    onError: () => toast.error("Failed to delete budget"),
  });

  const adoptMutation = useMutation({
    mutationFn: ({ key, income }: { key: string; income: number }) =>
      budgetsAPI.adoptTemplate(key, income),
    onSuccess: (rows) => {
      invalidateAll();
      closeTemplates();
      // Server is idempotent, so a re-adopt returns existing rows without
      // creating duplicates — phrase the toast so a no-op re-adopt still reads
      // as success rather than implying N fresh budgets every time.
      const n = Array.isArray(rows) ? rows.length : 0;
      toast.success(`Template applied — ${n} budget${n === 1 ? "" : "s"} ready for this month`);
    },
    onError: () => toast.error("Failed to apply template"),
  });

  const closeForm = () => {
    setShowForm(false);
    setEditingBudget(null);
    setForm(newBudget());
    setErrors({});
  };

  const closeTemplates = () => {
    setShowTemplates(false);
    setTemplateIncome("");
    setTemplateError(null);
  };

  const handleAdopt = (key: string) => {
    const income = parseFloat(templateIncome);
    if (!templateIncome || isNaN(income) || income <= 0) {
      setTemplateError("Enter your monthly income to size the budgets");
      return;
    }
    setTemplateError(null);
    adoptMutation.mutate({ key, income });
  };

  const openEdit = (budget: Budget) => {
    setEditingBudget(budget);
    setForm({
      name: budget.name,
      amount: String(budget.amount),
      category: budget.category,
      period_start: budget.period_start,
      period_end: budget.period_end,
    });
    setShowForm(true);
  };

  const validate = () => {
    const errs: Record<string, string> = {};
    if (!form.name.trim()) errs.name = "Name is required";
    if (!form.amount || parseFloat(form.amount) <= 0) errs.amount = "Amount must be greater than 0";
    if (!form.category.trim()) errs.category = "Category is required";
    if (form.period_end && form.period_start && form.period_end < form.period_start) {
      errs.period_end = "End date must be after start date";
    }
    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    const data = {
      name: form.name,
      amount: parseFloat(form.amount),
      category: form.category,
      period_start: form.period_start,
      period_end: form.period_end,
    };
    if (editingBudget) {
      updateMutation.mutate({ id: editingBudget.id, data });
    } else {
      createMutation.mutate(data);
    }
  };

  const chartData =
    comparison?.comparisons.map((c) => ({
      category: c.budget_name || c.category,
      Budget: c.budget_amount,
      Actual: c.actual_spent,
      over: c.over_budget,
    })) ?? [];

  const totalRemaining = comparison ? comparison.total_budgeted - comparison.total_spent : 0;
  const totalUsagePct =
    comparison && comparison.total_budgeted > 0
      ? Math.round((comparison.total_spent / comparison.total_budgeted) * 100)
      : 0;

  return (
    <motion.div
      className="max-w-7xl mx-auto space-y-6"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
    >
      <motion.div variants={staggerItem}>
        <PageHeader
          eyebrow="Spending Limits"
          title="Budgets"
          subtitle="Set category spending limits for each period and track how actual spending compares."
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                icon={<LayoutTemplate size={16} />}
                onClick={() => setShowTemplates(true)}
              >
                Templates
              </Button>
              <Button icon={<Plus size={16} />} onClick={() => setShowForm(true)}>
                New Budget
              </Button>
            </div>
          }
        />
      </motion.div>

      {/* Summary Cards */}
      {comparison && (
        <motion.div variants={staggerItem} className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Card className="rounded-2xl border border-border bg-card shadow-sm">
            <CardContent className="p-5 pt-5">
              <p className="text-xs font-medium text-muted-foreground">Total Budgeted</p>
              <p className="text-2xl font-semibold tracking-tight tabular-nums text-foreground mt-1.5">
                {formatBudgetCurrency(comparison.total_budgeted)}
              </p>
              {comparison.period_start && comparison.period_end && (
                <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                  {comparison.period_start} – {comparison.period_end}
                </p>
              )}
            </CardContent>
          </Card>

          <Card className="rounded-2xl border border-border bg-card shadow-sm">
            <CardContent className="p-5 pt-5">
              <p className="text-xs font-medium text-muted-foreground">Total Spent</p>
              <p className="text-2xl font-semibold tracking-tight tabular-nums text-foreground mt-1.5">
                {formatBudgetCurrency(comparison.total_spent)}
              </p>
              <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                {comparison.total_budgeted > 0
                  ? `${totalUsagePct}% of total limit used`
                  : "No active limit set"}
              </p>
            </CardContent>
          </Card>

          <Card className="rounded-2xl border border-border bg-card shadow-sm">
            <CardContent className="p-5 pt-5">
              <p className="text-xs font-medium text-muted-foreground">Remaining</p>
              <p
                className={cn(
                  "text-2xl font-semibold tracking-tight tabular-nums mt-1.5",
                  totalRemaining >= 0 ? "text-[var(--ok)]" : "text-[var(--bad)]"
                )}
              >
                {formatBudgetCurrency(totalRemaining)}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {totalRemaining >= 0 ? "Within overall budget" : "Over overall budget"}
              </p>
            </CardContent>
          </Card>
        </motion.div>
      )}

      {/* Budget vs Actual Chart */}
      {chartData.length > 0 && (
        <motion.div variants={staggerItem}>
          <Card className="rounded-2xl border border-border bg-card shadow-sm">
            <CardContent className="p-6 pt-6">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-5">
                <div>
                  <h2 className="text-base font-semibold text-foreground">
                    Budget vs Actual Spending
                  </h2>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Each limit uses its own dates. Total spent counts each matching expense once.
                  </p>
                </div>
                {comparison?.period_start && comparison?.period_end && (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-muted px-3 py-1 text-xs font-medium text-muted-foreground tabular-nums">
                    <Calendar size={12} />
                    {comparison.period_start} – {comparison.period_end}
                  </span>
                )}
              </div>
              <BudgetComparisonChart
                data={chartData}
                currency={trackedTHB ? "THB" : undefined}
              />
            </CardContent>
          </Card>
        </motion.div>
      )}

      {budgetsLoading && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4" role="status" aria-label="Loading budgets">
          <span className="sr-only">Loading budgets…</span>
          {[...Array(4)].map((_, i) => (
            <Skeleton key={i} height={132} className="rounded-2xl" />
          ))}
        </div>
      )}
      {budgetsFailed && (
        <div role="alert" className="rounded-2xl border border-border bg-card p-5 space-y-3 shadow-sm">
          <p className="text-sm text-foreground">
            Budgets could not be loaded. Try again to see your spending limits.
          </p>
          <Button variant="outline" size="sm" onClick={() => void reloadBudgets()}>
            Try again
          </Button>
        </div>
      )}
      {budgets && <BudgetCurrencyReview budgets={budgets} />}

      {/* Budget Progress Cards */}
      {comparison && comparison.comparisons.length > 0 && (
        <motion.div variants={staggerItem} className="space-y-3">
          <div className="flex items-center justify-between px-1">
            <h2 className="text-base font-semibold text-foreground">Budget Progress</h2>
            <span className="text-xs text-muted-foreground tabular-nums">
              {comparison.comparisons.length} {comparison.comparisons.length === 1 ? "budget" : "budgets"}
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {comparison.comparisons.map((c) => {
              const isOver = c.over_budget;
              const isApproaching = !isOver && c.usage_percent >= 80;
              const barColorClass = isOver
                ? "bg-[var(--bad)]"
                : isApproaching
                ? "bg-[var(--warn)]"
                : "bg-[var(--ok)]";

              return (
                <Card
                  key={c.budget_id || c.category}
                  className="rounded-2xl border border-border bg-card shadow-sm hover:shadow-md transition-shadow"
                >
                  <CardContent className="p-5 pt-5 space-y-3.5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-base font-semibold capitalize text-foreground">
                          {c.budget_name || c.category}
                          {c.budget_name && <small className="ml-2 text-muted-foreground">{c.category}</small>}
                        </span>
                        {isOver ? (
                          <Badge variant="danger" className="gap-1">
                            <AlertTriangle size={11} /> Over budget
                          </Badge>
                        ) : isApproaching ? (
                          <Badge variant="warning">Approaching limit</Badge>
                        ) : (
                          <Badge variant="success">On track</Badge>
                        )}
                      </div>
                      <span className="text-sm tabular-nums text-right shrink-0">
                        <span className="font-semibold text-foreground">
                          {formatBudgetCurrency(c.actual_spent)}
                        </span>
                        <span className="text-muted-foreground">
                          {" "}
                          / {formatBudgetCurrency(c.budget_amount)}
                        </span>
                      </span>
                    </div>

                    <div className="w-full bg-muted rounded-full h-2.5 overflow-hidden">
                      <motion.div
                        className={cn(
                          "h-2.5 rounded-full transition-colors duration-500",
                          barColorClass
                        )}
                        initial={{ width: 0 }}
                        animate={{ width: `${Math.min(Math.max(c.usage_percent, 0), 100)}%` }}
                        transition={{ duration: 0.7, ease: "easeOut" }}
                      />
                    </div>

                    <div className="flex items-center justify-between text-xs tabular-nums">
                      <span className="text-muted-foreground">{c.usage_percent}% used</span>
                      <span
                        className={cn(
                          "font-medium",
                          c.remaining >= 0 ? "text-[var(--ok)]" : "text-[var(--bad)]"
                        )}
                      >
                        {c.remaining >= 0
                          ? `${formatBudgetCurrency(c.remaining)} left`
                          : `${formatBudgetCurrency(Math.abs(c.remaining))} over`}
                      </span>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        </motion.div>
      )}

      {/* Active Budgets Table */}
      {budgets && budgets.length > 0 && (
        <motion.div variants={staggerItem}>
          <Card className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
            <CardHeader className="px-6 py-5 border-b border-border/60 flex flex-row items-center justify-between space-y-0">
              <h2 className="text-base font-semibold text-foreground">Active Budgets</h2>
              <span className="text-xs text-muted-foreground tabular-nums">
                {budgets.length} active
              </span>
            </CardHeader>
            {/* Desktop */}
            <div className="hidden sm:block overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border bg-muted/50">
                    <th className="text-left px-6 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                      Name
                    </th>
                    <th className="text-left px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                      Category
                    </th>
                    <th className="text-right px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                      Limit
                    </th>
                    <th className="text-right px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                      Period
                    </th>
                    <th className="text-right px-6 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {budgets.map((b) => (
                    <tr key={b.id} className="hover:bg-muted/40 transition-colors">
                      <td className="px-6 py-4 text-sm font-semibold text-foreground">{b.name}</td>
                      <td className="px-4 py-4">
                        <span className="inline-flex items-center rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium capitalize text-foreground ring-1 ring-inset ring-border/70">
                          {b.category}
                        </span>
                      </td>
                      <td className="px-4 py-4 text-sm text-right font-semibold tabular-nums text-foreground">
                        {formatBudgetCurrency(b.amount, b.id)}
                      </td>
                      <td className="px-4 py-4 text-sm text-right text-muted-foreground tabular-nums whitespace-nowrap">
                        {b.period_start} – {b.period_end}
                      </td>
                      <td className="px-6 py-4 text-right">
                        <div className="inline-flex items-center justify-end gap-1">
                          <button
                            type="button"
                            onClick={() => openEdit(b)}
                            aria-label={`Edit ${b.name}`}
                            className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                          >
                            <Pencil size={14} />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteId(b.id)}
                            aria-label={`Delete ${b.name}`}
                            className="p-1.5 rounded-lg text-muted-foreground hover:text-[var(--bad)] hover:bg-[var(--bad)]/10 transition-colors"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {/* Mobile */}
            <div className="sm:hidden divide-y divide-border/60">
              {budgets.map((b) => (
                <div key={b.id} className="p-4 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-foreground truncate">{b.name}</p>
                    <div className="flex flex-wrap items-center gap-2 mt-1">
                      <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium capitalize text-foreground ring-1 ring-inset ring-border/70">
                        {b.category}
                      </span>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        {b.period_start} – {b.period_end}
                      </span>
                    </div>
                  </div>
                  <div className="text-right flex items-center gap-2 shrink-0">
                    <p className="text-sm font-semibold tabular-nums text-foreground">
                      {formatBudgetCurrency(b.amount, b.id)}
                    </p>
                    <button
                      type="button"
                      onClick={() => openEdit(b)}
                      aria-label={`Edit ${b.name}`}
                      className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleteId(b.id)}
                      aria-label={`Delete ${b.name}`}
                      className="p-1.5 rounded-lg text-muted-foreground hover:text-[var(--bad)] hover:bg-[var(--bad)]/10 transition-colors"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </motion.div>
      )}

      {!budgetsLoading && !budgetsFailed && budgets?.length === 0 && !comparison && (
        <Card className="rounded-2xl border border-border bg-card shadow-sm">
          <EmptyState
            icon={Wallet}
            title="No budgets set yet"
            description="Create your first budget to start tracking spending limits."
            action={
              <Button size="sm" onClick={() => setShowForm(true)} icon={<Plus size={14} />}>
                New Budget
              </Button>
            }
          />
        </Card>
      )}

      {/* Budget Templates Modal */}
      <Modal open={showTemplates} onClose={closeTemplates} title="Start from a template" size="lg">
        <ModalBody className="space-y-5">
          <p className="text-sm text-muted-foreground leading-relaxed">
            Pick a template to create budgets for this month in one click. Amounts are sized from
            your monthly income; re-applying a template won&apos;t create duplicates.
          </p>
          <Input
            label="Monthly income"
            type="number"
            placeholder="0.00"
            value={templateIncome}
            onChange={(e) => setTemplateIncome(e.target.value)}
            error={templateError ?? undefined}
            min="0"
            step="0.01"
          />
          <div className="space-y-4 max-h-[50vh] overflow-y-auto pr-1">
            {(templates ?? []).map((t) => {
              const income = parseFloat(templateIncome);
              const hasIncome = !!templateIncome && !isNaN(income) && income > 0;
              const adoptingThis =
                adoptMutation.isPending && adoptMutation.variables?.key === t.key;
              return (
                <div
                  key={t.key}
                  className="rounded-2xl border border-border bg-muted/20 hover:bg-muted/35 transition-colors p-5"
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <p className="text-base font-semibold text-foreground">{t.name}</p>
                      <p className="text-xs text-muted-foreground mt-1 leading-relaxed">
                        {t.description}
                      </p>
                    </div>
                    <Button
                      size="sm"
                      loading={adoptingThis}
                      disabled={adoptMutation.isPending}
                      onClick={() => handleAdopt(t.key)}
                      className="shrink-0"
                    >
                      Adopt
                    </Button>
                  </div>
                  <TemplateCategories template={t} income={hasIncome ? income : null} />
                </div>
              );
            })}
          </div>
        </ModalBody>
        <ModalFooter>
          <Button variant="outline" onClick={closeTemplates}>
            Close
          </Button>
        </ModalFooter>
      </Modal>

      {/* Create/Edit Budget Modal */}
      <Modal
        open={showForm}
        onClose={closeForm}
        title={editingBudget ? "Edit Budget" : "New Budget"}
        size="md"
      >
        <form onSubmit={handleSubmit}>
          <ModalBody className="space-y-4">
            <Input
              label="Budget Name"
              placeholder="e.g. Monthly Food Budget"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              error={errors.name}
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Input
                label="Amount"
                type="number"
                placeholder="0.00"
                value={form.amount}
                onChange={(e) => setForm({ ...form, amount: e.target.value })}
                error={errors.amount}
                min="0"
                step="0.01"
              />
              <Input
                label="Category"
                placeholder="e.g. food"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                error={errors.category}
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Input
                label="Start Date"
                type="date"
                value={form.period_start}
                onChange={(e) => setForm({ ...form, period_start: e.target.value })}
              />
              <Input
                label="End Date"
                type="date"
                value={form.period_end}
                onChange={(e) => setForm({ ...form, period_end: e.target.value })}
                error={errors.period_end}
              />
            </div>
          </ModalBody>
          <ModalFooter>
            <Button variant="outline" type="button" onClick={closeForm}>
              Cancel
            </Button>
            <Button type="submit" loading={createMutation.isPending || updateMutation.isPending}>
              {editingBudget ? "Save Changes" : "Create"}
            </Button>
          </ModalFooter>
        </form>
      </Modal>

      {/* Delete Confirmation */}
      <Modal open={!!deleteId} onClose={() => setDeleteId(null)} title="Delete Budget" size="sm">
        <ModalBody>
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete this budget?
          </p>
        </ModalBody>
        <ModalFooter>
          <Button variant="outline" onClick={() => setDeleteId(null)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            loading={deleteMutation.isPending}
            onClick={() => deleteId && deleteMutation.mutate(deleteId)}
          >
            Delete
          </Button>
        </ModalFooter>
      </Modal>
    </motion.div>
  );
}
