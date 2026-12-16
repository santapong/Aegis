"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence, MotionConfig } from "framer-motion";
import {
  AlertTriangle,
  ArrowRight,
  CalendarRange,
  Check,
  ChevronDown,
  CornerDownLeft,
  LayoutGrid,
  Lightbulb,
  MessageSquare,
  Settings2,
  Sparkles,
  Target,
  Trash2,
  TrendingUp,
  Wallet,
  Wrench,
  X,
  XCircle,
} from "lucide-react";
import { useAppStore } from "@/stores/app-store";
import {
  APIError,
  aiAPI,
  capabilitiesAPI,
  type AIForecastPayload,
  type AgentApplyActionResponse,
  type AgentChatMessage,
  type AgentProposedAction,
  type AgentToolTrace,
} from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { slideInRight } from "@/lib/animations";
import { AIOrb, type OrbState } from "@/components/ai/ai-orb";
import {
  AIModelSelector,
  getProviderMeta,
} from "@/components/ai/ai-model-selector";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn, formatCurrency } from "@/lib/utils";
import type { AIRecommendation } from "@/types";

type AgentTab = "agent" | "insights" | "forecast";

interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
  model?: string;
  tool_traces?: AgentToolTrace[];
  proposed_actions?: AgentProposedAction[];
  warnings?: string[];
  appliedActions?: Record<string, AgentApplyActionResponse>;
  dismissedActionIds?: string[];
}

interface InlineErrorState {
  message: string;
  isUnconfigured: boolean;
  isModelError: boolean;
}

const STARTER_CHIPS = [
  "สรุปรายรับ-รายจ่าย 30 วันล่าสุด",
  "Top spending categories & where to cut",
  "Build a 50/30/20 Money View for me",
  "Forecast my cashflow for 6 months",
];

const ACTION_META: Record<
  AgentProposedAction["action_type"],
  { label: string; icon: typeof LayoutGrid }
> = {
  create_view: { label: "Money View", icon: LayoutGrid },
  create_budget: { label: "Budget", icon: Wallet },
  create_goal: { label: "Savings Goal", icon: Target },
  create_plan: { label: "Plan", icon: CalendarRange },
};

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

function toErrorState(err: unknown, fallback: string): InlineErrorState {
  if (err instanceof APIError) {
    const detail = err.detail || err.message || fallback;
    const lower = detail.toLowerCase();
    const isUnconfigured =
      err.status === 503 ||
      err.code === "ai_not_configured" ||
      lower.includes("not set") ||
      lower.includes("not configured");
    const isModelError =
      lower.includes("model_not_found") ||
      lower.includes("not available on") ||
      lower.includes("does not exist");
    return { message: detail, isUnconfigured, isModelError };
  }
  return {
    message: err instanceof Error ? err.message : fallback,
    isUnconfigured: false,
    isModelError: false,
  };
}

function renderInlineSegments(text: string): React.ReactNode[] {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold" style={{ color: "var(--fg)" }}>
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded px-1 py-0.5 font-mono text-[11px]"
          style={{
            background: "var(--pane)",
            color: "var(--fg)",
          }}
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function FormattedReply({ content }: { content: string }) {
  const blocks = content
    .trim()
    .split(/\n{2,}/)
    .filter((b) => b.trim().length > 0);

  return (
    <div className="space-y-2.5 text-[13px] leading-relaxed font-sans">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        const allBullets =
          lines.length > 0 &&
          lines.every((l) => /^\s*([-*•]|\d+\.)\s+/.test(l));

        if (allBullets) {
          const ordered = /^\s*\d+\.\s+/.test(lines[0]);
          const ListTag = ordered ? "ol" : "ul";
          return (
            <ListTag
              key={bIdx}
              className={cn(
                "space-y-1 pl-4",
                ordered ? "list-decimal" : "list-disc",
              )}
            >
              {lines.map((line, lIdx) => {
                const cleaned = line.replace(/^\s*([-*•]|\d+\.)\s+/, "");
                return (
                  <li key={lIdx} className="tabular-nums">
                    {renderInlineSegments(cleaned)}
                  </li>
                );
              })}
            </ListTag>
          );
        }

        return (
          <div key={bIdx} className="space-y-1">
            {lines.map((line, lIdx) => {
              const headingMatch = line.match(/^#{1,3}\s+(.+)$/);
              if (headingMatch) {
                return (
                  <p
                    key={lIdx}
                    className="font-semibold text-[13px]"
                    style={{ color: "var(--fg)" }}
                  >
                    {renderInlineSegments(headingMatch[1])}
                  </p>
                );
              }
              return (
                <p key={lIdx} className="tabular-nums">
                  {renderInlineSegments(line)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

function InlineAIErrorBanner({
  error,
  onOpenSettings,
  onOpenSelector,
  onResetModel,
}: {
  error: InlineErrorState;
  onOpenSettings: () => void;
  onOpenSelector: () => void;
  onResetModel?: () => void;
}) {
  return (
    <div
      className="rounded-2xl border p-3.5 space-y-2.5 font-sans text-xs"
      style={{
        borderColor: "color-mix(in oklab, var(--bad) 45%, transparent)",
        background: "color-mix(in oklab, var(--bad) 9%, transparent)",
        color: "var(--fg)",
      }}
    >
      <div className="flex items-start gap-2">
        <AlertTriangle
          size={15}
          className="shrink-0 mt-0.5"
          style={{ color: "var(--bad)" }}
        />
        <div className="space-y-1 min-w-0">
          <p className="font-semibold" style={{ color: "var(--bad)" }}>
            {error.isUnconfigured
              ? "AI provider needs configuration"
              : error.isModelError
                ? "Selected model not available"
                : "Request could not be completed"}
          </p>
          <p className="leading-relaxed" style={{ color: "var(--fg-2)" }}>
            {error.message}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 pl-6">
        <Link
          href="/settings"
          onClick={onOpenSettings}
          className="inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-[var(--pane)]"
          style={{
            borderColor: "var(--pane-edge)",
            background: "var(--pane)",
            color: "var(--accent)",
          }}
        >
          <Settings2 size={12} />
          Open Settings
        </Link>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={onOpenSelector}
          className="rounded-xl h-7 px-2.5 text-xs"
        >
          Switch Provider / Model
        </Button>
        {onResetModel && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onResetModel}
            className="rounded-xl h-7 px-2.5 text-xs"
          >
            Reset to Default Model
          </Button>
        )}
      </div>
    </div>
  );
}

export function AIPanel() {
  const pathname = usePathname();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const aiPanelOpen = useAppStore((s) => s.aiPanelOpen);
  const toggleAIPanel = useAppStore((s) => s.toggleAIPanel);
  const settings = useAppStore((s) => s.settings);
  const settingsHydrated = useAppStore((s) => s.settingsHydrated);
  const hydrateSettingsFromServer = useAppStore(
    (s) => s.hydrateSettingsFromServer,
  );

  const activeViewSlug = useMemo(() => {
    if (!pathname?.startsWith("/views/")) return undefined;
    const raw = pathname.slice("/views/".length).split("/")[0] || "";
    return raw ? decodeURIComponent(raw) : undefined;
  }, [pathname]);

  useEffect(() => {
    if (aiPanelOpen && !settingsHydrated) {
      void hydrateSettingsFromServer();
    }
  }, [aiPanelOpen, settingsHydrated, hydrateSettingsFromServer]);

  const [activeTab, setActiveTab] = useState<AgentTab>("agent");
  const [selectorOpen, setSelectorOpen] = useState(false);
  const [sessionOverride, setSessionOverride] = useState<{
    provider: string | null;
    model: string | null;
    baseUrl: string | null;
  } | null>(null);

  useEffect(() => {
    setSessionOverride(null);
  }, [settings.aiProvider, settings.aiModel, settings.aiBaseUrl]);

  const { data: capabilities } = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => capabilitiesAPI.get(),
    staleTime: 60_000,
    enabled: aiPanelOpen,
  });

  const activeProvider =
    sessionOverride?.provider ??
    settings.aiProvider ??
    capabilities?.ai_provider ??
    "openai";
  const activeModel = sessionOverride
    ? sessionOverride.model
    : settings.aiModel;
  const activeBaseUrl = sessionOverride
    ? sessionOverride.baseUrl
    : settings.aiBaseUrl;

  const { data: aiModels } = useQuery({
    queryKey: ["ai-models", activeProvider, activeBaseUrl ?? ""],
    queryFn: () =>
      aiAPI.models(
        activeProvider || undefined,
        activeBaseUrl || undefined,
      ),
    staleTime: 30_000,
    enabled: aiPanelOpen,
  });

  const providerMeta = getProviderMeta(activeProvider);
  const displayModel =
    activeModel || aiModels?.current || aiModels?.default || "default";

  // Agent chat state
  const [chatMessages, setChatMessages] = useState<ChatMessageItem[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState<InlineErrorState | null>(null);
  const [expandedTraces, setExpandedTraces] = useState<Record<string, boolean>>(
    {},
  );
  const [applyingActionId, setApplyingActionId] = useState<string | null>(null);
  const [composerFocused, setComposerFocused] = useState(false);
  const [justResolved, setJustResolved] = useState(false);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  // Insights tab state
  const [insightQuestion, setInsightQuestion] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [insightsError, setInsightsError] = useState<InlineErrorState | null>(
    null,
  );
  const [recommendations, setRecommendations] = useState<AIRecommendation[]>(
    [],
  );

  // Forecast tab state
  const [forecastMonths, setForecastMonths] = useState<3 | 6 | 12>(3);
  const [forecastLoading, setForecastLoading] = useState(false);
  const [forecastError, setForecastError] = useState<InlineErrorState | null>(
    null,
  );
  const [forecastResult, setForecastResult] =
    useState<AIForecastPayload | null>(null);

  const { data: historyData, isLoading: historyLoading } = useQuery({
    queryKey: ["ai-history"],
    queryFn: () => aiAPI.history(),
    enabled: aiPanelOpen && activeTab === "insights",
    staleTime: 30_000,
  });

  useEffect(() => {
    if (historyData) {
      setRecommendations(historyData);
    }
  }, [historyData]);

  useEffect(() => {
    if (activeTab === "agent" && chatMessages.length > 0) {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [chatMessages, chatLoading, activeTab]);

  const anyLoading = chatLoading || analyzing || forecastLoading;
  const orbState: OrbState = anyLoading
    ? "thinking"
    : justResolved
      ? "responding"
      : composerFocused || chatInput.length > 0 || insightQuestion.length > 0
        ? "listening"
        : "idle";

  const triggerResolvedPulse = () => {
    setJustResolved(true);
    setTimeout(() => setJustResolved(false), 650);
  };

  const getOverrides = () => ({
    provider: activeProvider || undefined,
    model: activeModel || undefined,
    base_url: activeBaseUrl || undefined,
  });

  const handleSendChat = async (promptOverride?: string) => {
    const text = (promptOverride ?? chatInput).trim();
    if (!text || chatLoading) return;
    if (text.length > 8000) {
      toast.error("Please shorten your message to 8,000 characters.");
      return;
    }

    const userMsg: ChatMessageItem = {
      id: makeId("user"),
      role: "user",
      content: text,
    };
    const nextHistory = [...chatMessages, userMsg];
    setChatMessages(nextHistory);
    if (!promptOverride) setChatInput("");
    setChatError(null);
    setChatLoading(true);

    try {
      // Keep the UI transcript while bounding the request to complete recent turns.
      const payloadMessages: AgentChatMessage[] = nextHistory.slice(-29).map((m) => ({
        role: m.role,
        content: m.content.slice(0, 8000),
      }));
      const res = await aiAPI.chat({
        messages: payloadMessages,
        ...getOverrides(),
        ...(activeViewSlug ? { active_view_slug: activeViewSlug } : {}),
      });
      const assistantMsg: ChatMessageItem = {
        id: makeId("assistant"),
        role: "assistant",
        content: res.reply,
        provider: res.provider,
        model: res.model,
        tool_traces: res.tool_traces,
        proposed_actions: res.proposed_actions,
        warnings: res.warnings,
      };
      setChatMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      setChatError(toErrorState(err, "Could not reach the AI Agent"));
    } finally {
      setChatLoading(false);
      triggerResolvedPulse();
    }
  };

  const handleApplyAction = async (
    messageId: string,
    action: AgentProposedAction,
  ) => {
    setApplyingActionId(action.id);
    try {
      const res = await aiAPI.applyAction(action.action_type, action.payload);
      setChatMessages((prev) =>
        prev.map((m) =>
          m.id === messageId
            ? {
                ...m,
                appliedActions: {
                  ...(m.appliedActions ?? {}),
                  [action.id]: res,
                },
              }
            : m,
        ),
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["views"] }),
        queryClient.invalidateQueries({ queryKey: ["view-render"] }),
        queryClient.invalidateQueries({ queryKey: ["budgets"] }),
        queryClient.invalidateQueries({ queryKey: ["budget-comparison"] }),
        queryClient.invalidateQueries({ queryKey: ["savings-goals"] }),
        queryClient.invalidateQueries({ queryKey: ["plans"] }),
        queryClient.invalidateQueries({ queryKey: ["calendar-events"] }),
        queryClient.invalidateQueries({ queryKey: ["gantt-tasks"] }),
        queryClient.invalidateQueries({ queryKey: ["dashboard-bundle"] }),
      ]);
      toast.success(`Applied "${res.title}"`);
    } catch (err) {
      const msg =
        err instanceof APIError ? err.detail || err.message : "Action failed";
      toast.error("Could not apply proposed action", msg);
    } finally {
      setApplyingActionId(null);
    }
  };

  const handleDismissProposedAction = (messageId: string, actionId: string) => {
    setChatMessages((prev) =>
      prev.map((m) =>
        m.id === messageId
          ? {
              ...m,
              dismissedActionIds: [...(m.dismissedActionIds ?? []), actionId],
            }
          : m,
      ),
    );
  };

  const handleAnalyze = async (auto = false) => {
    if (analyzing) return;
    const q = auto ? undefined : insightQuestion.trim() || undefined;
    setAnalyzing(true);
    setInsightsError(null);
    try {
      const results = await aiAPI.analyze(q, getOverrides());
      setRecommendations((prev) => {
        const ids = new Set(results.map((r) => r.id));
        return [...results, ...prev.filter((r) => !ids.has(r.id))];
      });
      if (!auto) setInsightQuestion("");
      await queryClient.invalidateQueries({ queryKey: ["ai-history"] });
    } catch (err) {
      const parsed = toErrorState(err, "Please try again later");
      setInsightsError(parsed);
      toast.error("Failed to analyze", parsed.message);
    } finally {
      setAnalyzing(false);
      triggerResolvedPulse();
    }
  };

  const handleAcceptRecommendation = async (id: string) => {
    try {
      await aiAPI.accept(id);
      setRecommendations((prev) =>
        prev.map((r) => (r.id === id ? { ...r, accepted: true } : r)),
      );
      queryClient.setQueryData<AIRecommendation[]>(["ai-history"], (old) =>
        old ? old.map((r) => (r.id === id ? { ...r, accepted: true } : r)) : old,
      );
      toast.success("Recommendation accepted");
    } catch {
      toast.error("Failed to accept recommendation");
    }
  };

  const handleDismissRecommendation = async (id: string) => {
    try {
      await aiAPI.dismiss(id);
      setRecommendations((prev) => prev.filter((r) => r.id !== id));
      queryClient.setQueryData<AIRecommendation[]>(["ai-history"], (old) =>
        old ? old.filter((r) => r.id !== id) : old,
      );
      await queryClient.invalidateQueries({ queryKey: ["ai-history"] });
      toast.success("Recommendation dismissed");
    } catch {
      toast.error("Failed to dismiss recommendation");
    }
  };

  const handleRunForecast = async () => {
    if (forecastLoading) return;
    setForecastLoading(true);
    setForecastError(null);
    try {
      const data = await aiAPI.forecast(forecastMonths, getOverrides());
      setForecastResult(data);
    } catch (err) {
      const parsed = toErrorState(err, "Failed to generate forecast");
      setForecastError(parsed);
      toast.error("Forecast failed", parsed.message);
    } finally {
      setForecastLoading(false);
      triggerResolvedPulse();
    }
  };

  const actionTypeConfig: Record<
    string,
    { color: string; label: string }
  > = {
    reduce: { color: "var(--bad)", label: "Reduce" },
    increase: { color: "var(--ok)", label: "Increase" },
    reallocate: { color: "var(--accent)", label: "Reallocate" },
    alert: { color: "var(--warn)", label: "Alert" },
  };

  const monthlyNetRunRate = forecastResult
    ? (forecastResult.projected_income - forecastResult.projected_expenses) /
      Math.max(forecastResult.months_ahead, 1)
    : 0;

  return (
    <AnimatePresence>
      {aiPanelOpen && (
        <MotionConfig reducedMotion="user">
          <motion.div
            className="lg:hidden fixed inset-0 bg-black/50 backdrop-blur-sm z-[49]"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={toggleAIPanel}
          />
          <motion.aside
            variants={slideInRight}
            initial="hidden"
            animate="visible"
            exit="exit"
            aria-label="AI Agent workspace drawer"
            className="fixed right-0 top-0 h-screen w-full sm:w-[440px] border-l shadow-2xl z-50 flex flex-col font-sans"
            style={{
              background: "var(--pane)",
              borderColor: "var(--pane-edge)",
            }}
          >
            {/* Header */}
            <div
              className="flex items-center justify-between gap-2 px-4 py-3 border-b"
              style={{ borderColor: "var(--pane-edge)" }}
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <AIOrb state={orbState} size={24} />
                <span
                  className="text-sm font-semibold tracking-tight shrink-0"
                  style={{ color: "var(--fg)" }}
                >
                  AI Agent
                </span>
                <button
                  type="button"
                  onClick={() => setSelectorOpen((v) => !v)}
                  aria-expanded={selectorOpen}
                  title="Switch AI provider or model"
                  className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors hover:bg-[var(--pane-2)] min-w-0 max-w-[205px]"
                  style={{
                    borderColor: selectorOpen
                      ? "var(--accent)"
                      : "var(--pane-edge)",
                    background: selectorOpen
                      ? "var(--accent-soft)"
                      : "var(--pane-2)",
                    color: selectorOpen ? "var(--accent)" : "var(--fg-2)",
                  }}
                >
                  <span className="truncate">
                    {providerMeta.shortLabel} · {displayModel}
                  </span>
                  <ChevronDown
                    size={12}
                    className={cn(
                      "shrink-0 transition-transform",
                      selectorOpen && "rotate-180",
                    )}
                  />
                </button>
              </div>

              <div className="flex items-center gap-1 shrink-0">
                {activeTab === "agent" && chatMessages.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setChatMessages([]);
                      setChatError(null);
                    }}
                    className="p-1.5 rounded-xl transition-colors hover:bg-[var(--pane-2)]"
                    style={{ color: "var(--dim)" }}
                    title="Clear conversation"
                    aria-label="Clear conversation"
                  >
                    <Trash2 size={15} />
                  </button>
                )}
                <button
                  type="button"
                  onClick={toggleAIPanel}
                  className="p-1.5 rounded-xl transition-colors hover:bg-[var(--pane-2)]"
                  style={{ color: "var(--dim)" }}
                  aria-label="Close AI Agent"
                >
                  <X size={16} />
                </button>
              </div>
            </div>

            {/* Expandable Universal Provider / Model Selector */}
            {selectorOpen && (
              <div
                className="px-4 py-3 border-b"
                style={{
                  borderColor: "var(--pane-edge)",
                  background: "var(--void)",
                }}
              >
                <AIModelSelector
                  compact
                  allowSaveDefault
                  provider={activeProvider}
                  model={activeModel}
                  baseUrl={activeBaseUrl}
                  onChange={(next) => setSessionOverride(next)}
                  onNavigateSettings={toggleAIPanel}
                />
              </div>
            )}

            {/* Segmented Tab Bar */}
            <div
              className="px-4 py-2.5 border-b"
              style={{ borderColor: "var(--pane-edge)" }}
            >
              <div
                role="tablist"
                aria-label="AI Agent views"
                className="grid grid-cols-3 gap-1 rounded-xl border p-1"
                style={{
                  background: "var(--pane-2)",
                  borderColor: "var(--pane-edge)",
                }}
              >
                {(
                  [
                    { id: "agent", label: "Agent", icon: MessageSquare },
                    { id: "insights", label: "Insights", icon: Lightbulb },
                    { id: "forecast", label: "Forecast", icon: TrendingUp },
                  ] as const
                ).map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      onClick={() => setActiveTab(tab.id)}
                      className={cn(
                        "inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-all",
                        isActive ? "shadow-sm" : "hover:text-[var(--fg)]",
                      )}
                      style={{
                        background: isActive ? "var(--pane)" : "transparent",
                        color: isActive ? "var(--fg)" : "var(--dim)",
                      }}
                    >
                      <Icon size={13} />
                      <span>{tab.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Tab 1: Agent Chat */}
            {activeTab === "agent" && (
              <>
                <ScrollArea className="flex-1 min-h-0">
                  <div className="p-4 space-y-4">
                    {chatMessages.length === 0 && !chatLoading && (
                      <div className="py-6 space-y-5">
                        <div className="space-y-1.5 text-center px-2">
                          <div
                            className="inline-flex h-10 w-10 items-center justify-center rounded-2xl mx-auto"
                            style={{
                              background: "var(--accent-soft)",
                              color: "var(--accent)",
                            }}
                          >
                            <Sparkles size={18} />
                          </div>
                          <h3
                            className="text-sm font-semibold"
                            style={{ color: "var(--fg)" }}
                          >
                            Financial Agent Workspace
                          </h3>
                          <p
                            className="text-xs leading-relaxed max-w-[300px] mx-auto"
                            style={{ color: "var(--dim)" }}
                          >
                            Ask about your cashflow, spot unusual spending, or
                            draft Money Views, budgets, goals, and plans for
                            approval.
                          </p>
                          {activeViewSlug && (
                            <p
                              className="text-[11px] font-medium pt-0.5"
                              style={{ color: "var(--accent)" }}
                            >
                              Context linked: /views/{activeViewSlug}
                            </p>
                          )}
                        </div>

                        <div className="grid grid-cols-1 gap-2">
                          {STARTER_CHIPS.map((chip) => (
                            <button
                              key={chip}
                              type="button"
                              onClick={() => void handleSendChat(chip)}
                              className="rounded-xl border px-3.5 py-2.5 text-left text-xs font-medium transition-colors hover:border-[var(--accent)] hover:bg-[var(--pane-2)]"
                              style={{
                                borderColor: "var(--pane-edge)",
                                background: "var(--pane-2)",
                                color: "var(--fg-2)",
                              }}
                            >
                              {chip}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {chatMessages.map((msg) => {
                      if (msg.role === "user") {
                        return (
                          <div key={msg.id} className="flex justify-end">
                            <div
                              className="max-w-[85%] rounded-2xl rounded-br-sm px-3.5 py-2.5 text-[13px] leading-relaxed"
                              style={{
                                background: "var(--accent)",
                                color: "var(--primary-foreground)",
                              }}
                            >
                              {msg.content}
                            </div>
                          </div>
                        );
                      }

                      const visibleActions = (msg.proposed_actions ?? []).filter(
                        (a) => !(msg.dismissedActionIds ?? []).includes(a.id),
                      );
                      const traces = msg.tool_traces ?? [];
                      const tracesExpanded = Boolean(expandedTraces[msg.id]);
                      const msgProviderMeta = getProviderMeta(msg.provider);

                      return (
                        <div key={msg.id} className="space-y-2.5">
                          <div
                            className="rounded-2xl border p-3.5 space-y-3"
                            style={{
                              background: "var(--pane-2)",
                              borderColor: "var(--pane-edge)",
                              color: "var(--fg-2)",
                            }}
                          >
                            <FormattedReply content={msg.content} />

                            {msg.warnings && msg.warnings.length > 0 && (
                              <div
                                className="rounded-xl border px-3 py-2 text-xs space-y-1"
                                style={{
                                  borderColor:
                                    "color-mix(in oklab, var(--warn) 35%, transparent)",
                                  background:
                                    "color-mix(in oklab, var(--warn) 12%, transparent)",
                                  color: "var(--warn)",
                                }}
                              >
                                {msg.warnings.map((w, idx) => (
                                  <p key={idx}>{w}</p>
                                ))}
                              </div>
                            )}

                            {/* Footer: model badge + expandable tool traces */}
                            <div
                              className="pt-2 border-t flex flex-wrap items-center justify-between gap-2 text-[11px]"
                              style={{
                                borderColor: "var(--pane-edge)",
                                color: "var(--dim)",
                              }}
                            >
                              <span>
                                {msgProviderMeta.shortLabel}
                                {msg.model ? ` · ${msg.model}` : ""}
                              </span>
                              {traces.length > 0 && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedTraces((prev) => ({
                                      ...prev,
                                      [msg.id]: !prev[msg.id],
                                    }))
                                  }
                                  className="inline-flex items-center gap-1 rounded-lg px-2 py-0.5 font-medium transition-colors hover:bg-[var(--pane)]"
                                  style={{ color: "var(--fg-2)" }}
                                >
                                  <Wrench size={11} />
                                  <span>Tools used ({traces.length})</span>
                                  <ChevronDown
                                    size={11}
                                    className={cn(
                                      "transition-transform",
                                      tracesExpanded && "rotate-180",
                                    )}
                                  />
                                </button>
                              )}
                            </div>

                            {tracesExpanded && traces.length > 0 && (
                              <div
                                className="rounded-xl border p-2.5 space-y-1.5 text-[11px]"
                                style={{
                                  borderColor: "var(--pane-edge)",
                                  background: "var(--pane)",
                                }}
                              >
                                {traces.map((trace, tIdx) => (
                                  <div
                                    key={`${trace.tool}-${tIdx}`}
                                    className="space-y-0.5"
                                  >
                                    <div
                                      className="font-mono font-medium"
                                      style={{ color: "var(--accent)" }}
                                    >
                                      {trace.tool}
                                    </div>
                                    <div style={{ color: "var(--dim)" }}>
                                      {trace.summary}
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>

                          {/* Proposed Action Cards */}
                          {visibleActions.map((action) => {
                            const meta =
                              ACTION_META[action.action_type] ??
                              ACTION_META.create_plan;
                            const ActionIcon = meta.icon;
                            const applied = msg.appliedActions?.[action.id];

                            return (
                              <div
                                key={action.id}
                                className="rounded-2xl border p-3.5 space-y-2.5"
                                style={{
                                  background: "var(--pane)",
                                  borderColor: applied
                                    ? "color-mix(in oklab, var(--ok) 40%, transparent)"
                                    : "var(--pane-edge)",
                                }}
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <div className="flex items-start gap-2.5 min-w-0">
                                    <span
                                      className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg mt-0.5"
                                      style={{
                                        background: "var(--accent-soft)",
                                        color: "var(--accent)",
                                      }}
                                    >
                                      <ActionIcon size={14} />
                                    </span>
                                    <div className="min-w-0 space-y-0.5">
                                      <div className="flex flex-wrap items-center gap-1.5">
                                        <span
                                          className="text-xs font-semibold truncate"
                                          style={{ color: "var(--fg)" }}
                                        >
                                          {action.title}
                                        </span>
                                        <Badge variant="neutral">
                                          {meta.label}
                                        </Badge>
                                      </div>
                                      <p
                                        className="text-xs leading-relaxed"
                                        style={{ color: "var(--dim)" }}
                                      >
                                        {action.summary}
                                      </p>
                                    </div>
                                  </div>
                                </div>

                                <div className="flex flex-wrap items-center justify-end gap-2">
                                  {applied ? (
                                    <>
                                      <Badge variant="success" className="gap-1">
                                        <Check size={11} />
                                        Applied
                                      </Badge>
                                      <Link
                                        href={applied.link}
                                        onClick={toggleAIPanel}
                                        className="inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-xs font-medium transition-colors"
                                        style={{
                                          background: "var(--accent-soft)",
                                          color: "var(--accent)",
                                        }}
                                      >
                                        <span>Open</span>
                                        <ArrowRight size={12} />
                                      </Link>
                                    </>
                                  ) : (
                                    <>
                                      <Button
                                        type="button"
                                        size="sm"
                                        variant="ghost"
                                        onClick={() =>
                                          handleDismissProposedAction(
                                            msg.id,
                                            action.id,
                                          )
                                        }
                                        disabled={applyingActionId === action.id}
                                        className="rounded-xl h-7 px-2.5 text-xs"
                                      >
                                        Dismiss
                                      </Button>
                                      <Button
                                        type="button"
                                        size="sm"
                                        loading={applyingActionId === action.id}
                                        onClick={() =>
                                          void handleApplyAction(msg.id, action)
                                        }
                                        icon={<Check size={12} />}
                                        className="rounded-xl h-7 px-3 text-xs"
                                      >
                                        Approve &amp; Apply
                                      </Button>
                                    </>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      );
                    })}

                    {chatLoading && (
                      <div
                        className="rounded-2xl border p-4 space-y-2.5"
                        style={{
                          background: "var(--pane-2)",
                          borderColor: "var(--pane-edge)",
                        }}
                      >
                        <div className="flex items-center gap-2.5">
                          <AIOrb state="thinking" size={20} />
                          <span
                            className="text-xs font-medium"
                            style={{ color: "var(--dim)" }}
                            aria-live="polite"
                          >
                            Thinking with {providerMeta.shortLabel}…
                          </span>
                        </div>
                        <div className="aegis-shimmer h-10" />
                      </div>
                    )}

                    {chatError && (
                      <InlineAIErrorBanner
                        error={chatError}
                        onOpenSettings={toggleAIPanel}
                        onOpenSelector={() => setSelectorOpen(true)}
                        onResetModel={
                          chatError.isModelError || sessionOverride !== null
                            ? () => {
                                setSessionOverride(null);
                                setChatError(null);
                              }
                            : undefined
                        }
                      />
                    )}
                    <div ref={chatEndRef} />
                  </div>
                </ScrollArea>

                {/* Chat Composer */}
                <div
                  className="p-3 border-t space-y-2"
                  style={{
                    borderColor: "var(--pane-edge)",
                    background: "var(--pane)",
                  }}
                >
                  <div className="flex items-end gap-2">
                    <textarea
                      value={chatInput}
                      onChange={(e) => setChatInput(e.target.value)}
                      onFocus={() => setComposerFocused(true)}
                      onBlur={() => setComposerFocused(false)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          void handleSendChat();
                        }
                      }}
                      rows={2}
                      placeholder="Ask about spending, cashflow, or build a view…"
                      disabled={chatLoading}
                      className="flex-1 min-h-[44px] max-h-[104px] resize-none rounded-xl border px-3 py-2 text-xs leading-relaxed outline-none transition-colors"
                      style={{
                        borderColor: "var(--pane-edge)",
                        background: "var(--pane-2)",
                        color: "var(--fg)",
                      }}
                    />
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => void handleSendChat()}
                      disabled={chatLoading || !chatInput.trim()}
                      className="rounded-xl h-10 px-3 shrink-0"
                      icon={<CornerDownLeft size={13} />}
                    >
                      Send
                    </Button>
                  </div>
                </div>
              </>
            )}

            {/* Tab 2: Insights */}
            {activeTab === "insights" && (
              <ScrollArea className="flex-1 min-h-0">
                <div className="p-4 space-y-4">
                  <div
                    className="rounded-2xl border p-3.5 space-y-2.5"
                    style={{
                      background: "var(--pane-2)",
                      borderColor: "var(--pane-edge)",
                    }}
                  >
                    <Input
                      aria-label="Focus question for AI insights"
                      value={insightQuestion}
                      onChange={(e) => setInsightQuestion(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void handleAnalyze(false);
                        }
                      }}
                      placeholder="Optional focus, e.g. dining spend or recurring bills"
                      className="rounded-xl bg-[var(--pane)] text-xs"
                      disabled={analyzing}
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => void handleAnalyze(true)}
                        loading={analyzing}
                        className="rounded-xl text-xs"
                        icon={<Sparkles size={13} />}
                      >
                        Auto-Analyze
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => void handleAnalyze(false)}
                        disabled={analyzing || !insightQuestion.trim()}
                        className="rounded-xl text-xs"
                      >
                        Ask Insights
                      </Button>
                    </div>
                  </div>

                  {insightsError && (
                    <InlineAIErrorBanner
                      error={insightsError}
                      onOpenSettings={toggleAIPanel}
                      onOpenSelector={() => setSelectorOpen(true)}
                      onResetModel={
                        insightsError.isModelError || sessionOverride !== null
                          ? () => {
                              setSessionOverride(null);
                              setInsightsError(null);
                            }
                          : undefined
                      }
                    />
                  )}

                  {(analyzing || historyLoading) &&
                    recommendations.length === 0 && (
                      <div className="space-y-3">
                        <div className="aegis-shimmer" />
                        <div className="aegis-shimmer" />
                      </div>
                    )}

                  {recommendations.length > 0 ? (
                    <div className="space-y-3">
                      {recommendations.map((rec, i) => {
                        const cfg =
                          actionTypeConfig[rec.action_type] ??
                          actionTypeConfig.alert;
                        return (
                          <div
                            key={rec.id}
                            className="rounded-2xl border p-4 space-y-2.5"
                            style={{
                              background: "var(--pane-2)",
                              borderColor: "var(--pane-edge)",
                              borderLeftWidth: "3px",
                              borderLeftColor: cfg.color,
                            }}
                          >
                            <div className="flex items-center justify-between gap-2 text-[11px] font-medium">
                              <span style={{ color: cfg.color }}>
                                {String(i + 1).padStart(2, "0")} · {cfg.label}
                              </span>
                              <span
                                className="tabular-nums"
                                style={{ color: "var(--dim)" }}
                              >
                                {Math.round(rec.confidence * 100)}% confidence
                              </span>
                            </div>
                            <p
                              className="text-xs leading-relaxed"
                              style={{ color: "var(--fg)" }}
                            >
                              {rec.recommendation}
                            </p>
                            <div className="flex items-center justify-between gap-2 pt-1">
                              <span
                                className="text-[11px] capitalize"
                                style={{ color: "var(--dim)" }}
                              >
                                {rec.category}
                              </span>
                              {!rec.accepted ? (
                                <div className="flex items-center gap-1.5">
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    onClick={() =>
                                      void handleAcceptRecommendation(rec.id)
                                    }
                                    className="h-7 px-2.5 rounded-xl gap-1 text-xs"
                                    style={{ color: "var(--ok)" }}
                                  >
                                    <Check size={12} /> Accept
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    onClick={() =>
                                      void handleDismissRecommendation(rec.id)
                                    }
                                    className="h-7 px-2.5 rounded-xl gap-1 text-xs"
                                    style={{ color: "var(--dim)" }}
                                  >
                                    <XCircle size={12} /> Dismiss
                                  </Button>
                                </div>
                              ) : (
                                <Badge variant="success">Accepted</Badge>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    !analyzing &&
                    !historyLoading && (
                      <div className="text-center py-10 px-4 space-y-2">
                        <p
                          className="text-xs font-medium"
                          style={{ color: "var(--fg-2)" }}
                        >
                          No insights generated yet
                        </p>
                        <p
                          className="text-xs leading-relaxed max-w-[260px] mx-auto"
                          style={{ color: "var(--dim)" }}
                        >
                          Run Auto-Analyze or ask a focus question to surface
                          recommendations from your last 90 days.
                        </p>
                      </div>
                    )
                  )}
                </div>
              </ScrollArea>
            )}

            {/* Tab 3: Forecast */}
            {activeTab === "forecast" && (
              <ScrollArea className="flex-1 min-h-0">
                <div className="p-4 space-y-4">
                  <div
                    className="rounded-2xl border p-3.5 space-y-3"
                    style={{
                      background: "var(--pane-2)",
                      borderColor: "var(--pane-edge)",
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className="text-xs font-medium"
                        style={{ color: "var(--fg-2)" }}
                      >
                        Projection horizon
                      </span>
                      <div className="inline-flex rounded-xl border p-0.5 gap-0.5" style={{ borderColor: "var(--pane-edge)", background: "var(--pane)" }}>
                        {([3, 6, 12] as const).map((m) => {
                          const active = forecastMonths === m;
                          return (
                            <button
                              key={m}
                              type="button"
                              onClick={() => setForecastMonths(m)}
                              className="rounded-lg px-2.5 py-1 text-xs font-medium transition-colors tabular-nums"
                              style={{
                                background: active
                                  ? "var(--accent)"
                                  : "transparent",
                                color: active
                                  ? "var(--primary-foreground)"
                                  : "var(--dim)",
                              }}
                            >
                              {m} months
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <Button
                      type="button"
                      size="sm"
                      onClick={() => void handleRunForecast()}
                      loading={forecastLoading}
                      icon={<TrendingUp size={13} />}
                      className="w-full rounded-xl text-xs"
                    >
                      Run Forecast
                    </Button>
                  </div>

                  {forecastError && (
                    <InlineAIErrorBanner
                      error={forecastError}
                      onOpenSettings={toggleAIPanel}
                      onOpenSelector={() => setSelectorOpen(true)}
                      onResetModel={
                        forecastError.isModelError || sessionOverride !== null
                          ? () => {
                              setSessionOverride(null);
                              setForecastError(null);
                            }
                          : undefined
                      }
                    />
                  )}

                  {forecastLoading && !forecastResult && (
                    <div className="space-y-3">
                      <div className="aegis-shimmer" />
                      <div className="aegis-shimmer" />
                    </div>
                  )}

                  {forecastResult ? (
                    <div className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <Badge variant="warning" className="tabular-nums">
                          Forecast · {forecastResult.months_ahead}m
                        </Badge>
                        <span
                          className="text-[11px]"
                          style={{ color: "var(--dim)" }}
                        >
                          {
                            getProviderMeta(
                              forecastResult.provider ?? activeProvider,
                            ).shortLabel
                          }{" "}
                          · {forecastResult.model ?? displayModel}
                        </span>
                      </div>

                      <div className="grid grid-cols-1 gap-2.5">
                        <div
                          className="rounded-2xl border p-3.5"
                          style={{
                            background: "var(--pane-2)",
                            borderColor: "var(--pane-edge)",
                          }}
                        >
                          <div
                            className="text-[11px]"
                            style={{ color: "var(--dim)" }}
                          >
                            Projected Balance
                          </div>
                          <div
                            className="text-xl font-semibold tabular-nums mt-0.5"
                            style={{ color: "var(--fg)" }}
                          >
                            {formatCurrency(forecastResult.projected_balance)}
                          </div>
                        </div>

                        <div className="grid grid-cols-2 gap-2.5">
                          <div
                            className="rounded-2xl border p-3"
                            style={{
                              background: "var(--pane-2)",
                              borderColor: "var(--pane-edge)",
                            }}
                          >
                            <div
                              className="text-[11px]"
                              style={{ color: "var(--dim)" }}
                            >
                              Projected Income
                            </div>
                            <div
                              className="text-sm font-semibold tabular-nums mt-0.5"
                              style={{ color: "var(--ok)" }}
                            >
                              {formatCurrency(forecastResult.projected_income)}
                            </div>
                          </div>

                          <div
                            className="rounded-2xl border p-3"
                            style={{
                              background: "var(--pane-2)",
                              borderColor: "var(--pane-edge)",
                            }}
                          >
                            <div
                              className="text-[11px]"
                              style={{ color: "var(--dim)" }}
                            >
                              Projected Expenses
                            </div>
                            <div
                              className="text-sm font-semibold tabular-nums mt-0.5"
                              style={{ color: "var(--bad)" }}
                            >
                              {formatCurrency(forecastResult.projected_expenses)}
                            </div>
                          </div>
                        </div>

                        <div
                          className="rounded-2xl border p-3.5 flex items-center justify-between gap-2"
                          style={{
                            background: "var(--pane)",
                            borderColor: "var(--pane-edge)",
                          }}
                        >
                          <div>
                            <div
                              className="text-xs font-medium"
                              style={{ color: "var(--fg-2)" }}
                            >
                              Monthly Net Run Rate
                            </div>
                            <div
                              className="text-[11px]"
                              style={{ color: "var(--dim)" }}
                            >
                              Projected average per month
                            </div>
                          </div>
                          <span
                            className="text-sm font-semibold tabular-nums"
                            style={{
                              color:
                                monthlyNetRunRate >= 0
                                  ? "var(--ok)"
                                  : "var(--bad)",
                            }}
                          >
                            {monthlyNetRunRate >= 0 ? "+" : ""}
                            {formatCurrency(monthlyNetRunRate)} / mo
                          </span>
                        </div>
                      </div>

                      {forecastResult.insights.length > 0 && (
                        <div
                          className="rounded-2xl border p-3.5 space-y-2"
                          style={{
                            background: "var(--pane-2)",
                            borderColor: "var(--pane-edge)",
                          }}
                        >
                          <div
                            className="text-xs font-semibold"
                            style={{ color: "var(--fg)" }}
                          >
                            Forecast Assumptions &amp; Takeaways
                          </div>
                          <ul
                            className="space-y-1.5 pl-4 list-disc text-xs leading-relaxed"
                            style={{ color: "var(--fg-2)" }}
                          >
                            {forecastResult.insights.map((item, idx) => (
                              <li key={idx} className="tabular-nums">
                                {item}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ) : (
                    !forecastLoading && (
                      <div className="text-center py-10 px-4 space-y-2">
                        <p
                          className="text-xs font-medium"
                          style={{ color: "var(--fg-2)" }}
                        >
                          Ready to project cashflow
                        </p>
                        <p
                          className="text-xs leading-relaxed max-w-[260px] mx-auto"
                          style={{ color: "var(--dim)" }}
                        >
                          Choose a 3, 6, or 12 month horizon and run a forecast
                          based on your recorded activity and plans.
                        </p>
                      </div>
                    )
                  )}
                </div>
              </ScrollArea>
            )}
          </motion.aside>
        </MotionConfig>
      )}
    </AnimatePresence>
  );
}
