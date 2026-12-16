"use client";

import { desktop } from "@/lib/desktop";

import Link from "next/link";
import { format, subMonths } from "date-fns";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/stores/auth-store";
import { financeAPI } from "@/lib/finance-api";
import { FinanceError } from "@/components/finance/shared";

import { memo, useCallback, useEffect, useMemo, useState, useRef } from "react";
import { useInfiniteQuery, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { APIError, transactionsAPI, tagsAPI, tripsAPI } from "@/lib/api";
import { cn, formatCurrency } from "@/lib/utils";
import { useToast } from "@/hooks/use-toast";
import { staggerContainer, staggerItem } from "@/lib/animations";
import { PageHeader } from "@/components/ui/page-header";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabList, Tab, TabPanel } from "@/components/ui/tabs";
import {
  Plus,
  Trash2,
  Pencil,
  ArrowUpRight,
  ArrowDownRight,
  Receipt,
  Upload,
  RefreshCw,
  Tag as TagIcon,
  Settings,
  Check,
  X,
  Search,
  Info,
  RotateCcw,
} from "lucide-react";
import type {
  Transaction,
  Tag,
  Trip,
  RecurringTransactionSummary,
  ImportPreviewResponse,
  ImportResult,
  UpcomingOccurrencesResponse,
} from "@/types";

interface TransactionSummary {
  total_income: number;
  total_expenses: number;
  net: number;
  by_category: Record<string, number>;
}

type WeekendRule = "strict" | "roll_back" | "roll_forward";

const WEEKEND_RULE_OPTIONS: { value: WeekendRule; label: string }[] = [
  { value: "strict", label: "Keep the literal day (strict)" },
  { value: "roll_back", label: "Roll back to previous weekday" },
  { value: "roll_forward", label: "Roll forward to next weekday" },
];

function formatRecurrenceMeta(tx: Transaction): string {
  if (tx.recurrence_dates && tx.recurrence_dates.length > 0) {
    return `Days ${tx.recurrence_dates.join(", ")}`;
  }
  return tx.recurring_interval || "Recurring";
}

// Memoized desktop row: typing in the create/edit modal re-renders the
// page per keystroke, and at limit=500 that used to re-render every row.
// Props stay referentially stable (onEdit is a useCallback, onDelete a
// state setter), so memo() skips the whole table body.
const TransactionRow = memo(function TransactionRow({
  tx,
  onEdit,
  onDelete,
}: {
  tx: Transaction;
  onEdit: (tx: Transaction) => void;
  onDelete: (id: string) => void;
}) {
  const isIncome = tx.type === "income";
  const label = tx.description || tx.category;

  return (
    <tr className="border-b border-border/60 last:border-b-0 hover:bg-muted/40 transition-colors">
      <td className="px-5 py-3.5 text-sm whitespace-nowrap">
        <div className="flex items-center gap-2">
          <span className="tabular-nums text-foreground">{tx.date}</span>
          {tx.is_recurring && (
            <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary capitalize">
              <RefreshCw size={10} />
              {formatRecurrenceMeta(tx)}
            </span>
          )}
        </div>
      </td>
      <td className="px-4 py-3.5 text-sm max-w-[260px]">
        {tx.description ? (
          <span className="font-medium text-foreground truncate block">{tx.description}</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="px-4 py-3.5">
        <span className="inline-flex items-center rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium capitalize text-foreground ring-1 ring-inset ring-border/70">
          {tx.category}
        </span>
      </td>
      <td className="px-4 py-3.5">
        <div className="flex gap-1.5 flex-wrap">
          {tx.tags?.map((tag) => (
            <span
              key={tag.id}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium"
              style={{ backgroundColor: tag.color + "20", color: tag.color }}
            >
              {tag.name}
            </span>
          ))}
        </div>
      </td>
      <td className="px-4 py-3.5">
        <Badge variant={isIncome ? "success" : "danger"}>
          {isIncome ? (
            <span className="inline-flex items-center gap-1">
              <ArrowUpRight size={12} /> Income
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              <ArrowDownRight size={12} /> Expense
            </span>
          )}
        </Badge>
      </td>
      <td
        className={cn(
          "px-4 py-3.5 text-sm text-right font-semibold tabular-nums whitespace-nowrap",
          isIncome ? "text-[var(--ok)]" : "text-[var(--bad)]"
        )}
      >
        {isIncome ? "+" : "-"}
        {formatCurrency(tx.amount)}
      </td>
      <td className="px-5 py-3.5 text-right">
        <div className="inline-flex items-center justify-end gap-1">
          <button
            type="button"
            onClick={() => onEdit(tx)}
            aria-label={`Edit ${label}`}
            className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <Pencil size={14} />
          </button>
          <button
            type="button"
            onClick={() => onDelete(tx.id)}
            aria-label={`Delete ${label}`}
            className="p-1.5 rounded-lg text-muted-foreground hover:text-[var(--bad)] hover:bg-[var(--bad)]/10 transition-colors"
          >
            <Trash2 size={14} />
          </button>
        </div>
      </td>
    </tr>
  );
});

export default function TransactionsPage() {
  const owner = useAuthStore((state) => state.user?.id);
  return owner ? (
    <TransactionRoute key={owner} owner={owner} />
  ) : (
    <div className="max-w-7xl mx-auto py-8">
      <p role="status" className="text-sm text-muted-foreground">
        Loading your records…
      </p>
    </div>
  );
}

function TransactionRoute({ owner }: { owner: string }) {
  const router = useRouter();
  const status = useQuery({
    queryKey: ["finance", owner, "status"],
    queryFn: financeAPI.status,
    retry: false,
  });
  useEffect(() => {
    if (status.data?.cutover_active) router.replace("/review");
  }, [status.data?.cutover_active, router]);
  if (status.isPending)
    return (
      <div className="max-w-7xl mx-auto py-8">
        <p role="status" className="text-sm text-muted-foreground">
          Checking your account-tracking setup…
        </p>
      </div>
    );
  if (status.isError)
    return (
      <div className="max-w-7xl mx-auto py-8">
        <FinanceError error={status.error} retry={() => void status.refetch()} />
      </div>
    );
  if (status.data?.cutover_active)
    return (
      <div className="max-w-7xl mx-auto py-8">
        <p role="status" className="text-sm text-muted-foreground">
          Opening your account-linked review and activity…{" "}
          <Link href="/review" className="underline underline-offset-4 text-foreground">
            Continue to review
          </Link>
        </p>
      </div>
    );
  return <LegacyTransactionsPage />;
}

function LegacyTransactionsPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const defaultStartDate = useMemo(
    () => format(subMonths(new Date(), 1), "yyyy-MM-dd"),
    []
  );
  const defaultEndDate = useMemo(() => format(new Date(), "yyyy-MM-dd"), []);

  const [activeTab, setActiveTab] = useState("all");
  const [showCreate, setShowCreate] = useState(
    () => desktop && typeof window !== "undefined" && window.location.hash === "#/transactions?new=1"
  );
  useEffect(() => {
    if (desktop && window.location.hash === "#/transactions?new=1") {
      window.history.replaceState(null, "", "#/transactions");
      window.dispatchEvent(new Event("hashchange"));
    }
  }, []);
  const [editingTxn, setEditingTxn] = useState<Transaction | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [importPreview, setImportPreview] = useState<ImportPreviewResponse | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [showManageTags, setShowManageTags] = useState(false);
  const [editingTagId, setEditingTagId] = useState<string | null>(null);
  const [tagEditDraft, setTagEditDraft] = useState<{ name: string; color: string }>({
    name: "",
    color: "#6366f1",
  });
  const [newTagDraft, setNewTagDraft] = useState<{ name: string; color: string }>({
    name: "",
    color: "#6366f1",
  });
  const [tagErrors, setTagErrors] = useState<Record<string, string>>({});
  const [deleteTagId, setDeleteTagId] = useState<string | null>(null);
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [recurringOnly, setRecurringOnly] = useState(false);
  const [filters, setFilters] = useState({
    type: "",
    category: "",
    start_date: defaultStartDate,
    end_date: defaultEndDate,
  });

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
    }, 250);
    return () => clearTimeout(timer);
  }, [searchInput]);

  type RecurrenceMode = "interval" | "dates";
  const defaultForm = {
    amount: "",
    type: "expense" as "income" | "expense",
    category: "",
    date: format(new Date(), "yyyy-MM-dd"),
    description: "",
    is_recurring: false,
    recurring_interval: "",
    recurrence_mode: "interval" as RecurrenceMode,
    recurrence_dates: [] as number[],
    recurrence_weekend_rule: "strict" as WeekendRule,
    tag_ids: [] as string[],
    trip_id: "",
  };
  const [form, setForm] = useState(defaultForm);
  const [errors, setErrors] = useState<Record<string, string>>({});

  // One extra row determines whether to show Load more. Keep each request
  // below the API limit even for large imports or long date ranges.
  const PAGE_STEP = 50;
  const queryParams = useMemo(() => {
    const out: Record<string, string> = {};
    if (filters.type) out.type = filters.type;
    if (filters.category) out.category = filters.category;
    if (filters.start_date) out.start_date = filters.start_date;
    if (filters.end_date) out.end_date = filters.end_date;
    if (debouncedSearch) out.q = debouncedSearch;
    if (recurringOnly) out.recurring_only = "true";
    return out;
  }, [filters, debouncedSearch, recurringOnly]);

  const {
    data: pages, isLoading, isError, refetch, fetchNextPage,
    hasNextPage: hasMore, isFetchingNextPage, isFetchNextPageError,
  } = useInfiniteQuery({
    queryKey: ["transactions", "pages", queryParams],
    queryFn: ({ pageParam }) => transactionsAPI.list({
      ...queryParams, offset: String(pageParam), limit: String(PAGE_STEP + 1),
    }),
    initialPageParam: 0,
    getNextPageParam: (page, _pages, offset) =>
      page.length > PAGE_STEP ? offset + PAGE_STEP : undefined,
  });
  const transactions = useMemo(
    () => pages?.pages.flatMap(page => page.slice(0, PAGE_STEP)), [pages],
  );

  const { data: summary } = useQuery<TransactionSummary>({
    queryKey: ["transaction-summary", filters.start_date, filters.end_date],
    queryFn: () =>
      transactionsAPI.summary(filters.start_date, filters.end_date) as Promise<TransactionSummary>,
  });

  const { data: recurring } = useQuery<RecurringTransactionSummary>({
    queryKey: ["recurring-transactions"],
    queryFn: () => transactionsAPI.recurring() as Promise<RecurringTransactionSummary>,
  });

  const { data: upcoming } = useQuery<UpcomingOccurrencesResponse>({
    queryKey: ["upcoming-occurrences"],
    queryFn: () => transactionsAPI.upcoming(30) as Promise<UpcomingOccurrencesResponse>,
  });

  const { data: tags } = useQuery<Tag[]>({
    queryKey: ["tags"],
    queryFn: () => tagsAPI.list() as Promise<Tag[]>,
  });

  const { data: trips } = useQuery<Trip[]>({
    queryKey: ["trips"],
    queryFn: () => tripsAPI.list() as Promise<Trip[]>,
  });

  // Precompute usage counts once per data refresh instead of running
  // a nested `transactions.filter(some(...))` inside every tags.map()
  // iteration in the manage-tags modal. Was O(tags × txns × txn.tags)
  // per render — fine at 50 tags / 100 txns, brutal at 5k.
  const tagUsageById = useMemo(() => {
    const counts = new Map<string, number>();
    if (!transactions) return counts;
    for (const tx of transactions) {
      if (!tx.tags) continue;
      for (const t of tx.tags) {
        counts.set(t.id, (counts.get(t.id) ?? 0) + 1);
      }
    }
    return counts;
  }, [transactions]);

  const invalidateAfterMutation = () => {
    queryClient.invalidateQueries({ queryKey: ["transactions"] });
    queryClient.invalidateQueries({ queryKey: ["transaction-summary"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    queryClient.invalidateQueries({ queryKey: ["recurring-transactions"] });
    queryClient.invalidateQueries({ queryKey: ["upcoming-occurrences"] });
  };

  const closeForm = () => {
    setShowCreate(false);
    setEditingTxn(null);
    setForm(defaultForm);
    setErrors({});
  };

  // Stable identity so the memoized TransactionRow doesn't re-render
  // when unrelated page state (modal forms, filters) changes.
  const openEdit = useCallback((tx: Transaction) => {
    setEditingTxn(tx);
    const usesDates = Array.isArray(tx.recurrence_dates) && tx.recurrence_dates.length > 0;
    setForm({
      amount: String(tx.amount),
      type: tx.type as "income" | "expense",
      category: tx.category,
      date: tx.date,
      description: tx.description ?? "",
      is_recurring: tx.is_recurring,
      recurring_interval: tx.recurring_interval ?? "",
      recurrence_mode: usesDates ? "dates" : "interval",
      recurrence_dates: tx.recurrence_dates ?? [],
      recurrence_weekend_rule: (tx.recurrence_weekend_rule as WeekendRule) ?? "strict",
      tag_ids: tx.tags?.map((t) => t.id) ?? [],
      trip_id: tx.trip_id ?? "",
    });
    setShowCreate(true);
  }, []);

  const toggleRecurrenceDay = (day: number) => {
    setForm((prev) => {
      const has = prev.recurrence_dates.includes(day);
      return {
        ...prev,
        recurrence_dates: has
          ? prev.recurrence_dates.filter((d) => d !== day)
          : [...prev.recurrence_dates, day].sort((a, b) => a - b),
      };
    });
  };

  const createMutation = useMutation({
    mutationFn: (data: Record<string, unknown>) => transactionsAPI.create(data),
    onSuccess: () => {
      invalidateAfterMutation();
      closeForm();
      toast.success("Transaction created successfully");
    },
    onError: () => toast.error("Failed to create transaction"),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Record<string, unknown> }) =>
      transactionsAPI.update(id, data),
    onSuccess: () => {
      invalidateAfterMutation();
      closeForm();
      toast.success("Transaction updated");
    },
    onError: () => toast.error("Failed to update transaction"),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => transactionsAPI.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["transactions"] });
      queryClient.invalidateQueries({ queryKey: ["transaction-summary"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      setDeleteId(null);
      toast.success("Transaction deleted");
    },
    onError: () => toast.error("Failed to delete transaction"),
  });

  const importMutation = useMutation({
    mutationFn: (rows: unknown[]) => transactionsAPI.importConfirm(rows) as Promise<ImportResult>,
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ["transactions"] });
      queryClient.invalidateQueries({ queryKey: ["transaction-summary"] });
      setShowImport(false);
      setImportPreview(null);
      toast.success(`Imported ${(data as ImportResult).imported} transactions`);
    },
    onError: () => toast.error("Import failed"),
  });

  const invalidateTagsAndTransactions = () => {
    queryClient.invalidateQueries({ queryKey: ["tags"] });
    queryClient.invalidateQueries({ queryKey: ["transactions"] });
  };

  const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

  const createTagMutation = useMutation({
    mutationFn: (data: { name: string; color: string }) => tagsAPI.create(data),
    onSuccess: () => {
      invalidateTagsAndTransactions();
      setNewTagDraft({ name: "", color: "#6366f1" });
      setTagErrors({});
      toast.success("Tag created");
    },
    onError: () => toast.error("Failed to create tag"),
  });

  const updateTagMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: { name: string; color: string } }) =>
      tagsAPI.update(id, data),
    onSuccess: () => {
      invalidateTagsAndTransactions();
      setEditingTagId(null);
      setTagErrors({});
      toast.success("Tag renamed");
    },
    onError: () => toast.error("Failed to update tag"),
  });

  const deleteTagMutation = useMutation({
    mutationFn: (id: string) => tagsAPI.delete(id),
    onSuccess: () => {
      invalidateTagsAndTransactions();
      // If user was editing the tag we just deleted, exit edit mode
      if (editingTagId && editingTagId === deleteTagId) setEditingTagId(null);
      setDeleteTagId(null);
      toast.success("Tag deleted");
    },
    onError: () => toast.error("Failed to delete tag"),
  });

  const validateTagDraft = (draft: { name: string; color: string }, scope: "new" | "edit"): boolean => {
    const errs: Record<string, string> = {};
    const name = draft.name.trim();
    if (!name) {
      errs[`${scope}_name`] = "Name is required";
    } else {
      // Duplicate check (case-insensitive). When editing, allow keeping the same name on the same tag.
      const duplicate = tags?.some(
        (t) =>
          t.name.toLowerCase() === name.toLowerCase() &&
          !(scope === "edit" && t.id === editingTagId)
      );
      if (duplicate) errs[`${scope}_name`] = "A tag with this name already exists";
    }
    if (!HEX_COLOR_RE.test(draft.color)) {
      errs[`${scope}_color`] = "Color must be a 7-char hex (#RRGGBB)";
    }
    setTagErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const startEditTag = (tag: Tag) => {
    setEditingTagId(tag.id);
    setTagEditDraft({ name: tag.name, color: tag.color });
    setTagErrors({});
  };

  const cancelEditTag = () => {
    setEditingTagId(null);
    setTagErrors({});
  };

  const submitEditTag = () => {
    if (!editingTagId) return;
    if (!validateTagDraft(tagEditDraft, "edit")) return;
    updateTagMutation.mutate({
      id: editingTagId,
      data: { name: tagEditDraft.name.trim(), color: tagEditDraft.color },
    });
  };

  const submitNewTag = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateTagDraft(newTagDraft, "new")) return;
    createTagMutation.mutate({ name: newTagDraft.name.trim(), color: newTagDraft.color });
  };

  const closeManageTags = () => {
    setShowManageTags(false);
    setEditingTagId(null);
    setTagErrors({});
    setNewTagDraft({ name: "", color: "#6366f1" });
  };

  const validate = () => {
    const errs: Record<string, string> = {};
    if (!form.amount || parseFloat(form.amount) <= 0) errs.amount = "Amount must be greater than 0";
    if (!form.category.trim()) errs.category = "Category is required";
    if (!form.date) errs.date = "Date is required";
    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    const usesCustomDates =
      form.is_recurring && form.recurrence_mode === "dates" && form.recurrence_dates.length > 0;
    const payload = {
      amount: parseFloat(form.amount),
      type: form.type,
      category: form.category,
      date: form.date,
      description: form.description || null,
      is_recurring: form.is_recurring,
      recurring_interval:
        form.is_recurring && form.recurrence_mode === "interval" && form.recurring_interval
          ? form.recurring_interval
          : null,
      recurrence_dates: usesCustomDates ? form.recurrence_dates : null,
      recurrence_weekend_rule: usesCustomDates ? form.recurrence_weekend_rule : null,
      tag_ids: form.tag_ids,
      trip_id: form.trip_id || null,
    };
    if (editingTxn) {
      updateMutation.mutate({ id: editingTxn.id, data: payload });
    } else {
      createMutation.mutate(payload);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (desktop && file.size >= 1024 * 1024) {
      toast.error("CSV is too large", "Use a file smaller than 1 MiB and at most 2,000 rows.");
      e.target.value = "";
      return;
    }
    try {
      const preview = (await transactionsAPI.importPreview(file)) as ImportPreviewResponse;
      setImportPreview(preview);
      setShowImport(true);
    } catch (error) {
      toast.error("Failed to parse CSV file", error instanceof APIError ? error.detail : undefined);
    }
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const toggleTag = (tagId: string) => {
    setForm((prev) => ({
      ...prev,
      tag_ids: prev.tag_ids.includes(tagId)
        ? prev.tag_ids.filter((id) => id !== tagId)
        : [...prev.tag_ids, tagId],
    }));
  };

  const hasActiveFilters =
    !!filters.type ||
    !!filters.category.trim() ||
    !!searchInput.trim() ||
    recurringOnly ||
    filters.start_date !== defaultStartDate ||
    filters.end_date !== defaultEndDate;

  const resetFilters = () => {
    setSearchInput("");
    setDebouncedSearch("");
    setRecurringOnly(false);
    setFilters({
      type: "",
      category: "",
      start_date: defaultStartDate,
      end_date: defaultEndDate,
    });
  };

  return (
    <motion.div
      className="max-w-7xl mx-auto space-y-6"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
    >
      <motion.div variants={staggerItem}>
        <PageHeader
          eyebrow="Ledger"
          title="Transactions"
          subtitle={desktop ? "Record income and expenses, schedule recurring entries or import a CSV." : "Track unassigned income and expenses, recurring schedules, and CSV imports."}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv"
                className="hidden"
                onChange={handleFileUpload}
              />
              <Button
                variant="outline"
                icon={<Settings size={16} />}
                onClick={() => setShowManageTags(true)}
              >
                Manage Tags
              </Button>
              <Button
                variant="outline"
                icon={<Upload size={16} />}
                onClick={() => fileInputRef.current?.click()}
              >
                Import CSV
              </Button>
              <Button icon={<Plus size={16} />} onClick={() => setShowCreate(true)}>
                Add Transaction
              </Button>
            </div>
          }
        />
      </motion.div>

      {/* The offline ledger has no account cutover or online review flow. */}
      {!desktop && <motion.div variants={staggerItem}>
        <div className="rounded-2xl border border-border bg-card/80 px-5 py-3.5 text-sm text-muted-foreground flex items-start sm:items-center gap-3 shadow-sm">
          <Info size={16} className="text-primary shrink-0 mt-0.5 sm:mt-0" />
          <p className="leading-relaxed">
            These unassigned records are separate from verified account balances.{" "}
            <Link
              href="/review#posted"
              className="font-medium text-foreground underline underline-offset-4 hover:text-primary"
            >
              Review exact posted account activity, refunds and transfers
            </Link>{" "}
            or{" "}
            <Link
              href="/review"
              className="font-medium text-foreground underline underline-offset-4 hover:text-primary"
            >
              create an account-linked draft
            </Link>
            .
          </p>
        </div>
      </motion.div>}

      {/* Tabs */}
      <motion.div variants={staggerItem}>
        <Tabs value={activeTab} onChange={setActiveTab}>
          <TabList>
            <Tab value="all">All Transactions</Tab>
            <Tab value="recurring">Subscriptions</Tab>
          </TabList>

          <TabPanel value="all">
            <div className="space-y-6">
              {/* Search & Filter Card */}
              <Card className="rounded-2xl border border-border bg-card shadow-sm">
                <CardContent className="p-4 sm:p-5 pt-4 sm:pt-5 space-y-4">
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end">
                    <div className="sm:col-span-2 lg:col-span-4 space-y-1.5">
                      <label htmlFor="tx-search" className="block text-sm font-medium text-foreground">
                        Search
                      </label>
                      <div className="relative">
                        <Search
                          size={15}
                          className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none"
                        />
                        <input
                          id="tx-search"
                          type="search"
                          placeholder="Search description or category..."
                          value={searchInput}
                          onChange={(e) => setSearchInput(e.target.value)}
                          className="flex h-9 w-full rounded-lg border border-input hover:border-muted-foreground/30 bg-muted/50 pl-9 pr-8 py-2 text-sm transition-colors placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:border-transparent"
                        />
                        {searchInput && (
                          <button
                            type="button"
                            onClick={() => setSearchInput("")}
                            aria-label="Clear search"
                            className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground p-0.5 rounded"
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="lg:col-span-2">
                      <Select
                        label="Type"
                        options={[
                          { value: "", label: "All Types" },
                          { value: "income", label: "Income" },
                          { value: "expense", label: "Expense" },
                        ]}
                        value={filters.type}
                        onChange={(e) => setFilters({ ...filters, type: e.target.value })}
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <Input
                        label="Category"
                        placeholder="e.g. food..."
                        value={filters.category}
                        onChange={(e) => setFilters({ ...filters, category: e.target.value })}
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <Input
                        label="From"
                        type="date"
                        value={filters.start_date}
                        onChange={(e) => setFilters({ ...filters, start_date: e.target.value })}
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <Input
                        label="To"
                        type="date"
                        value={filters.end_date}
                        onChange={(e) => setFilters({ ...filters, end_date: e.target.value })}
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-3 pt-1 border-t border-border/50">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        aria-pressed={recurringOnly}
                        onClick={() => setRecurringOnly((v) => !v)}
                        className={cn(
                          "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-all border",
                          recurringOnly
                            ? "bg-primary text-primary-foreground border-primary shadow-sm"
                            : "bg-muted/60 text-muted-foreground border-border hover:bg-muted hover:text-foreground"
                        )}
                      >
                        <RefreshCw size={13} />
                        Recurring only
                      </button>
                    </div>

                    {hasActiveFilters && (
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        icon={<RotateCcw size={13} />}
                        onClick={resetFilters}
                      >
                        Reset filters
                      </Button>
                    )}
                  </div>
                </CardContent>
              </Card>

              {/* Summary Cards */}
              {summary && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">Total Income</p>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums text-[var(--ok)] mt-1.5">
                        {formatCurrency(summary.total_income)}
                      </p>
                    </CardContent>
                  </Card>
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">Total Expenses</p>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums text-[var(--bad)] mt-1.5">
                        {formatCurrency(summary.total_expenses)}
                      </p>
                    </CardContent>
                  </Card>
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">Net</p>
                      <p
                        className={cn(
                          "text-2xl font-semibold tracking-tight tabular-nums mt-1.5",
                          summary.net >= 0 ? "text-[var(--ok)]" : "text-[var(--bad)]"
                        )}
                      >
                        {formatCurrency(summary.net)}
                      </p>
                    </CardContent>
                  </Card>
                </div>
              )}

              {/* Transactions Table */}
              <Card className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
                <CardHeader className="px-6 py-5 border-b border-border/60 flex flex-row items-center justify-between space-y-0">
                  <h2 className="text-base font-semibold text-foreground">Recent Transactions</h2>
                  {transactions && (
                    <span className="text-xs text-muted-foreground tabular-nums">
                      {transactions.length}
                      {hasMore ? "+" : ""} shown
                    </span>
                  )}
                </CardHeader>
                {isLoading ? (
                  <div className="p-5 space-y-3">
                    {[...Array(5)].map((_, i) => (
                      <Skeleton key={i} height={48} className="rounded-xl" />
                    ))}
                  </div>
                ) : isError && !pages ? (
                  <div role="alert" className="p-5 text-sm">
                    Couldn’t load transactions. <button className="underline" onClick={() => void refetch()}>Retry</button>
                  </div>
                ) : transactions && transactions.length > 0 ? (
                  <>
                    <div className="hidden sm:block overflow-x-auto">
                      <table className="w-full">
                        <thead>
                          <tr className="border-b border-border bg-muted/50">
                            <th className="text-left px-5 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Date
                            </th>
                            <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Description
                            </th>
                            <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Category
                            </th>
                            <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Tags
                            </th>
                            <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Type
                            </th>
                            <th className="text-right px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Amount
                            </th>
                            <th className="text-right px-5 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                              Actions
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {transactions.map((tx) => (
                            <TransactionRow
                              key={tx.id}
                              tx={tx}
                              onEdit={openEdit}
                              onDelete={setDeleteId}
                            />
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {/* Mobile cards */}
                    <div className="sm:hidden divide-y divide-border/60">
                      {transactions.map((tx) => {
                        const isIncome = tx.type === "income";
                        const label = tx.description || tx.category;
                        return (
                          <div
                            key={tx.id}
                            className="p-4 flex items-start justify-between gap-3 hover:bg-muted/30 transition-colors"
                          >
                            <div className="flex items-start gap-3 min-w-0">
                              <div
                                className={cn(
                                  "p-2 rounded-xl shrink-0 mt-0.5",
                                  isIncome ? "bg-[var(--ok)]/10" : "bg-[var(--bad)]/10"
                                )}
                              >
                                {isIncome ? (
                                  <ArrowUpRight size={16} className="text-[var(--ok)]" />
                                ) : (
                                  <ArrowDownRight size={16} className="text-[var(--bad)]" />
                                )}
                              </div>
                              <div className="min-w-0">
                                <p className="text-sm font-semibold text-foreground truncate">
                                  {tx.description || (
                                    <span className="capitalize">{tx.category}</span>
                                  )}
                                </p>
                                <div className="flex flex-wrap items-center gap-1.5 mt-1">
                                  <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium capitalize text-foreground ring-1 ring-inset ring-border/70">
                                    {tx.category}
                                  </span>
                                  <span className="text-xs text-muted-foreground tabular-nums">
                                    {tx.date}
                                  </span>
                                  {tx.is_recurring && (
                                    <span className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary capitalize">
                                      <RefreshCw size={10} />
                                      {formatRecurrenceMeta(tx)}
                                    </span>
                                  )}
                                </div>
                                {tx.tags && tx.tags.length > 0 && (
                                  <div className="flex flex-wrap gap-1 mt-1.5">
                                    {tx.tags.map((tag) => (
                                      <span
                                        key={tag.id}
                                        className="text-[11px] font-medium px-2 py-0.5 rounded-full"
                                        style={{
                                          backgroundColor: tag.color + "20",
                                          color: tag.color,
                                        }}
                                      >
                                        {tag.name}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            </div>
                            <div className="text-right shrink-0">
                              <p
                                className={cn(
                                  "text-sm font-semibold tabular-nums",
                                  isIncome ? "text-[var(--ok)]" : "text-[var(--bad)]"
                                )}
                              >
                                {isIncome ? "+" : "-"}
                                {formatCurrency(tx.amount)}
                              </p>
                              <div className="flex items-center justify-end gap-1 mt-1.5">
                                <button
                                  type="button"
                                  onClick={() => openEdit(tx)}
                                  aria-label={`Edit ${label}`}
                                  className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
                                >
                                  <Pencil size={14} />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleteId(tx.id)}
                                  aria-label={`Delete ${label}`}
                                  className="p-1.5 rounded-lg text-muted-foreground hover:text-[var(--bad)] hover:bg-[var(--bad)]/10 transition-colors"
                                >
                                  <Trash2 size={14} />
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                    <div className="flex items-center justify-between gap-4 px-5 py-3.5 border-t border-border/60 text-xs">
                      <span className="text-muted-foreground tabular-nums">
                        Showing {transactions.length}
                        {hasMore ? "+" : ""} transaction
                        {transactions.length === 1 ? "" : "s"}
                      </span>
                      {hasMore && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void fetchNextPage()}
                          loading={isFetchingNextPage}
                        >
                          {isFetchNextPageError ? "Retry loading more" : "Load " + PAGE_STEP + " more"}
                        </Button>
                      )}
                    </div>
                  </>
                ) : (
                  <EmptyState
                    icon={Receipt}
                    title={hasActiveFilters ? "No matching transactions" : "No transactions yet"}
                    description={
                      hasActiveFilters
                        ? "Try adjusting your search or filter criteria to see more records."
                        : "Add your first transaction to start tracking your finances."
                    }
                    action={
                      hasActiveFilters ? (
                        <Button size="sm" variant="outline" onClick={resetFilters} icon={<RotateCcw size={14} />}>
                          Reset filters
                        </Button>
                      ) : (
                        <Button size="sm" onClick={() => setShowCreate(true)} icon={<Plus size={14} />}>
                          Add Transaction
                        </Button>
                      )
                    }
                  />
                )}
              </Card>
            </div>
          </TabPanel>

          <TabPanel value="recurring">
            <div className="space-y-6">
              {recurring && (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">
                        Monthly Recurring Cost
                      </p>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums text-[var(--bad)] mt-1.5">
                        {formatCurrency(recurring.total_monthly_recurring)}
                      </p>
                    </CardContent>
                  </Card>
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">Recurring Income</p>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums text-[var(--ok)] mt-1.5">
                        {formatCurrency(recurring.recurring_income)}
                      </p>
                    </CardContent>
                  </Card>
                  <Card className="rounded-2xl border border-border bg-card shadow-sm">
                    <CardContent className="p-5 pt-5">
                      <p className="text-xs font-medium text-muted-foreground">
                        Active Subscriptions
                      </p>
                      <p className="text-2xl font-semibold tracking-tight tabular-nums text-foreground mt-1.5">
                        {recurring.subscriptions.length}
                      </p>
                    </CardContent>
                  </Card>
                </div>
              )}

              {recurring && recurring.subscriptions.length > 0 ? (
                <Card className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
                  <CardHeader className="px-6 py-5 border-b border-border/60">
                    <div className="flex items-center gap-2">
                      <RefreshCw size={18} className="text-primary" />
                      <h2 className="text-base font-semibold">Recurring Transactions</h2>
                    </div>
                  </CardHeader>
                  <div className="divide-y divide-border/60">
                    {recurring.subscriptions.map((sub) => {
                      const cadenceLabel =
                        sub.recurrence_dates && sub.recurrence_dates.length > 0
                          ? `Days ${sub.recurrence_dates.join(", ")}`
                          : sub.recurring_interval || "monthly";
                      const isIncome = sub.type === "income";
                      return (
                        <div
                          key={sub.id}
                          className="px-6 py-4 flex items-center justify-between gap-4 hover:bg-muted/30 transition-colors"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <div
                              className={cn(
                                "p-2 rounded-xl shrink-0",
                                isIncome ? "bg-[var(--ok)]/10" : "bg-[var(--bad)]/10"
                              )}
                            >
                              <RefreshCw
                                size={16}
                                className={isIncome ? "text-[var(--ok)]" : "text-[var(--bad)]"}
                              />
                            </div>
                            <div className="min-w-0">
                              <p className="text-sm font-semibold text-foreground truncate">
                                {sub.description || sub.category}
                              </p>
                              <div className="flex flex-wrap gap-2 mt-1 items-center">
                                <Badge variant="neutral" className="capitalize">
                                  {cadenceLabel}
                                </Badge>
                                {sub.next_due_date && (
                                  <span className="text-xs text-muted-foreground tabular-nums">
                                    Next: {sub.next_due_date}
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>
                          <p
                            className={cn(
                              "text-sm font-semibold tabular-nums shrink-0",
                              isIncome ? "text-[var(--ok)]" : "text-[var(--bad)]"
                            )}
                          >
                            {isIncome ? "+" : "-"}
                            {formatCurrency(sub.amount)}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                </Card>
              ) : (
                <Card className="rounded-2xl border border-border bg-card shadow-sm">
                  <EmptyState
                    icon={RefreshCw}
                    title="No recurring transactions"
                    description="Mark transactions as recurring when creating them to track subscriptions."
                  />
                </Card>
              )}

              {upcoming && upcoming.occurrences.length > 0 && (
                <Card className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden">
                  <CardHeader className="px-6 py-5 border-b border-border/60">
                    <div className="flex items-center gap-2">
                      <RefreshCw size={18} className="text-primary" />
                      <h2 className="text-base font-semibold">
                        Next {upcoming.window_days} Days
                      </h2>
                    </div>
                  </CardHeader>
                  <div className="divide-y divide-border/60">
                    {upcoming.occurrences.map((occ, i) => {
                      const isIncome = occ.type === "income";
                      return (
                        <div
                          key={`${occ.transaction_id}-${occ.date}-${i}`}
                          className="px-6 py-3.5 flex items-center justify-between gap-4 text-sm hover:bg-muted/30 transition-colors"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <span className="text-xs font-medium text-muted-foreground tabular-nums w-24 shrink-0">
                              {occ.date}
                            </span>
                            <span className="font-medium text-foreground truncate">
                              {occ.description || occ.category}
                            </span>
                          </div>
                          <span
                            className={cn(
                              "font-semibold tabular-nums shrink-0",
                              isIncome ? "text-[var(--ok)]" : "text-[var(--bad)]"
                            )}
                          >
                            {isIncome ? "+" : "-"}
                            {formatCurrency(occ.amount)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </Card>
              )}
            </div>
          </TabPanel>
        </Tabs>
      </motion.div>

      {/* Create / Edit Transaction Modal */}
      <Modal
        open={showCreate}
        onClose={closeForm}
        title={editingTxn ? "Edit Transaction" : "Add Transaction"}
        size="md"
      >
        <form onSubmit={handleSubmit}>
          <ModalBody className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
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
              <Select
                label="Type"
                value={form.type}
                onChange={(e) => setForm({ ...form, type: e.target.value as "income" | "expense" })}
                options={[
                  { value: "income", label: "Income" },
                  { value: "expense", label: "Expense" },
                ]}
              />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <Input
                label="Category"
                placeholder="e.g. food, rent, salary"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                error={errors.category}
              />
              <Input
                label="Date"
                type="date"
                value={form.date}
                onChange={(e) => setForm({ ...form, date: e.target.value })}
                error={errors.date}
              />
            </div>
            <Textarea
              label="Description (optional)"
              placeholder="Add a note..."
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />

            {trips && trips.length > 0 && (
              <Select
                label="Trip (optional)"
                value={form.trip_id}
                onChange={(e) => setForm({ ...form, trip_id: e.target.value })}
                options={[
                  { value: "", label: "None" },
                  ...trips.map((t) => ({ value: t.id, label: t.title })),
                ]}
              />
            )}

            {/* Tags */}
            {tags && tags.length > 0 && (
              <div>
                <label className="text-sm font-medium block mb-2">Tags</label>
                <div className="flex flex-wrap gap-2">
                  {tags.map((tag) => (
                    <button
                      key={tag.id}
                      type="button"
                      onClick={() => toggleTag(tag.id)}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium transition-all border ${
                        form.tag_ids.includes(tag.id)
                          ? "border-transparent shadow-sm"
                          : "border-border opacity-60 hover:opacity-100"
                      }`}
                      style={
                        form.tag_ids.includes(tag.id)
                          ? { backgroundColor: tag.color + "30", color: tag.color }
                          : {}
                      }
                    >
                      <TagIcon size={10} />
                      {tag.name}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Recurring toggle */}
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setForm({ ...form, is_recurring: !form.is_recurring })}
                className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                  form.is_recurring ? "bg-primary" : "bg-input"
                }`}
              >
                <span
                  className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform shadow-sm ${
                    form.is_recurring ? "translate-x-6" : "translate-x-1"
                  }`}
                />
              </button>
              <span className="text-sm font-medium">Recurring transaction</span>
            </div>
            {form.is_recurring && (
              <div className="space-y-3">
                <Select
                  label="Recurrence type"
                  value={form.recurrence_mode}
                  onChange={(e) =>
                    setForm({ ...form, recurrence_mode: e.target.value as "interval" | "dates" })
                  }
                  options={[
                    { value: "interval", label: "Standard interval" },
                    { value: "dates", label: "Custom days of month (e.g. salary on 1 & 15)" },
                  ]}
                />
                {form.recurrence_mode === "interval" ? (
                  <Select
                    label="Frequency"
                    value={form.recurring_interval}
                    onChange={(e) => setForm({ ...form, recurring_interval: e.target.value })}
                    options={[
                      { value: "weekly", label: "Weekly" },
                      { value: "biweekly", label: "Bi-weekly" },
                      { value: "monthly", label: "Monthly" },
                      { value: "quarterly", label: "Quarterly" },
                      { value: "yearly", label: "Yearly" },
                    ]}
                  />
                ) : (
                  <div className="space-y-3">
                    <div>
                      <label className="text-sm font-medium block mb-2">Days of the month</label>
                      <div className="flex flex-wrap gap-1.5">
                        {Array.from({ length: 31 }, (_, i) => i + 1).map((day) => {
                          const selected = form.recurrence_dates.includes(day);
                          return (
                            <button
                              key={day}
                              type="button"
                              onClick={() => toggleRecurrenceDay(day)}
                              className={`h-8 w-8 rounded-md text-xs font-medium tabular-nums transition-colors border ${
                                selected
                                  ? "bg-primary text-primary-foreground border-primary"
                                  : "border-border hover:bg-muted"
                              }`}
                            >
                              {day}
                            </button>
                          );
                        })}
                      </div>
                      <p className="text-xs text-muted-foreground mt-2">
                        Day 29–31 will clamp to the last day of shorter months.
                      </p>
                    </div>
                    <Select
                      label="If a payday falls on a weekend"
                      value={form.recurrence_weekend_rule}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          recurrence_weekend_rule: e.target.value as WeekendRule,
                        })
                      }
                      options={WEEKEND_RULE_OPTIONS}
                    />
                  </div>
                )}
              </div>
            )}
          </ModalBody>
          <ModalFooter>
            <Button variant="outline" type="button" onClick={closeForm}>
              Cancel
            </Button>
            <Button type="submit" loading={createMutation.isPending || updateMutation.isPending}>
              {editingTxn ? "Save Changes" : "Create"}
            </Button>
          </ModalFooter>
        </form>
      </Modal>

      {/* Import Preview Modal */}
      <Modal
        open={showImport}
        onClose={() => {
          setShowImport(false);
          setImportPreview(null);
        }}
        title="Import Transactions"
        size="lg"
      >
        <ModalBody>
          {importPreview && (
            <div className="space-y-3">
              <p className="text-sm text-muted-foreground tabular-nums">
                Found <strong>{importPreview.valid_rows}</strong> valid rows out of{" "}
                {importPreview.total_rows} total rows.
              </p>
              {desktop && <p className="text-sm text-muted-foreground">
                Review every entry. Importing the same file again creates duplicate transactions.
              </p>}
              <div className="max-h-[300px] overflow-auto rounded-xl border border-border">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-card border-b border-border">
                    <tr>
                      <th className="text-left py-2.5 px-3 text-xs font-semibold text-muted-foreground uppercase">
                        Date
                      </th>
                      <th className="text-left py-2.5 px-3 text-xs font-semibold text-muted-foreground uppercase">
                        Description
                      </th>
                      <th className="text-left py-2.5 px-3 text-xs font-semibold text-muted-foreground uppercase">
                        Category
                      </th>
                      <th className="text-left py-2.5 px-3 text-xs font-semibold text-muted-foreground uppercase">
                        Type
                      </th>
                      <th className="text-right py-2.5 px-3 text-xs font-semibold text-muted-foreground uppercase">
                        Amount
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {(desktop ? importPreview.rows : importPreview.rows.slice(0, 20)).map((row, i) => (
                      <tr key={i} className="hover:bg-muted/30">
                        <td className="py-2 px-3 tabular-nums whitespace-nowrap">{row.date}</td>
                        <td className="py-2 px-3 text-muted-foreground">
                          {row.description || "\u2014"}
                        </td>
                        <td className="py-2 px-3 capitalize">{row.category}</td>
                        <td className="py-2 px-3">
                          <Badge variant={row.type === "income" ? "success" : "danger"}>
                            {row.type}
                          </Badge>
                        </td>
                        <td className="py-2 px-3 text-right font-medium tabular-nums">
                          {formatCurrency(row.amount)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!desktop && importPreview.rows.length > 20 && (
                <p className="text-xs text-muted-foreground tabular-nums">
                  Showing first 20 of {importPreview.rows.length} rows...
                </p>
              )}
            </div>
          )}
        </ModalBody>
        <ModalFooter>
          <Button
            variant="outline"
            onClick={() => {
              setShowImport(false);
              setImportPreview(null);
            }}
          >
            Cancel
          </Button>
          <Button
            loading={importMutation.isPending}
            onClick={() => importPreview && importMutation.mutate(importPreview.rows)}
          >
            Import {importPreview?.valid_rows ?? 0} {importPreview?.valid_rows === 1 ? "Transaction" : "Transactions"}
          </Button>
        </ModalFooter>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        open={!!deleteId}
        onClose={() => setDeleteId(null)}
        title="Delete Transaction"
        size="sm"
      >
        <ModalBody>
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete this transaction? This action cannot be undone.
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

      {/* Manage Tags Modal */}
      <Modal open={showManageTags} onClose={closeManageTags} title="Manage Tags" size="md">
        <ModalBody className="space-y-4">
          {tags && tags.length > 0 ? (
            <div className="divide-y divide-border rounded-xl border border-border overflow-hidden">
              {tags.map((tag) => {
                const usage = tagUsageById.get(tag.id) ?? 0;
                const isEditing = editingTagId === tag.id;
                return (
                  <div key={tag.id} className="p-3 flex items-center gap-3">
                    {isEditing ? (
                      <>
                        <input
                          type="color"
                          value={tagEditDraft.color}
                          onChange={(e) =>
                            setTagEditDraft({ ...tagEditDraft, color: e.target.value })
                          }
                          className="h-9 w-10 rounded-lg border border-input bg-muted/50 cursor-pointer flex-shrink-0"
                          aria-label="Tag color"
                        />
                        <div className="flex-1">
                          <Input
                            value={tagEditDraft.name}
                            onChange={(e) =>
                              setTagEditDraft({ ...tagEditDraft, name: e.target.value })
                            }
                            error={tagErrors.edit_name || tagErrors.edit_color}
                            placeholder="Tag name"
                          />
                        </div>
                        <div className="flex items-center gap-1 flex-shrink-0">
                          <button
                            type="button"
                            onClick={submitEditTag}
                            disabled={updateTagMutation.isPending}
                            className="text-[var(--ok)] hover:text-[var(--ok)] p-1.5 rounded-lg hover:bg-muted disabled:opacity-50"
                            aria-label="Save tag"
                          >
                            <Check size={16} />
                          </button>
                          <button
                            type="button"
                            onClick={cancelEditTag}
                            className="text-muted-foreground hover:text-foreground p-1.5 rounded-lg hover:bg-muted"
                            aria-label="Cancel edit"
                          >
                            <X size={16} />
                          </button>
                        </div>
                      </>
                    ) : (
                      <>
                        <span
                          className="h-5 w-5 rounded-full border border-border flex-shrink-0"
                          style={{ backgroundColor: tag.color }}
                          aria-hidden
                        />
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium truncate">{tag.name}</p>
                          <p className="text-xs text-muted-foreground tabular-nums">
                            {usage === 0
                              ? "Not used"
                              : `Used on ${usage} transaction${usage === 1 ? "" : "s"}`}
                          </p>
                        </div>
                        <div className="flex items-center gap-1 flex-shrink-0">
                          <button
                            type="button"
                            onClick={() => startEditTag(tag)}
                            className="text-muted-foreground hover:text-foreground p-1.5 rounded-lg hover:bg-muted transition-colors"
                            aria-label={`Edit ${tag.name}`}
                          >
                            <Pencil size={14} />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTagId(tag.id)}
                            className="text-muted-foreground hover:text-[var(--bad)] p-1.5 rounded-lg hover:bg-[var(--bad)]/10 transition-colors"
                            aria-label={`Delete ${tag.name}`}
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-border p-6 text-center">
              <TagIcon size={20} className="mx-auto text-muted-foreground mb-2" />
              <p className="text-sm text-muted-foreground">No tags yet. Create one below.</p>
            </div>
          )}

          {/* Create tag form */}
          <form onSubmit={submitNewTag} className="space-y-2 pt-3 border-t border-border">
            <p className="text-sm font-medium">Create tag</p>
            <div className="flex items-start gap-2">
              <input
                type="color"
                value={newTagDraft.color}
                onChange={(e) => setNewTagDraft({ ...newTagDraft, color: e.target.value })}
                className="h-9 w-10 rounded-lg border border-input bg-muted/50 cursor-pointer flex-shrink-0 mt-[2px]"
                aria-label="New tag color"
              />
              <div className="flex-1">
                <Input
                  placeholder="e.g. groceries"
                  value={newTagDraft.name}
                  onChange={(e) => setNewTagDraft({ ...newTagDraft, name: e.target.value })}
                  error={tagErrors.new_name || tagErrors.new_color}
                />
              </div>
              <Button
                type="submit"
                size="sm"
                loading={createTagMutation.isPending}
                icon={<Plus size={14} />}
              >
                Add
              </Button>
            </div>
          </form>
        </ModalBody>
        <ModalFooter>
          <Button variant="outline" onClick={closeManageTags}>
            Close
          </Button>
        </ModalFooter>
      </Modal>

      {/* Delete Tag Confirmation Sub-modal */}
      <Modal
        open={!!deleteTagId}
        onClose={() => setDeleteTagId(null)}
        title="Delete Tag"
        size="sm"
      >
        <ModalBody>
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete this tag? It will be detached from any transactions
            it&apos;s currently attached to. This action cannot be undone.
          </p>
        </ModalBody>
        <ModalFooter>
          <Button variant="outline" onClick={() => setDeleteTagId(null)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            loading={deleteTagMutation.isPending}
            onClick={() => deleteTagId && deleteTagMutation.mutate(deleteTagId)}
          >
            Delete
          </Button>
        </ModalFooter>
      </Modal>
    </motion.div>
  );
}
