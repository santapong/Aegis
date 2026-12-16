"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, RefreshCw, Settings2 } from "lucide-react";
import { aiAPI, capabilitiesAPI, preferencesAPI } from "@/lib/api";
import { useAppStore } from "@/stores/app-store";
import { useToast } from "@/hooks/use-toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { cn } from "@/lib/utils";

export type AIProviderId =
  | "openai"
  | "anthropic"
  | "gemini"
  | "openrouter"
  | "groq"
  | "typhoon"
  | "ollama"
  | "custom";

export interface AIProviderMeta {
  id: AIProviderId;
  label: string;
  shortLabel: string;
  secretKey: string;
  keyOptional: boolean;
  needsBaseUrl: boolean;
  placeholder: string;
  baseUrlPlaceholder?: string;
  description: string;
}

export const AI_PROVIDER_ORDER: readonly AIProviderId[] = [
  "openai",
  "anthropic",
  "gemini",
  "openrouter",
  "groq",
  "typhoon",
  "ollama",
  "custom",
];

export const AI_PROVIDER_META: Record<AIProviderId, AIProviderMeta> = {
  openai: {
    id: "openai",
    label: "OpenAI",
    shortLabel: "OpenAI",
    secretKey: "openai_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "sk-proj-...",
    description: "GPT-4o, GPT-5, o-series, and OpenAI reasoning models.",
  },
  anthropic: {
    id: "anthropic",
    label: "Anthropic",
    shortLabel: "Anthropic",
    secretKey: "anthropic_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "sk-ant-...",
    description: "Anthropic Messages API models.",
  },
  gemini: {
    id: "gemini",
    label: "Google Gemini",
    shortLabel: "Gemini",
    secretKey: "gemini_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "AIza...",
    description: "Gemini Flash and Pro models via Google AI Studio.",
  },
  openrouter: {
    id: "openrouter",
    label: "OpenRouter",
    shortLabel: "OpenRouter",
    secretKey: "openrouter_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "sk-or-v1-...",
    description: "Unified router across open and frontier models.",
  },
  groq: {
    id: "groq",
    label: "Groq",
    shortLabel: "Groq",
    secretKey: "groq_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "gsk_...",
    description: "Low-latency Llama and open-weight inference.",
  },
  typhoon: {
    id: "typhoon",
    label: "Typhoon",
    shortLabel: "Typhoon",
    secretKey: "typhoon_api_key",
    keyOptional: false,
    needsBaseUrl: false,
    placeholder: "typhoon-...",
    description: "Thai & bilingual optimized open models.",
  },
  ollama: {
    id: "ollama",
    label: "Ollama (Local)",
    shortLabel: "Ollama",
    secretKey: "ollama_api_key",
    keyOptional: true,
    needsBaseUrl: true,
    placeholder: "Optional (usually blank for local Ollama)",
    baseUrlPlaceholder: "http://localhost:11434/v1",
    description: "Local models running on your own Ollama host.",
  },
  custom: {
    id: "custom",
    label: "Custom OpenAI-Compatible",
    shortLabel: "Custom",
    secretKey: "custom_api_key",
    keyOptional: true,
    needsBaseUrl: true,
    placeholder: "Optional bearer key (if server requires auth)",
    baseUrlPlaceholder: "https://your-endpoint/v1",
    description: "Any vLLM, LiteLLM, LM Studio, or OpenAI-compatible server.",
  },
};

export const AI_PROVIDER_LIST: AIProviderMeta[] = AI_PROVIDER_ORDER.map(
  (id) => AI_PROVIDER_META[id],
);

export function getProviderMeta(provider?: string | null): AIProviderMeta {
  if (provider && provider in AI_PROVIDER_META) {
    return AI_PROVIDER_META[provider as AIProviderId];
  }
  return AI_PROVIDER_META.openai;
}

export interface AIModelSelectorProps {
  provider: string | null;
  model: string | null;
  baseUrl: string | null;
  onChange: (next: {
    provider: string;
    model: string | null;
    baseUrl: string | null;
  }) => void;
  compact?: boolean;
  onNavigateSettings?: () => void;
  allowSaveDefault?: boolean;
}

export function AIModelSelector({
  provider,
  model,
  baseUrl,
  onChange,
  compact = false,
  onNavigateSettings,
  allowSaveDefault = true,
}: AIModelSelectorProps) {
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const { data: capabilities } = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => capabilitiesAPI.get(),
    staleTime: 60_000,
  });

  const activeProvider = provider || capabilities?.ai_provider || "openai";
  const meta = getProviderMeta(activeProvider);
  const activeBaseUrl = meta.needsBaseUrl ? (baseUrl ?? "") : "";

  const {
    data: aiModels,
    isLoading: modelsLoading,
    isFetching: modelsFetching,
    refetch: refetchModels,
  } = useQuery({
    queryKey: ["ai-models", activeProvider, activeBaseUrl],
    queryFn: () =>
      aiAPI.models(
        activeProvider || undefined,
        activeBaseUrl || undefined,
      ),
    staleTime: 30_000,
  });

  const [customModelDraft, setCustomModelDraft] = useState(model ?? "");
  const [baseUrlDraft, setBaseUrlDraft] = useState(
    baseUrl ?? aiModels?.base_url ?? "",
  );
  const [baseUrlError, setBaseUrlError] = useState<string | null>(null);
  const [savingDefault, setSavingDefault] = useState(false);

  useEffect(() => {
    setCustomModelDraft(model ?? "");
  }, [model, activeProvider]);

  useEffect(() => {
    setBaseUrlDraft(baseUrl ?? aiModels?.base_url ?? "");
    setBaseUrlError(null);
  }, [baseUrl, aiModels?.base_url, activeProvider]);

  const handleProviderSelect = (nextProvider: string) => {
    setBaseUrlError(null);
    setCustomModelDraft("");
    setBaseUrlDraft("");
    onChange({
      provider: nextProvider,
      model: null,
      baseUrl: null,
    });
  };

  const handleCatalogSelect = (nextModel: string) => {
    const val = nextModel.trim() || null;
    setCustomModelDraft(val ?? "");
    onChange({
      provider: activeProvider,
      model: val,
      baseUrl: meta.needsBaseUrl ? activeBaseUrl || null : null,
    });
  };

  const commitCustomModel = () => {
    const trimmed = customModelDraft.trim();
    const nextModel = trimmed || null;
    if (nextModel === (model ?? null)) return;
    onChange({
      provider: activeProvider,
      model: nextModel,
      baseUrl: meta.needsBaseUrl ? activeBaseUrl || null : null,
    });
  };

  const commitBaseUrl = (clear = false) => {
    if (!meta.needsBaseUrl) return;
    const trimmed = clear ? "" : baseUrlDraft.trim().replace(/\/+$/, "");
    if (
      trimmed &&
      !trimmed.startsWith("http://") &&
      !trimmed.startsWith("https://")
    ) {
      setBaseUrlError("Base URL must start with http:// or https://");
      return;
    }
    setBaseUrlError(null);
    if (clear) setBaseUrlDraft("");
    const nextUrl = trimmed || null;
    if (nextUrl === (baseUrl ?? null)) return;
    onChange({
      provider: activeProvider,
      model: model ?? null,
      baseUrl: nextUrl,
    });
  };

  const handleSaveDefault = async () => {
    const trimmedModel = customModelDraft.trim() || null;
    const trimmedBaseUrl = meta.needsBaseUrl
      ? baseUrlDraft.trim().replace(/\/+$/, "") || null
      : null;

    if (
      trimmedBaseUrl &&
      !trimmedBaseUrl.startsWith("http://") &&
      !trimmedBaseUrl.startsWith("https://")
    ) {
      setBaseUrlError("Base URL must start with http:// or https://");
      return;
    }

    setSavingDefault(true);
    try {
      await preferencesAPI.update({
        ai_provider: activeProvider,
        ai_model: trimmedModel ?? "",
        ai_base_url: trimmedBaseUrl ?? "",
      });
      useAppStore.setState((s) => ({
        settings: {
          ...s.settings,
          aiProvider: activeProvider,
          aiModel: trimmedModel,
          aiBaseUrl: trimmedBaseUrl,
        },
      }));
      onChange({
        provider: activeProvider,
        model: trimmedModel,
        baseUrl: trimmedBaseUrl,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      toast.success(
        `Default AI saved: ${meta.shortLabel}${trimmedModel ? ` · ${trimmedModel}` : ""}`,
      );
    } catch {
      toast.error("Could not save default AI settings");
    } finally {
      setSavingDefault(false);
    }
  };

  const fetchedModels = aiModels?.models ?? [];
  const defaultLabel = aiModels?.default
    ? `${aiModels.default} (default)`
    : "(default)";
  const selectOptions = [
    { value: "", label: defaultLabel },
    ...(model && !fetchedModels.includes(model)
      ? [{ value: model, label: `${model} (custom)` }]
      : []),
    ...fetchedModels.map((m) => ({ value: m, label: m })),
  ];

  const isConfigured = aiModels?.configured !== false;

  return (
    <div
      className={cn(
        "rounded-2xl border space-y-2.5 font-sans",
        compact ? "p-3" : "p-4",
      )}
      style={{
        background: "var(--pane-2)",
        borderColor: "var(--pane-edge)",
      }}
    >
      {/* Provider + Catalog Model selects */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <Select
          label={compact ? undefined : "Provider"}
          aria-label="AI provider"
          value={activeProvider}
          onChange={(e) => handleProviderSelect(e.target.value)}
          options={AI_PROVIDER_LIST.map((p) => ({
            value: p.id,
            label: p.label,
          }))}
          className={cn(
            "rounded-xl bg-[var(--pane)]",
            compact && "h-8 text-xs py-1",
          )}
        />
        <Select
          label={compact ? undefined : "Catalog Model"}
          aria-label="AI catalog model"
          value={model ?? ""}
          onChange={(e) => handleCatalogSelect(e.target.value)}
          options={selectOptions}
          className={cn(
            "rounded-xl bg-[var(--pane)]",
            compact && "h-8 text-xs py-1",
          )}
        />
      </div>

      {/* Custom Model ID input */}
      <div className="space-y-1">
        {!compact && (
          <label
            className="block text-xs font-medium"
            style={{ color: "var(--fg-2)" }}
          >
            Custom Model ID
          </label>
        )}
        <div className="flex items-center gap-2">
          <div className="flex-1 min-w-0">
            <Input
              aria-label="Custom model ID"
              value={customModelDraft}
              onChange={(e) => setCustomModelDraft(e.target.value)}
              onBlur={commitCustomModel}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commitCustomModel();
                }
              }}
              placeholder="Any model ID, e.g. gpt-4.1-mini, gpt-4o, o4-mini, llama3.2"
              className={cn(
                "rounded-xl bg-[var(--pane)]",
                compact && "h-8 text-xs px-3",
              )}
            />
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={commitCustomModel}
            disabled={customModelDraft.trim() === (model ?? "")}
            className="rounded-xl shrink-0"
          >
            Apply
          </Button>
          {model && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setCustomModelDraft("");
                onChange({
                  provider: activeProvider,
                  model: null,
                  baseUrl: meta.needsBaseUrl ? activeBaseUrl || null : null,
                });
              }}
              className="rounded-xl shrink-0 text-xs"
            >
              Reset
            </Button>
          )}
        </div>
      </div>

      {/* Base URL for Ollama / Custom OpenAI-compatible */}
      {meta.needsBaseUrl && (
        <div className="space-y-1">
          {!compact && (
            <label
              className="block text-xs font-medium"
              style={{ color: "var(--fg-2)" }}
            >
              Endpoint Base URL
            </label>
          )}
          <div className="flex items-center gap-2">
            <div className="flex-1 min-w-0">
              <Input
                aria-label="AI endpoint base URL"
                value={baseUrlDraft}
                onChange={(e) => {
                  setBaseUrlDraft(e.target.value);
                  if (baseUrlError) setBaseUrlError(null);
                }}
                onBlur={() => commitBaseUrl(false)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    commitBaseUrl(false);
                  }
                }}
                placeholder={
                  meta.baseUrlPlaceholder ?? "https://your-endpoint/v1"
                }
                error={baseUrlError ?? undefined}
                helperText="Only configured servers and approved keyless endpoints are available."
                className={cn(
                  "rounded-xl bg-[var(--pane)]",
                  compact && "h-8 text-xs px-3",
                )}
              />
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => commitBaseUrl(false)}
              className="rounded-xl shrink-0"
            >
              Use URL
            </Button>
            {baseUrl && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => commitBaseUrl(true)}
                className="rounded-xl shrink-0 px-2"
              >
                Reset
              </Button>
            )}
          </div>
        </div>
      )}

      {/* Truthful Status Row + Set as Default */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          {modelsLoading && !aiModels ? (
            <Badge variant="neutral">Checking…</Badge>
          ) : !isConfigured && !meta.keyOptional ? (
            <>
              <Badge variant="warning">API key needed</Badge>
              <Link
                href="/settings"
                onClick={onNavigateSettings}
                className="inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2"
                style={{ color: "var(--accent)" }}
              >
                <Settings2 size={12} />
                Settings
              </Link>
            </>
          ) : !isConfigured && meta.keyOptional ? (
            <>
              <Badge variant="neutral">Local / No Key</Badge>
              <Link
                href="/settings"
                onClick={onNavigateSettings}
                className="inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2"
                style={{ color: "var(--dim)" }}
              >
                <Settings2 size={12} />
                Settings
              </Link>
            </>
          ) : (
            <Badge variant="success">
              {meta.keyOptional && aiModels?.stale ? "Local / No Key" : "Configured"}
            </Badge>
          )}

          {aiModels?.stale && (
            <span
              className="text-[11px] truncate max-w-[200px]"
              style={{ color: "var(--dim)" }}
              title={aiModels.error ?? "Model catalog unreachable"}
            >
              {aiModels.error ? `Catalog: ${aiModels.error}` : "Catalog unreachable"}
            </span>
          )}

          <button
            type="button"
            onClick={() => void refetchModels()}
            className="inline-flex items-center gap-1 rounded-lg p-1 text-[11px] transition-colors hover:bg-[var(--pane)]"
            style={{ color: "var(--dim)" }}
            title="Refresh model list"
            aria-label="Refresh model list"
          >
            <RefreshCw
              size={12}
              className={modelsFetching ? "animate-spin" : undefined}
            />
          </button>
        </div>

        {allowSaveDefault && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            loading={savingDefault}
            onClick={handleSaveDefault}
            icon={<Check size={12} />}
            className="rounded-xl h-7 px-2.5 text-xs"
          >
            Set as Default
          </Button>
        )}
      </div>
    </div>
  );
}
