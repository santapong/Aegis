"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { format } from "date-fns";
import { keepPreviousData, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { plansAPI } from "@/lib/api";
import { formatCurrency, cn, getPriorityColor, getActiveCurrency } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { staggerContainer, staggerItem } from "@/lib/animations";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { ProgressRing } from "@/components/charts/progress-ring";
import {
  Plus,
  Target,
  LayoutGrid,
  List,
  Pencil,
  Trash2,
  Calendar,
  RefreshCw,
  CheckCircle2,
  Clock,
  Wallet,
} from "lucide-react";
import type { Plan, PlanCategory, PlanStatus, Priority, Recurrence } from "@/types";

const categoryOptions = [
  { value: "income", label: "Income" },
  { value: "expense", label: "Expense" },
  { value: "investment", label: "Investment" },
  { value: "savings", label: "Savings" },
];

const statusOptions = [
  { value: "planned", label: "Planned" },
  { value: "in_progress", label: "In Progress" },
  { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
];

const priorityOptions = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "critical", label: "Critical" },
];

const recurrenceOptions = [
  { value: "once", label: "Once" },
  { value: "daily", label: "Daily" },
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
  { value: "yearly", label: "Yearly" },
];

const statusBadgeVariant: Record<string, "success" | "warning" | "danger" | "info" | "neutral"> = {
  planned: "neutral",
  in_progress: "info",
  completed: "success",
  cancelled: "danger",
};

const categoryBadgeVariant: Record<string, "success" | "warning" | "danger" | "info"> = {
  income: "success",
  expense: "danger",
  investment: "info",
  savings: "warning",
};

const defaultForm = {
  title: "",
  description: "",
  category: "expense" as PlanCategory,
  amount: "",
  currency: getActiveCurrency(),
  start_date: format(new Date(), "yyyy-MM-dd"),
  end_date: "",
  recurrence: "once" as Recurrence,
  status: "planned" as PlanStatus,
  priority: "medium" as Priority,
  color: "#3B82F6",
};

export default function PlansPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const router = useRouter();
  const searchParams = useSearchParams();

  const [showForm, setShowForm] = useState(false);
  const [editingPlan, setEditingPlan] = useState<Plan | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [form, setForm] = useState(defaultForm);
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (searchParams.get("new") !== "1") return;
    const date = searchParams.get("date");
    setForm({
      ...defaultForm,
      start_date: date && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : defaultForm.start_date,
    });
    setEditingPlan(null);
    setShowForm(true);
    router.replace("/plans");
  }, [searchParams, router]);

  // Pagination — request one extra row to detect "has more" cheaply.
  const PAGE_STEP = 30;
  const [pageSize, setPageSize] = useState(PAGE_STEP);

  useEffect(() => {
    setPageSize(PAGE_STEP);
  }, [categoryFilter, statusFilter]);

  const queryParams: Record<string, string> = {};
  if (categoryFilter !== "all") queryParams.category = categoryFilter;
  if (statusFilter !== "all") queryParams.status = statusFilter;
  queryParams.limit = String(pageSize + 1);
  queryParams.offset = "0";

  const activeQueryKey = ["plans", categoryFilter, statusFilter, pageSize] as const;

  const { data: rawPlans, isLoading } = useQuery<Plan[]>({
    queryKey: activeQueryKey,
    queryFn: () => plansAPI.list(queryParams) as Promise<Plan[]>,
    // "Load more" / filter changes land in a new queryKey — keep the
    // loaded rows on screen instead of flashing a skeleton on refetch.
    placeholderData: keepPreviousData,
  });
  const hasMore = (rawPlans?.length ?? 0) > pageSize;
  const plans = rawPlans?.slice(0, pageSize);

  const createMutation = useMutation({
    mutationFn: (data: Record<string, unknown>) => plansAPI.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plans"] });
      closeForm();
      toast.success("Plan created successfully");
    },
    onError: () => toast.error("Failed to create plan"),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Record<string, unknown> }) => plansAPI.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plans"] });
      closeForm();
      toast.success("Plan updated successfully");
    },
    onError: () => toast.error("Failed to update plan"),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => plansAPI.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plans"] });
      setDeleteId(null);
      toast.success("Plan deleted");
    },
    onError: () => toast.error("Failed to delete plan"),
  });

  const progressMutation = useMutation({
    mutationFn: ({ id, progress }: { id: string; progress: number }) => plansAPI.updateProgress(id, progress),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["plans"] });
      toast.success("Progress updated");
    },
    onError: () => toast.error("Failed to update progress"),
  });

  // Debounce the progress-slider mutation. A drag from 0% → 100% used to fire
  // ~100 requests; we now batch into a single call ~250ms after the user
  // pauses. Per-plan timers so two simultaneous drags don't trample each other.
  const progressTimers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const queueProgressUpdate = (id: string, progress: number) => {
    if (progressTimers.current[id]) clearTimeout(progressTimers.current[id]);
    progressTimers.current[id] = setTimeout(() => {
      progressMutation.mutate({ id, progress });
      delete progressTimers.current[id];
    }, 250);
  };
  // Optimistic in-cache update so the bar moves immediately while we wait.
  const setProgressOptimistic = (id: string, progress: number) => {
    const updater = (prev: Plan[] | undefined) =>
      Array.isArray(prev) ? prev.map((p) => (p.id === id ? { ...p, progress } : p)) : prev;
    queryClient.setQueryData<Plan[]>(activeQueryKey, updater);
    queryClient.setQueryData<Plan[]>(["plans"], updater);
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingPlan(null);
    setForm(defaultForm);
    setErrors({});
  };

  const openEdit = (plan: Plan) => {
    setEditingPlan(plan);
    setForm({
      title: plan.title,
      description: plan.description || "",
      category: plan.category,
      amount: String(plan.amount),
      currency: plan.currency,
      start_date: plan.start_date,
      end_date: plan.end_date || "",
      recurrence: plan.recurrence,
      status: plan.status,
      priority: plan.priority,
      color: plan.color,
    });
    setShowForm(true);
  };

  const validate = () => {
    const errs: Record<string, string> = {};
    if (!form.title.trim()) errs.title = "Title is required";
    if (!form.amount || parseFloat(form.amount) <= 0) errs.amount = "Amount must be greater than 0";
    if (!form.start_date) errs.start_date = "Start date is required";
    if (form.end_date && form.start_date && form.end_date < form.start_date) {
      errs.end_date = "End date must be on or after start date";
    }
    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    const data = {
      title: form.title,
      description: form.description || null,
      category: form.category,
      amount: parseFloat(form.amount),
      currency: editingPlan ? form.currency : getActiveCurrency(),
      start_date: form.start_date,
      end_date: form.end_date || null,
      recurrence: form.recurrence,
      status: form.status,
      priority: form.priority,
      color: form.color,
    };
    if (editingPlan) {
      updateMutation.mutate({ id: editingPlan.id, data });
    } else {
      createMutation.mutate(data);
    }
  };

  const isGoal = (plan: Plan) => plan.category === "savings" || plan.category === "investment";

  // KPI metrics strictly computed from loaded plans
  const loadedPlans = plans ?? [];
  const totalPlans = loadedPlans.length;
  const inProgressCount = loadedPlans.filter((p) => p.status === "in_progress").length;
  const plannedCount = loadedPlans.filter((p) => p.status === "planned").length;
  const inProgressOrPlannedCount = inProgressCount + plannedCount;
  const completedCount = loadedPlans.filter((p) => p.status === "completed").length;
  const totalPlannedAmount = loadedPlans.reduce(
    (sum, p) => sum + (Number.isFinite(p.amount) ? p.amount : 0),
    0
  );

  return (
    <motion.div
      className="max-w-7xl mx-auto space-y-6"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
    >
      <motion.div variants={staggerItem}>
        <PageHeader
          eyebrow="Planning"
          title="Plans & Goals"
          subtitle="Track upcoming financial milestones, recurring commitments, and target timelines."
          action={
            <Button icon={<Plus size={16} />} onClick={() => setShowForm(true)}>
              New Plan
            </Button>
          }
        />
      </motion.div>

      {/* KPI Summary Strip */}
      <motion.div variants={staggerItem}>
        {isLoading && !plans ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {[...Array(4)].map((_, i) => (
              <Skeleton key={i} height={108} className="rounded-2xl" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Card className="rounded-2xl border border-border bg-card shadow-sm">
              <CardContent className="p-5 pt-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-muted-foreground">Total Plans</span>
                  <Badge variant="default" className="tabular-nums">
                    {totalPlans}
                    {hasMore ? "+" : ""} loaded
                  </Badge>
                </div>
                <p className="mt-2 text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                  {totalPlans}
                </p>
                <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                  {hasMore ? `Showing first ${totalPlans}` : "In current filter view"}
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border border-border bg-card shadow-sm">
              <CardContent className="p-5 pt-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-muted-foreground">In Progress / Planned</span>
                  <Clock size={15} className="text-muted-foreground" />
                </div>
                <p className="mt-2 text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                  {inProgressOrPlannedCount}
                </p>
                <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                  {inProgressCount} in progress · {plannedCount} planned
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border border-border bg-card shadow-sm">
              <CardContent className="p-5 pt-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-muted-foreground">Completed</span>
                  <CheckCircle2 size={15} className="text-[var(--ok)]" />
                </div>
                <p className="mt-2 text-2xl font-semibold tracking-tight tabular-nums text-[var(--ok)]">
                  {completedCount}
                </p>
                <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                  {totalPlans > 0
                    ? `${Math.round((completedCount / totalPlans) * 100)}% of loaded plans`
                    : "No plans loaded"}
                </p>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border border-border bg-card shadow-sm">
              <CardContent className="p-5 pt-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-muted-foreground">Total Planned Amount</span>
                  <Wallet size={15} className="text-muted-foreground" />
                </div>
                <p className="mt-2 text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                  {formatCurrency(totalPlannedAmount)}
                </p>
                <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                  Across {totalPlans} {totalPlans === 1 ? "plan" : "plans"}
                </p>
              </CardContent>
            </Card>
          </div>
        )}
      </motion.div>

      {/* Filter & View-Toggle Bar */}
      <motion.div variants={staggerItem}>
        <div className="rounded-2xl border border-border bg-card p-4 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex flex-col sm:flex-row sm:items-center gap-3 flex-wrap">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-medium text-muted-foreground mr-0.5">Category</span>
              <div className="flex items-center gap-1.5 flex-wrap">
                {[{ value: "all", label: "All" }, ...categoryOptions].map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setCategoryFilter(opt.value)}
                    className={cn(
                      "px-3 py-1.5 rounded-full text-xs font-medium transition-all",
                      categoryFilter === opt.value
                        ? "bg-primary text-primary-foreground shadow-sm"
                        : "bg-muted/70 text-muted-foreground hover:bg-muted hover:text-foreground"
                    )}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="hidden sm:block h-5 w-px bg-border" />

            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-medium text-muted-foreground mr-0.5">Status</span>
              <div className="flex items-center gap-1.5 flex-wrap">
                {[{ value: "all", label: "All" }, ...statusOptions].map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setStatusFilter(opt.value)}
                    className={cn(
                      "px-3 py-1.5 rounded-full text-xs font-medium transition-all",
                      statusFilter === opt.value
                        ? "bg-primary text-primary-foreground shadow-sm"
                        : "bg-muted/70 text-muted-foreground hover:bg-muted hover:text-foreground"
                    )}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div
            className="self-start lg:self-auto inline-flex items-center gap-1 rounded-xl border border-border bg-muted/60 p-1 shrink-0"
            role="group"
            aria-label="View mode"
          >
            <button
              type="button"
              aria-pressed={viewMode === "grid"}
              onClick={() => setViewMode("grid")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                viewMode === "grid"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <LayoutGrid size={14} />
              Grid
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "list"}
              onClick={() => setViewMode("list")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-all",
                viewMode === "list"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              <List size={14} />
              List
            </button>
          </div>
        </div>
      </motion.div>

      {/* Plans Content */}
      {isLoading ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {[...Array(6)].map((_, i) => (
            <Skeleton key={i} height={240} className="rounded-2xl" />
          ))}
        </div>
      ) : plans && plans.length > 0 ? (
        <>
          {viewMode === "grid" ? (
            <motion.div
              className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"
              variants={staggerContainer}
              initial="hidden"
              animate="visible"
            >
              {plans.map((plan) => (
                <motion.div key={plan.id} variants={staggerItem} className="h-full">
                  <Card className="rounded-2xl border border-border bg-card shadow-sm hover:shadow-md transition-shadow h-full flex flex-col">
                    <CardContent className="p-6 pt-6 flex-1 flex flex-col justify-between gap-5">
                      {/* Header + Badges */}
                      <div>
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2.5">
                              <span
                                className="w-2.5 h-2.5 rounded-full shrink-0"
                                style={{ backgroundColor: plan.color }}
                                aria-hidden="true"
                              />
                              <h3 className="text-base font-semibold text-foreground truncate">
                                {plan.title}
                              </h3>
                            </div>
                            {plan.description && (
                              <p className="mt-1.5 text-xs text-muted-foreground line-clamp-2 leading-relaxed">
                                {plan.description}
                              </p>
                            )}
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              onClick={() => openEdit(plan)}
                              aria-label={`Edit ${plan.title}`}
                              className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                            >
                              <Pencil size={14} />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteId(plan.id)}
                              aria-label={`Delete ${plan.title}`}
                              className="p-1.5 rounded-lg text-muted-foreground hover:text-[var(--bad)] hover:bg-[var(--bad)]/10 transition-colors"
                            >
                              <Trash2 size={14} />
                            </button>
                          </div>
                        </div>

                        <div className="flex items-center gap-1.5 flex-wrap mt-3">
                          <Badge variant={categoryBadgeVariant[plan.category]} className="capitalize">
                            {plan.category}
                          </Badge>
                          <Badge variant={statusBadgeVariant[plan.status]} className="capitalize">
                            {plan.status.replace("_", " ")}
                          </Badge>
                          <span className="inline-flex items-center gap-1.5 rounded-full bg-muted/70 px-2.5 py-0.5 text-[11px] font-medium capitalize text-foreground/90 ring-1 ring-inset ring-border">
                            <span
                              className="w-1.5 h-1.5 rounded-full shrink-0"
                              style={{ backgroundColor: getPriorityColor(plan.priority) }}
                              aria-hidden="true"
                            />
                            {plan.priority}
                          </span>
                        </div>
                      </div>

                      {/* Amount + Progress */}
                      <div className="space-y-3">
                        {isGoal(plan) ? (
                          <div className="flex items-center gap-4">
                            <ProgressRing
                              value={plan.progress}
                              max={100}
                              size={68}
                              strokeWidth={6}
                              color={plan.color}
                              label={
                                <span className="text-sm font-semibold tabular-nums text-foreground">
                                  {plan.progress}%
                                </span>
                              }
                            />
                            <div className="min-w-0">
                              <p className="text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                                {formatCurrency(plan.amount)}
                              </p>
                              <p className="text-xs text-muted-foreground capitalize mt-0.5">
                                {plan.category} target
                              </p>
                            </div>
                          </div>
                        ) : (
                          <div>
                            <p className="text-2xl font-semibold tracking-tight tabular-nums text-foreground">
                              {formatCurrency(plan.amount)}
                            </p>
                          </div>
                        )}

                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between text-xs">
                            <span className="text-muted-foreground">Progress</span>
                            <span className="font-medium tabular-nums text-foreground">
                              {plan.progress}%
                            </span>
                          </div>
                          <div className="w-full bg-muted rounded-full h-2 overflow-hidden">
                            <motion.div
                              className="h-full rounded-full"
                              style={{ backgroundColor: plan.color }}
                              initial={{ width: 0 }}
                              animate={{ width: `${plan.progress}%` }}
                              transition={{ duration: 0.6, ease: "easeOut" }}
                            />
                          </div>
                          {/* Progress slider — optimistic update + debounced PATCH */}
                          <input
                            type="range"
                            min={0}
                            max={100}
                            value={plan.progress}
                            aria-label={`Progress for ${plan.title}`}
                            onChange={(e) => {
                              const progress = parseInt(e.target.value, 10);
                              setProgressOptimistic(plan.id, progress);
                              queueProgressUpdate(plan.id, progress);
                            }}
                            className="w-full h-1.5 accent-[var(--accent)] cursor-pointer mt-1"
                          />
                        </div>
                      </div>

                      {/* Date range & recurrence footer */}
                      <div className="pt-3 border-t border-border/60 flex items-center justify-between gap-2 text-xs text-muted-foreground tabular-nums">
                        <span className="inline-flex items-center gap-1.5 truncate">
                          <Calendar size={12} className="shrink-0" />
                          <span className="truncate">
                            {plan.end_date
                              ? `${plan.start_date} – ${plan.end_date}`
                              : `From ${plan.start_date}`}
                          </span>
                        </span>
                        <span className="inline-flex items-center gap-1 capitalize shrink-0">
                          <RefreshCw size={12} />
                          {plan.recurrence}
                        </span>
                      </div>
                    </CardContent>
                  </Card>
                </motion.div>
              ))}
            </motion.div>
          ) : (
            /* List view */
            <Card className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-border bg-muted/50">
                      <th className="text-left px-5 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Plan
                      </th>
                      <th className="text-left px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Category
                      </th>
                      <th className="text-left px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Status
                      </th>
                      <th className="text-left px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Priority
                      </th>
                      <th className="text-right px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Amount
                      </th>
                      <th className="text-left px-4 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide min-w-[180px]">
                        Progress
                      </th>
                      <th className="text-right px-5 py-3.5 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                        Actions
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {plans.map((plan) => (
                      <tr key={plan.id} className="hover:bg-muted/40 transition-colors">
                        <td className="px-5 py-4">
                          <div className="flex items-start gap-2.5">
                            <span
                              className="w-2.5 h-2.5 rounded-full shrink-0 mt-1.5"
                              style={{ backgroundColor: plan.color }}
                              aria-hidden="true"
                            />
                            <div className="min-w-0">
                              <p className="text-sm font-semibold text-foreground">{plan.title}</p>
                              <div className="flex items-center gap-3 mt-0.5 text-xs text-muted-foreground tabular-nums">
                                <span className="inline-flex items-center gap-1">
                                  <Calendar size={11} />
                                  {plan.end_date
                                    ? `${plan.start_date} – ${plan.end_date}`
                                    : plan.start_date}
                                </span>
                                <span className="inline-flex items-center gap-1 capitalize">
                                  <RefreshCw size={11} />
                                  {plan.recurrence}
                                </span>
                              </div>
                            </div>
                          </div>
                        </td>
                        <td className="px-4 py-4">
                          <Badge variant={categoryBadgeVariant[plan.category]} className="capitalize">
                            {plan.category}
                          </Badge>
                        </td>
                        <td className="px-4 py-4">
                          <Badge variant={statusBadgeVariant[plan.status]} className="capitalize">
                            {plan.status.replace("_", " ")}
                          </Badge>
                        </td>
                        <td className="px-4 py-4">
                          <span className="inline-flex items-center gap-1.5 rounded-full bg-muted/70 px-2.5 py-0.5 text-[11px] font-medium capitalize text-foreground/90 ring-1 ring-inset ring-border">
                            <span
                              className="w-1.5 h-1.5 rounded-full shrink-0"
                              style={{ backgroundColor: getPriorityColor(plan.priority) }}
                              aria-hidden="true"
                            />
                            {plan.priority}
                          </span>
                        </td>
                        <td className="px-4 py-4 text-right text-base font-semibold tabular-nums text-foreground whitespace-nowrap">
                          {formatCurrency(plan.amount)}
                        </td>
                        <td className="px-4 py-4">
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between gap-2 text-xs">
                              <div className="w-full bg-muted rounded-full h-2 overflow-hidden">
                                <div
                                  className="h-full rounded-full transition-all duration-300"
                                  style={{
                                    width: `${plan.progress}%`,
                                    backgroundColor: plan.color,
                                  }}
                                />
                              </div>
                              <span className="font-medium tabular-nums text-foreground shrink-0 w-9 text-right">
                                {plan.progress}%
                              </span>
                            </div>
                            <input
                              type="range"
                              min={0}
                              max={100}
                              value={plan.progress}
                              aria-label={`Progress for ${plan.title}`}
                              onChange={(e) => {
                                const progress = parseInt(e.target.value, 10);
                                setProgressOptimistic(plan.id, progress);
                                queueProgressUpdate(plan.id, progress);
                              }}
                              className="w-full h-1 accent-[var(--accent)] cursor-pointer"
                            />
                          </div>
                        </td>
                        <td className="px-5 py-4 text-right">
                          <div className="inline-flex items-center justify-end gap-1">
                            <button
                              type="button"
                              onClick={() => openEdit(plan)}
                              aria-label={`Edit ${plan.title}`}
                              className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                            >
                              <Pencil size={14} />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteId(plan.id)}
                              aria-label={`Delete ${plan.title}`}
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
            </Card>
          )}

          <div className="flex items-center justify-between gap-4 mt-4 px-1 text-xs">
            <span className="text-muted-foreground tabular-nums">
              Showing {plans.length}
              {hasMore ? "+" : ""} plan{plans.length === 1 ? "" : "s"}
            </span>
            {hasMore && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setPageSize((p) => p + PAGE_STEP)}
              >
                Load {PAGE_STEP} more
              </Button>
            )}
          </div>
        </>
      ) : (
        <Card className="rounded-2xl border border-border bg-card shadow-sm">
          <EmptyState
            icon={Target}
            title="No plans yet"
            description="Create your first financial plan to start tracking your goals."
            action={
              <Button size="sm" onClick={() => setShowForm(true)} icon={<Plus size={14} />}>
                New Plan
              </Button>
            }
          />
        </Card>
      )}

      {/* Create/Edit Plan Modal */}
      <Modal
        open={showForm}
        onClose={closeForm}
        title={editingPlan ? "Edit Plan" : "New Plan"}
        size="lg"
      >
        <form onSubmit={handleSubmit}>
          <ModalBody className="space-y-4">
            <Input
              label="Title"
              placeholder="e.g. Monthly Savings Goal"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              error={errors.title}
            />
            <Textarea
              label="Description (optional)"
              placeholder="Describe your plan..."
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Select
                label="Category"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value as PlanCategory })}
                options={categoryOptions}
              />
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
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Input
                label="Start Date"
                type="date"
                value={form.start_date}
                onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                error={errors.start_date}
              />
              <Input
                label="End Date (optional)"
                type="date"
                value={form.end_date}
                onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                error={errors.end_date}
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <Select
                label="Recurrence"
                value={form.recurrence}
                onChange={(e) => setForm({ ...form, recurrence: e.target.value as Recurrence })}
                options={recurrenceOptions}
              />
              <Select
                label="Status"
                value={form.status}
                onChange={(e) => setForm({ ...form, status: e.target.value as PlanStatus })}
                options={statusOptions}
              />
              <Select
                label="Priority"
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value as Priority })}
                options={priorityOptions}
              />
            </div>
            <div className="flex items-center gap-3">
              <label className="text-sm font-medium">Color</label>
              <input
                type="color"
                value={form.color}
                onChange={(e) => setForm({ ...form, color: e.target.value })}
                className="w-8 h-8 rounded-lg border border-border cursor-pointer"
              />
            </div>
          </ModalBody>
          <ModalFooter>
            <Button variant="outline" type="button" onClick={closeForm}>
              Cancel
            </Button>
            <Button type="submit" loading={createMutation.isPending || updateMutation.isPending}>
              {editingPlan ? "Save Changes" : "Create Plan"}
            </Button>
          </ModalFooter>
        </form>
      </Modal>

      {/* Delete Confirmation */}
      <Modal open={!!deleteId} onClose={() => setDeleteId(null)} title="Delete Plan" size="sm">
        <ModalBody>
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete this plan? This action cannot be undone.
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
