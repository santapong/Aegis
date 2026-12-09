"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronDown,
  Code2,
  Eye,
  RefreshCw,
  Settings2,
  Sparkles,
  Undo2,
  Wand2,
  XCircle,
} from "lucide-react";
import { APIError, aiAPI, capabilitiesAPI, viewsAPI } from "@/lib/api";
import { useAppStore } from "@/stores/app-store";
import { useToast } from "@/hooks/use-toast";
import {
  AIModelSelector,
  getProviderMeta,
} from "@/components/ai/ai-model-selector";
import { WidgetCard } from "@/components/views/WidgetCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type {
  MoneyViewConfig,
  MoneyViewResponse,
  MoneyViewValidateResponse,
  RenderedViewResponse,
} from "@/types/money-view";

const EXAMPLE_PROMPTS = [
  "50/30/20 buckets in THB + 6-month forecast",
  "Debt & emergency savings runway",
  "Monthly category breakdown with recent high-spend transactions",
  "Trip budget tracker + burn rate KPI",
];

const SPAN_CLASS: Record<number, string> = {
  4: "lg:col-span-4",
  6: "lg:col-span-6",
  8: "lg:col-span-8",
  12: "lg:col-span-12",
};

interface DraftSnapshot {
  config: MoneyViewConfig;
  yaml: string;
  title: string;
  description: string;
  slug: string;
  validation: MoneyViewValidateResponse | null;
  generatedBy: { provider: string; model: string } | null;
}

function toSlug(input: string): string {
  const cleaned = input
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
  return cleaned || `ai-view-${Date.now().toString(36).slice(-4)}`;
}

interface AIViewBuilderModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (view: MoneyViewResponse) => void;
}

export function AIViewBuilderModal({
  open,
  onClose,
  onCreated,
}: AIViewBuilderModalProps) {
  const { toast } = useToast();
  const settings = useAppStore((s) => s.settings);

  const [prompt, setPrompt] = useState("");
  const [refinePrompt, setRefinePrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [refining, setRefining] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
    enabled: open,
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
    enabled: open,
  });

  const providerMeta = getProviderMeta(activeProvider);
  const displayModel =
    activeModel || aiModels?.current || aiModels?.default || "default";

  useEffect(() => {
    if (
      open &&
      aiModels &&
      aiModels.configured === false &&
      !providerMeta.keyOptional
    ) {
      setSelectorOpen(true);
    }
  }, [open, aiModels, providerMeta.keyOptional]);

  const [generatedConfig, setGeneratedConfig] =
    useState<MoneyViewConfig | null>(null);
  const [yamlPreview, setYamlPreview] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [slug, setSlug] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [validation, setValidation] =
    useState<MoneyViewValidateResponse | null>(null);
  const [generatedBy, setGeneratedBy] = useState<{
    provider: string;
    model: string;
  } | null>(null);
  const [draftHistory, setDraftHistory] = useState<DraftSnapshot[]>([]);

  const [previewTab, setPreviewTab] = useState<"yaml" | "preview">("yaml");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewData, setPreviewData] = useState<RenderedViewResponse | null>(
    null,
  );

  const resetGenerated = () => {
    setGeneratedConfig(null);
    setYamlPreview("");
    setTitle("");
    setDescription("");
    setSlug("");
    setIsDefault(false);
    setValidation(null);
    setGeneratedBy(null);
    setDraftHistory([]);
    setRefinePrompt("");
    setPreviewTab("yaml");
    setPreviewData(null);
    setPreviewError(null);
    setErrorMsg(null);
  };

  const handleClose = () => {
    setErrorMsg(null);
    onClose();
  };

  const runLivePreview = async (
    yamlSource: string,
    viewTitle: string,
    viewDescription: string,
  ) => {
    if (!yamlSource.trim()) return;
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const rendered = await viewsAPI.preview({
        title: viewTitle.trim() || undefined,
        description: viewDescription.trim() || undefined,
        raw: yamlSource,
        format: "yaml",
      });
      setPreviewData(rendered);
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not render live preview";
      setPreviewError(msg);
      setPreviewData(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  const validateAndApplyDraft = async (
    result: {
      title: string;
      description?: string | null;
      config: MoneyViewConfig;
      yaml: string;
      provider?: string | null;
      model?: string | null;
    },
    preserveSlug: boolean,
  ) => {
    setGeneratedConfig(result.config);
    setYamlPreview(result.yaml);
    setTitle(result.title);
    const nextDesc = result.description ?? "";
    setDescription(nextDesc);
    const nextSlug = preserveSlug && slug ? slug : toSlug(result.title);
    setSlug(nextSlug);
    setGeneratedBy({
      provider: result.provider || activeProvider,
      model: result.model || displayModel,
    });

    try {
      const val = await viewsAPI.validate({
        raw: result.yaml,
        format: "yaml",
      });
      setValidation(val);
    } catch {
      setValidation({
        valid: true,
        config: result.config,
        yaml: result.yaml,
        errors: [],
      });
    }

    if (previewTab === "preview") {
      await runLivePreview(result.yaml, result.title, nextDesc);
    } else {
      setPreviewData(null);
      setPreviewError(null);
    }
  };

  const pushSnapshot = () => {
    if (!generatedConfig) return;
    setDraftHistory((prev) => [
      ...prev,
      {
        config: generatedConfig,
        yaml: yamlPreview,
        title,
        description,
        slug,
        validation,
        generatedBy,
      },
    ]);
  };

  const handleGenerate = async (promptOverride?: string) => {
    const text = (promptOverride ?? prompt).trim();
    if (!text) return;
    if (promptOverride) setPrompt(promptOverride);

    setGenerating(true);
    setErrorMsg(null);
    try {
      if (generatedConfig) {
        pushSnapshot();
      }
      const result = await aiAPI.generateView({
        prompt: text,
        provider: activeProvider || undefined,
        model: activeModel || undefined,
        base_url: activeBaseUrl || undefined,
      });
      await validateAndApplyDraft(result, false);
      toast.success("Generated view draft");
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not generate view";
      setErrorMsg(msg);
      toast.error("AI generation failed", msg);
    } finally {
      setGenerating(false);
    }
  };

  const handleRefine = async () => {
    const text = refinePrompt.trim();
    if (!text || !generatedConfig) return;

    setRefining(true);
    setErrorMsg(null);
    try {
      pushSnapshot();
      const result = await aiAPI.generateView({
        prompt: text,
        current_config: generatedConfig as unknown as Record<string, unknown>,
        current_title: title.trim() || undefined,
        provider: activeProvider || undefined,
        model: activeModel || undefined,
        base_url: activeBaseUrl || undefined,
      });
      await validateAndApplyDraft(result, true);
      setRefinePrompt("");
      toast.success("Updated view draft");
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not refine view";
      setErrorMsg(msg);
      toast.error("Refinement failed", msg);
    } finally {
      setRefining(false);
    }
  };

  const handleUndoRevision = async () => {
    if (draftHistory.length === 0) return;
    const prev = draftHistory[draftHistory.length - 1];
    setDraftHistory((stack) => stack.slice(0, -1));
    setGeneratedConfig(prev.config);
    setYamlPreview(prev.yaml);
    setTitle(prev.title);
    setDescription(prev.description);
    setSlug(prev.slug);
    setValidation(prev.validation);
    setGeneratedBy(prev.generatedBy);
    setErrorMsg(null);
    if (previewTab === "preview") {
      await runLivePreview(prev.yaml, prev.title, prev.description);
    } else {
      setPreviewData(null);
      setPreviewError(null);
    }
    toast.info("Restored previous draft revision");
  };

  const handlePreviewTabChange = (mode: "yaml" | "preview") => {
    setPreviewTab(mode);
    if (mode === "preview") {
      void runLivePreview(yamlPreview, title, description);
    }
  };

  const handleSaveAndOpen = async () => {
    const cleanSlug = slug.trim().toLowerCase();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      setErrorMsg("Please provide a view title.");
      return;
    }
    if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(cleanSlug)) {
      setErrorMsg(
        "Slug must start with a lowercase letter or digit and use only a-z, 0-9, - or _.",
      );
      return;
    }

    setSaving(true);
    setErrorMsg(null);
    try {
      const saved = await viewsAPI.importView({
        slug: cleanSlug,
        title: cleanTitle,
        description: description.trim() || undefined,
        is_default: isDefault,
        raw: yamlPreview,
        format: "yaml",
      });
      toast.success(`Saved "${saved.title}"`);
      resetGenerated();
      setPrompt("");
      onCreated(saved);
      onClose();
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not save generated view";
      setErrorMsg(msg);
      toast.error("Save failed", msg);
    } finally {
      setSaving(false);
    }
  };

  const busy = generating || refining || saving;

  return (
    <Modal open={open} onClose={handleClose} title="Build View with AI" size="lg">
      <ModalBody className="space-y-4 max-h-[76vh] overflow-y-auto">
        {/* Compact Expandable Model / Provider Selector */}
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              className="text-xs font-medium"
              style={{ color: "var(--fg-2)" }}
            >
              AI Engine
            </span>
            <button
              type="button"
              onClick={() => setSelectorOpen((v) => !v)}
              aria-expanded={selectorOpen}
              className="inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors hover:bg-[var(--pane-2)]"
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
              <span>
                {providerMeta.shortLabel} · {displayModel}
              </span>
              <ChevronDown
                size={12}
                className={cn(
                  "transition-transform",
                  selectorOpen && "rotate-180",
                )}
              />
            </button>
          </div>

          {selectorOpen && (
            <AIModelSelector
              compact
              allowSaveDefault
              provider={activeProvider}
              model={activeModel}
              baseUrl={activeBaseUrl}
              onChange={(next) => setSessionOverride(next)}
              onNavigateSettings={handleClose}
            />
          )}
        </div>

        {/* Prompt & Starter Chips */}
        <div className="space-y-2.5">
          <Textarea
            label="Describe the money view you want"
            placeholder="e.g. 50/30/20 buckets in THB + 6-month cashflow forecast and top 5 recent expenses"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={3}
            disabled={busy}
            className="rounded-xl"
          />
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className="font-sans text-xs font-medium mr-1"
              style={{ color: "var(--dim)" }}
            >
              Try:
            </span>
            {EXAMPLE_PROMPTS.map((chip) => (
              <button
                key={chip}
                type="button"
                disabled={busy}
                onClick={() => void handleGenerate(chip)}
                className="rounded-full border px-3 py-1 font-sans text-xs transition-colors text-left hover:border-[var(--accent)] hover:text-[var(--fg)] disabled:opacity-50"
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

        <div className="flex items-center justify-end">
          <Button
            type="button"
            size="sm"
            className="rounded-xl"
            onClick={() => void handleGenerate()}
            loading={generating}
            disabled={!prompt.trim() || refining || saving}
            icon={<Wand2 size={14} />}
          >
            {generatedConfig ? "Regenerate Draft" : "Generate View"}
          </Button>
        </div>

        {errorMsg && (
          <div
            className="rounded-2xl border p-3.5 text-xs font-sans space-y-2.5"
            style={{
              borderColor: "color-mix(in oklab, var(--bad) 45%, transparent)",
              background: "color-mix(in oklab, var(--bad) 10%, transparent)",
              color: "var(--fg)",
            }}
          >
            <div className="space-y-1">
              <p className="font-semibold" style={{ color: "var(--bad)" }}>
                {errorMsg}
              </p>
              <p style={{ color: "var(--dim)" }}>
                Add an API key in Settings or switch to another provider (such
                as Ollama, Google Gemini, or OpenRouter) right inside this
                builder.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Link
                href="/settings"
                onClick={handleClose}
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
                onClick={() => setSelectorOpen(true)}
                className="rounded-xl h-7 px-2.5 text-xs"
              >
                Switch Provider / Model
              </Button>
              {(sessionOverride ||
                errorMsg.toLowerCase().includes("not available on") ||
                errorMsg.toLowerCase().includes("model_not_found") ||
                errorMsg.toLowerCase().includes("does not exist")) && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setSessionOverride(null);
                    setErrorMsg(null);
                  }}
                  className="rounded-xl h-7 px-2.5 text-xs"
                >
                  Reset to Default Model
                </Button>
              )}
            </div>
          </div>
        )}

        {generatedConfig && (
          <div
            className="rounded-2xl border p-4 sm:p-5 space-y-4"
            style={{
              borderColor: "var(--pane-edge)",
              background: "var(--pane-2)",
            }}
          >
            {/* Draft Preview Header */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg"
                  style={{
                    background: "var(--accent-soft)",
                    color: "var(--accent)",
                  }}
                  aria-hidden="true"
                >
                  <Sparkles size={14} />
                </span>
                <span
                  className="text-sm font-semibold tabular-nums"
                  style={{ color: "var(--fg)" }}
                >
                  Draft Preview ({generatedConfig.widgets.length} widgets)
                </span>
                {generatedBy && (
                  <Badge variant="neutral" className="text-[11px]">
                    {getProviderMeta(generatedBy.provider).shortLabel} ·{" "}
                    {generatedBy.model}
                  </Badge>
                )}
              </div>

              <div className="flex items-center gap-2">
                {draftHistory.length > 0 && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void handleUndoRevision()}
                    disabled={busy}
                    icon={<Undo2 size={12} />}
                    className="rounded-xl h-7 px-2.5 text-xs"
                  >
                    Undo Revision
                  </Button>
                )}
                {validation &&
                  (validation.valid ? (
                    <Badge variant="success" className="gap-1">
                      <CheckCircle2 size={12} /> Valid Schema
                    </Badge>
                  ) : (
                    <Badge variant="danger" className="gap-1 tabular-nums">
                      <XCircle size={12} /> {validation.errors.length} issue(s)
                    </Badge>
                  ))}
              </div>
            </div>

            {/* Title & Slug */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Input
                label="View Title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                disabled={saving}
                className="rounded-xl bg-[var(--pane)]"
              />
              <Input
                label="Slug"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="rounded-xl text-sm bg-[var(--pane)]"
                disabled={saving}
              />
            </div>

            {/* Refine Draft */}
            <div
              className="rounded-xl border p-3 space-y-2"
              style={{
                borderColor: "var(--pane-edge)",
                background: "var(--pane)",
              }}
            >
              <label
                className="block text-xs font-medium"
                style={{ color: "var(--fg-2)" }}
              >
                Refine Draft
              </label>
              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                <div className="flex-1 min-w-0">
                  <Input
                    aria-label="Refine draft instruction"
                    value={refinePrompt}
                    onChange={(e) => setRefinePrompt(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void handleRefine();
                      }
                    }}
                    placeholder="e.g. Change chart to bar_chart or filter last 6 months"
                    disabled={busy}
                    className="rounded-xl text-xs"
                  />
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  loading={refining}
                  disabled={!refinePrompt.trim() || generating || saving}
                  onClick={() => void handleRefine()}
                  icon={<Sparkles size={12} />}
                  className="rounded-xl shrink-0"
                >
                  Refine Draft
                </Button>
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {generatedConfig.widgets.map((w) => (
                <Badge
                  key={w.id}
                  variant="outline"
                  className="text-[11px] font-medium"
                >
                  {w.title} · {w.type.replace(/_/g, " ")}
                </Badge>
              ))}
            </div>

            {/* Mode Tabs: Live Preview vs YAML Config */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div
                role="tablist"
                aria-label="Draft preview mode"
                className="inline-flex items-center gap-1 rounded-xl border p-1"
                style={{
                  borderColor: "var(--pane-edge)",
                  background: "var(--pane)",
                }}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={previewTab === "preview"}
                  onClick={() => handlePreviewTabChange("preview")}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors"
                  style={{
                    background:
                      previewTab === "preview"
                        ? "var(--accent-soft)"
                        : "transparent",
                    color:
                      previewTab === "preview"
                        ? "var(--accent)"
                        : "var(--dim)",
                  }}
                >
                  <Eye size={13} />
                  <span>Live Preview</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={previewTab === "yaml"}
                  onClick={() => handlePreviewTabChange("yaml")}
                  className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors"
                  style={{
                    background:
                      previewTab === "yaml"
                        ? "var(--accent-soft)"
                        : "transparent",
                    color:
                      previewTab === "yaml" ? "var(--accent)" : "var(--dim)",
                  }}
                >
                  <Code2 size={13} />
                  <span>YAML Config</span>
                </button>
              </div>

              {previewTab === "preview" && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    void runLivePreview(yamlPreview, title, description)
                  }
                  disabled={previewLoading || !yamlPreview.trim()}
                  icon={
                    <RefreshCw
                      size={12}
                      className={previewLoading ? "animate-spin" : undefined}
                    />
                  }
                  className="rounded-xl h-7 px-2.5 text-xs"
                >
                  Refresh Preview
                </Button>
              )}
            </div>

            {previewTab === "preview" ? (
              <div className="space-y-3">
                {previewLoading ? (
                  <div className="grid grid-cols-1 lg:grid-cols-12 gap-3.5">
                    {[4, 4, 4, 6, 6].map((span, idx) => (
                      <div key={idx} className={SPAN_CLASS[span] ?? "lg:col-span-6"}>
                        <Skeleton height={span === 4 ? 120 : 210} />
                      </div>
                    ))}
                  </div>
                ) : previewError ? (
                  <div
                    className="rounded-xl border p-4 space-y-2 text-xs"
                    style={{
                      borderColor:
                        "color-mix(in oklab, var(--bad) 45%, transparent)",
                      background: "var(--pane)",
                      color: "var(--fg)",
                    }}
                  >
                    <p className="font-semibold" style={{ color: "var(--bad)" }}>
                      Could not render live preview
                    </p>
                    <p style={{ color: "var(--dim)" }}>{previewError}</p>
                    <div className="flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() =>
                          void runLivePreview(yamlPreview, title, description)
                        }
                        className="rounded-xl h-7 px-2.5 text-xs"
                      >
                        Retry
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => setPreviewTab("yaml")}
                        className="rounded-xl h-7 px-2.5 text-xs"
                      >
                        Edit YAML
                      </Button>
                    </div>
                  </div>
                ) : previewData && previewData.widgets.length > 0 ? (
                  <div className="grid grid-cols-1 lg:grid-cols-12 gap-3.5">
                    {previewData.widgets.map((widget) => {
                      const spanClass =
                        SPAN_CLASS[widget.span] ?? "lg:col-span-6";
                      return (
                        <div key={widget.id} className={cn("min-w-0", spanClass)}>
                          <WidgetCard widget={widget} />
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div
                    className="rounded-xl border border-dashed p-6 text-center text-xs"
                    style={{
                      borderColor: "var(--pane-edge)",
                      background: "var(--pane)",
                      color: "var(--dim)",
                    }}
                  >
                    No widgets returned in live preview.
                  </div>
                )}
              </div>
            ) : (
              <Textarea
                label="Generated YAML"
                value={yamlPreview}
                onChange={(e) => {
                  setYamlPreview(e.target.value);
                  setValidation(null);
                  setPreviewData(null);
                }}
                spellCheck={false}
                className="font-mono text-xs min-h-[200px] leading-relaxed rounded-xl bg-[var(--pane)]"
                disabled={saving}
              />
            )}

            {validation && !validation.valid && validation.errors.length > 0 && (
              <ul
                className="space-y-1.5 font-sans text-xs"
                style={{ color: "var(--bad)" }}
              >
                {validation.errors.map((err, idx) => (
                  <li key={idx}>
                    <code className="font-mono text-[11px] font-medium">
                      {err.loc}
                    </code>
                    {": "}
                    {err.message}
                  </li>
                ))}
              </ul>
            )}

            <label
              className="flex items-center gap-2 text-xs font-sans font-medium cursor-pointer select-none"
              style={{ color: "var(--fg-2)" }}
            >
              <input
                type="checkbox"
                checked={isDefault}
                onChange={(e) => setIsDefault(e.target.checked)}
                className="accent-[var(--accent)]"
              />
              <span>Set as default workspace view</span>
            </label>
          </div>
        )}
      </ModalBody>
      <ModalFooter>
        <Button
          variant="outline"
          size="sm"
          className="rounded-xl"
          onClick={handleClose}
          disabled={saving}
        >
          Cancel
        </Button>
        {generatedConfig && (
          <Button
            size="sm"
            className="rounded-xl"
            onClick={() => void handleSaveAndOpen()}
            loading={saving}
            disabled={generating || refining || !yamlPreview.trim()}
            icon={<Sparkles size={14} />}
          >
            Save &amp; Open View
          </Button>
        )}
      </ModalFooter>
    </Modal>
  );
}
