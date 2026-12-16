"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LineFinanceSettings } from "@/components/line-finance-settings";
import { motion } from "framer-motion";
import { useAppStore, COSMIC_THEMES, type CosmicTheme } from "@/stores/app-store";
import {
  aiAPI,
  capabilitiesAPI,
  preferencesAPI,
  secretsAPI,
  type AIModelsPayload,
  type AIUsagePayload,
  type SecretStatus,
} from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { staggerContainer, staggerItem } from "@/lib/animations";
import {
  AI_PROVIDER_META,
  AI_PROVIDER_ORDER,
  getProviderMeta,
} from "@/components/ai/ai-model-selector";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Tabs, TabList, Tab, TabPanel } from "@/components/ui/tabs";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { PageHead } from "@/components/shell/page-head";
import {
  AlertTriangle,
  BarChart2,
  Calendar,
  ChevronDown,
  Compass,
  Cpu,
  DollarSign,
  KeyRound,
  ListOrdered,
  Palette,
  Shield,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";

/** Must match SECRET_AI_PROVIDER_KEY in backend/app/models/user_secret.py. */
const AI_PROVIDER_KEY = "ai_provider_key";

const AI_PROVIDER_OPTIONS = AI_PROVIDER_ORDER.map((id) => ({
  value: id,
  label:
    id === "openai"
      ? `${AI_PROVIDER_META[id].label} (Recommended)`
      : AI_PROVIDER_META[id].label,
}));

const PROVIDER_SECRET_KEYS: Record<string, string> = Object.fromEntries(
  AI_PROVIDER_ORDER.map((id) => [id, AI_PROVIDER_META[id].secretKey]),
);

/** Injected from package.json by next.config.ts. */
const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION ?? "dev";

/**
 * Per-call AI costs are fractions of a cent, so the usual 2-decimal currency
 * format would render every row as "$0.00" and make the panel useless. Show
 * enough precision to distinguish a cheap model from an expensive one.
 */
function formatUsd(value: number): string {
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(5)}`;
  if (value < 1) return `$${value.toFixed(3)}`;
  return `$${value.toFixed(2)}`;
}

interface ThemeMeta {
  name: CosmicTheme;
  label: string;
  tagline: string;
  swatch: { void: string; pane: string; accent: string };
  display: { fontFamily: string; fontStyle: string };
}

const PRIMARY_THEMES: ThemeMeta[] = [
  {
    name: "horizon",
    label: "Warm Parchment (Light)",
    tagline: "Calm ivory paper, crisp white cards, and deep evergreen accents.",
    swatch: { void: "#f7f5ef", pane: "#ffffff", accent: "#21523e" },
    display: { fontFamily: "var(--font-sans)", fontStyle: "normal" },
  },
  {
    name: "horizon-dark",
    label: "Warm Forest (Dark)",
    tagline: "Deep moss surfaces with soft sage-cream highlights for low-light focus.",
    swatch: { void: "#111915", pane: "#18231d", accent: "#c4df9b" },
    display: { fontFamily: "var(--font-sans)", fontStyle: "normal" },
  },
];

const CLASSIC_THEMES: ThemeMeta[] = [
  {
    name: "meridian",
    label: "Meridian",
    tagline: "Editorial. Warm bone on near-black, amber and teal drawn thin.",
    swatch: { void: "#0a0c0e", pane: "#101317", accent: "#e8913c" },
    display: { fontFamily: "var(--font-sans)", fontStyle: "normal" },
  },
  {
    name: "pulse",
    label: "Pulse",
    tagline: "Data console. Matte graphite tiles, one fuchsia chroma, mono numerals.",
    swatch: { void: "#0e0f14", pane: "#16181f", accent: "#ec4899" },
    display: { fontFamily: "var(--font-sans)", fontStyle: "normal" },
  },
  {
    name: "observatory",
    label: "Observatory",
    tagline: "Restrained. Hairline cyan on near-black.",
    swatch: { void: "#050810", pane: "#0e1422", accent: "#5ad8ff" },
    display: { fontFamily: "var(--font-sans)", fontStyle: "normal" },
  },
  {
    name: "constellation",
    label: "Constellation",
    tagline: "Editorial. Gold on midnight. Roman serif, star-chart lines.",
    swatch: { void: "#08091c", pane: "#12162e", accent: "#d4a85a" },
    display: { fontFamily: "var(--font-serif)", fontStyle: "normal" },
  },
  {
    name: "supernova",
    label: "Supernova",
    tagline: "Kinetic. Warm amber on void. Black hole atmosphere.",
    swatch: { void: "#07050a", pane: "#1a1426", accent: "#e8a85c" },
    display: { fontFamily: "var(--font-serif)", fontStyle: "italic" },
  },
];

const ALL_THEMES: ThemeMeta[] = [...PRIMARY_THEMES, ...CLASSIC_THEMES];

function SectionHeader({
  icon: Icon,
  title,
  right,
  danger = false,
  noBorder = false,
}: {
  icon: LucideIcon;
  title: string;
  right?: React.ReactNode;
  danger?: boolean;
  noBorder?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex items-center justify-between gap-3",
        noBorder ? "mb-2" : "pb-3 mb-4 border-b"
      )}
      style={{
        borderColor: noBorder
          ? undefined
          : danger
            ? "color-mix(in oklab, var(--bad) 35%, transparent)"
            : "var(--pane-edge)",
      }}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <span
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
          style={{
            background: danger
              ? "color-mix(in oklab, var(--bad) 12%, transparent)"
              : "var(--accent-soft)",
            color: danger ? "var(--bad)" : "var(--accent)",
          }}
          aria-hidden="true"
        >
          <Icon size={16} />
        </span>
        <h3
          className="font-sans text-sm font-semibold tracking-tight m-0 truncate"
          style={{ color: danger ? "var(--bad)" : "var(--fg)" }}
        >
          {title}
        </h3>
      </div>
      {right && (
        <div className="font-sans text-xs shrink-0" style={{ color: "var(--dim)" }}>
          {right}
        </div>
      )}
    </div>
  );
}

export default function SettingsPage() {
  // Per-field selectors — settings page legitimately needs most of the
  // store, but per-field selectors at least skip re-renders triggered
  // by fields this page doesn't read (e.g. sidebarOpen, aiPanelOpen).
  const theme = useAppStore((s) => s.theme);
  const setTheme = useAppStore((s) => s.setTheme);
  const settings = useAppStore((s) => s.settings);
  const updateSettings = useAppStore((s) => s.updateSettings);
  const resetSettings = useAppStore((s) => s.resetSettings);
  const restartTour = useAppStore((s) => s.restartTour);
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState("appearance");
  const [showClassicThemes, setShowClassicThemes] = useState(() =>
    CLASSIC_THEMES.some((m) => m.name === theme)
  );
  const [showReset, setShowReset] = useState(false);
  const [aiModels, setAiModels] = useState<AIModelsPayload | null>(null);
  const [aiUsage, setAiUsage] = useState<AIUsagePayload | null>(null);
  const [providerSaving, setProviderSaving] = useState(false);
  const [modelSaving, setModelSaving] = useState(false);
  const [customModelDraft, setCustomModelDraft] = useState("");
  const [baseUrlDraft, setBaseUrlDraft] = useState("");
  const [baseUrlSaving, setBaseUrlSaving] = useState(false);
  const [baseUrlError, setBaseUrlError] = useState<string | null>(null);
  const [secretsList, setSecretsList] = useState<SecretStatus[]>([]);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [keySaving, setKeySaving] = useState(false);

  const { data: capabilities } = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => capabilitiesAPI.get(),
    staleTime: 60_000,
  });

  useEffect(() => {
    if (activeTab === "line-finance" && capabilities?.finance_ledger !== true) {
      setActiveTab("appearance");
    }
  }, [activeTab, capabilities?.finance_ledger]);

  const selectedProvider =
    aiModels?.provider ||
    settings.aiProvider ||
    capabilities?.ai_provider ||
    "openai";
  const selectedProviderMeta = getProviderMeta(selectedProvider);

  useEffect(() => {
    setCustomModelDraft(aiModels?.override ?? "");
  }, [aiModels?.override, aiModels?.provider]);

  useEffect(() => {
    setBaseUrlDraft(aiModels?.base_url ?? settings.aiBaseUrl ?? "");
    setBaseUrlError(null);
  }, [selectedProvider, aiModels?.base_url, settings.aiBaseUrl]);

  const activeSecretKeyName =
    PROVIDER_SECRET_KEYS[selectedProvider] ?? AI_PROVIDER_KEY;
  const providerSecret =
    secretsList.find((r) => r.key_name === activeSecretKeyName) ?? null;
  const legacySecret =
    secretsList.find((r) => r.key_name === AI_PROVIDER_KEY) ?? null;
  const apiKeySecret = providerSecret?.configured
    ? providerSecret
    : legacySecret?.configured
      ? legacySecret
      : providerSecret;
  const usingLegacySecretFallback =
    !providerSecret?.configured && Boolean(legacySecret?.configured);

  // The catalog is fetched rather than hard-coded so a retired model drops
  // out of the picker instead of 404-ing at request time. The endpoint never
  // throws for an unreachable provider — it returns `stale: true` — so a
  // rejection here means the request itself failed (offline, auth), and the
  // card stays in its loading state rather than showing a wrong list.
  useEffect(() => {
    let cancelled = false;
    aiAPI
      .models()
      .then((data) => {
        if (!cancelled) setAiModels(data);
      })
      .catch(() => {
        /* leave null — the card renders its loading copy */
      });
    aiAPI
      .usage()
      .then((data) => {
        if (!cancelled) setAiUsage(data);
      })
      .catch(() => {
        /* leave null — the card renders its loading copy */
      });
    secretsAPI
      .list()
      .then((rows) => {
        if (!cancelled) {
          setSecretsList(rows);
        }
      })
      .catch(() => {
        /* leave empty — the card renders its loading copy */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleProviderChange = async (value: string) => {
    setProviderSaving(true);
    try {
      await preferencesAPI.update({ ai_provider: value });
      setApiKeyDraft("");
      setBaseUrlError(null);
      const [modelsData, secretRows, usageData] = await Promise.all([
        aiAPI.models(),
        secretsAPI.list(),
        aiAPI.usage(),
      ]);
      useAppStore.setState((s) => ({
        settings: {
          ...s.settings,
          aiProvider: value,
          aiModel: modelsData.override ?? null,
          aiBaseUrl: modelsData.base_url ?? null,
        },
      }));
      setAiModels(modelsData);
      setSecretsList(secretRows);
      setAiUsage(usageData);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      const label =
        AI_PROVIDER_OPTIONS.find((opt) => opt.value === value)?.label ?? value;
      toast.success(`AI provider set to ${label}`);
    } catch {
      toast.error("Could not save the AI provider choice");
    } finally {
      setProviderSaving(false);
    }
  };

  const handleModelChange = async (value: string) => {
    const next = value.trim() === "" ? null : value.trim();
    setModelSaving(true);
    try {
      // Deliberately NOT `updateSettings` here. That helper fires its PUT
      // with `.catch(() => {})` and returns void, so a failed save is
      // indistinguishable from a successful one — the user would see the
      // model change locally and silently revert on the next page load.
      // Writing directly is the only way to observe the result.
      await preferencesAPI.update({ ai_model: next ?? "" });
      // Mirror into the store without triggering a second PUT.
      useAppStore.setState((s) => ({
        settings: { ...s.settings, aiModel: next },
      }));
      setAiModels(await aiAPI.models());
      await queryClient.invalidateQueries({ queryKey: ["ai-models"] });
      toast.success(
        next ? `AI model set to ${next}` : "AI model reset to server default"
      );
    } catch {
      // Nothing to roll back — the store is only written after the save
      // succeeds, so the <select> still shows the previous value.
      toast.error("Could not save the model choice");
    } finally {
      setModelSaving(false);
    }
  };

  const handleSaveBaseUrl = async () => {
    const trimmed = baseUrlDraft.trim().replace(/\/+$/, "");
    if (
      trimmed &&
      !trimmed.startsWith("http://") &&
      !trimmed.startsWith("https://")
    ) {
      setBaseUrlError("Base URL must start with http:// or https://");
      return;
    }
    setBaseUrlError(null);
    setBaseUrlSaving(true);
    try {
      await preferencesAPI.update({ ai_base_url: trimmed });
      useAppStore.setState((s) => ({
        settings: { ...s.settings, aiBaseUrl: trimmed || null },
      }));
      setAiModels(await aiAPI.models());
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      toast.success(
        trimmed ? "Endpoint base URL saved" : "Endpoint base URL cleared"
      );
    } catch {
      toast.error("Could not save the endpoint. Check the server’s approved URLs.");
    } finally {
      setBaseUrlSaving(false);
    }
  };

  const handleResetBaseUrl = async () => {
    setBaseUrlError(null);
    setBaseUrlSaving(true);
    try {
      await preferencesAPI.update({ ai_base_url: "" });
      setBaseUrlDraft("");
      useAppStore.setState((s) => ({
        settings: { ...s.settings, aiBaseUrl: null },
      }));
      setAiModels(await aiAPI.models());
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      toast.success("Endpoint base URL reset to provider default");
    } catch {
      toast.error("Could not reset the endpoint base URL");
    } finally {
      setBaseUrlSaving(false);
    }
  };

  const handleSaveKey = async () => {
    const value = apiKeyDraft.trim();
    if (!value) return;
    setKeySaving(true);
    try {
      await secretsAPI.set(activeSecretKeyName, value);
      // Clear the draft immediately on success: the plaintext key has no
      // reason to stay in React state once it is stored.
      setApiKeyDraft("");
      // The stored key may unlock a provider the env value could not reach,
      // so the catalog can differ now.
      const [secretRows, modelsData] = await Promise.all([
        secretsAPI.list(),
        aiAPI.models(),
      ]);
      setSecretsList(secretRows);
      setAiModels(modelsData);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      toast.success(`Provider key saved (${activeSecretKeyName})`);
    } catch {
      toast.error("Could not save the provider key");
    } finally {
      setKeySaving(false);
    }
  };

  const handleClearKey = async () => {
    setKeySaving(true);
    try {
      const keyToClear = apiKeySecret?.key_name ?? activeSecretKeyName;
      await secretsAPI.clear(keyToClear);
      setApiKeyDraft("");
      const [secretRows, modelsData] = await Promise.all([
        secretsAPI.list(),
        aiAPI.models(),
      ]);
      setSecretsList(secretRows);
      setAiModels(modelsData);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["capabilities"] }),
        queryClient.invalidateQueries({ queryKey: ["ai-models"] }),
      ]);
      toast.success("Provider key cleared — falling back to the server .env");
    } catch {
      toast.error("Could not clear the provider key");
    } finally {
      setKeySaving(false);
    }
  };

  const handleReset = () => {
    resetSettings();
    setTheme("horizon");
    setShowReset(false);
    toast.success("Settings reset to defaults");
  };

  const handleRestartTour = () => {
    restartTour();
    toast.success("Onboarding tour will replay on your next visit");
  };

  const handleThemePick = (t: CosmicTheme) => {
    setTheme(t);
    const label = ALL_THEMES.find((m) => m.name === t)?.label ?? t;
    toast.success(`Theme set to ${label}`);
  };

  const activeThemeLabel =
    ALL_THEMES.find((m) => m.name === theme)?.label ?? theme;
  const isClassicThemeActive = CLASSIC_THEMES.some((m) => m.name === theme);

  return (
    <motion.div
      className="max-w-3xl mx-auto space-y-6 px-4 py-7 sm:px-6"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
    >
      <motion.div variants={staggerItem}>
        <PageHead
          eyebrow={
            <span className="normal-case tracking-normal font-sans text-xs font-medium">
              Workspace Preferences
            </span>
          }
          title="Settings"
          crumb={
            <span className="font-sans text-sm" style={{ color: "var(--dim)" }}>
              Customize your Aegis appearance, AI engine, and defaults.
            </span>
          }
        />
      </motion.div>

      <motion.div variants={staggerItem}>
        <Tabs value={activeTab} onChange={setActiveTab}>
          <TabList className="flex w-full flex-wrap rounded-xl p-1 sm:inline-flex sm:w-auto">
            <Tab value="appearance" className="rounded-lg">Appearance</Tab>
            <Tab value="preferences" className="rounded-lg">Preferences</Tab>
            {capabilities?.finance_ledger === true && (
              <Tab value="line-finance" className="rounded-lg">LINE finance</Tab>
            )}
            <Tab value="about" className="rounded-lg">About</Tab>
          </TabList>

          {capabilities?.finance_ledger === true && (
            <TabPanel value="line-finance"><LineFinanceSettings /></TabPanel>
          )}
          <TabPanel value="appearance">
            <div className="space-y-6">
              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <SectionHeader
                    icon={Palette}
                    title="Theme"
                    right={
                      <span>
                        Current:{" "}
                        <b className="font-medium" style={{ color: "var(--fg)" }}>
                          {activeThemeLabel}
                        </b>
                      </span>
                    }
                  />
                  <p
                    className="font-sans text-xs sm:text-sm mb-4 leading-relaxed"
                    style={{ color: "var(--dim)" }}
                  >
                    Choose your workspace appearance. Your preference stays with this browser.
                  </p>

                  {/* Primary 2-column theme selector */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                    {PRIMARY_THEMES.map((meta) => {
                      const active = theme === meta.name;
                      return (
                        <button
                          key={meta.name}
                          type="button"
                          onClick={() => handleThemePick(meta.name)}
                          aria-pressed={active}
                          aria-label={`Apply ${meta.label} theme`}
                          className={cn(
                            "flex flex-col items-stretch gap-3.5 p-4 rounded-2xl border transition-all text-left",
                            active
                              ? "shadow-sm"
                              : "hover:border-[color:var(--pane-edge-2)]"
                          )}
                          style={{
                            borderColor: active ? "var(--accent)" : "var(--pane-edge)",
                            background: active ? "var(--accent-soft)" : "var(--pane)",
                            boxShadow: active ? "0 0 0 1px var(--accent)" : undefined,
                          }}
                        >
                          <div
                            className="flex rounded-xl overflow-hidden border"
                            style={{
                              height: 60,
                              borderColor: "var(--pane-edge)",
                            }}
                          >
                            <div
                              className="border-r"
                              style={{
                                flex: "1 1 0",
                                background: meta.swatch.void,
                                borderColor: "var(--pane-edge)",
                              }}
                            />
                            <div
                              className="border-r"
                              style={{
                                flex: "1 1 0",
                                background: meta.swatch.pane,
                                borderColor: "var(--pane-edge)",
                              }}
                            />
                            <div
                              style={{ flex: "1 1 0", background: meta.swatch.accent }}
                            />
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-center justify-between gap-2">
                              <span
                                className="font-sans text-sm font-semibold"
                                style={{
                                  color: active ? "var(--accent)" : "var(--fg)",
                                }}
                              >
                                {meta.label}
                              </span>
                              {active && (
                                <Badge variant="default" className="text-[11px] font-medium">
                                  Active
                                </Badge>
                              )}
                            </div>
                            <p
                              className="font-sans text-xs leading-relaxed"
                              style={{ color: "var(--dim)" }}
                            >
                              {meta.tagline}
                            </p>
                          </div>
                        </button>
                      );
                    })}
                  </div>

                  {/* Secondary collapsible Classic themes row */}
                  <div
                    className="mt-5 pt-4 border-t"
                    style={{ borderColor: "var(--pane-edge)" }}
                  >
                    <button
                      type="button"
                      onClick={() => setShowClassicThemes((prev) => !prev)}
                      aria-expanded={showClassicThemes}
                      className="flex w-full items-center justify-between gap-2 rounded-xl px-2 py-1.5 font-sans text-xs font-medium transition-colors hover:bg-[var(--pane-2)]"
                      style={{ color: "var(--fg-2)" }}
                    >
                      <span className="inline-flex items-center gap-2">
                        <span>Classic themes</span>
                        {isClassicThemeActive && (
                          <Badge variant="neutral" className="text-[11px] font-medium">
                            {activeThemeLabel}
                          </Badge>
                        )}
                      </span>
                      <ChevronDown
                        size={14}
                        className={cn(
                          "transition-transform duration-200",
                          showClassicThemes && "rotate-180"
                        )}
                        style={{ color: "var(--dim)" }}
                      />
                    </button>

                    {showClassicThemes && (
                      <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
                        {CLASSIC_THEMES.map((meta) => {
                          const active = theme === meta.name;
                          return (
                            <button
                              key={meta.name}
                              type="button"
                              onClick={() => handleThemePick(meta.name)}
                              aria-pressed={active}
                              aria-label={`Apply ${meta.label} theme`}
                              className={cn(
                                "flex flex-col items-stretch gap-2.5 p-3 rounded-xl border transition-all text-left",
                                !active && "hover:border-[color:var(--pane-edge-2)]"
                              )}
                              style={{
                                borderColor: active ? "var(--accent)" : "var(--pane-edge)",
                                background: active ? "var(--accent-soft)" : "var(--pane-2)",
                              }}
                            >
                              <div
                                className="flex gap-0.5 rounded-lg overflow-hidden border"
                                style={{
                                  height: 32,
                                  borderColor: "var(--pane-edge)",
                                }}
                              >
                                <div style={{ flex: "1 1 0", background: meta.swatch.void }} />
                                <div style={{ flex: "1 1 0", background: meta.swatch.pane }} />
                                <div style={{ flex: "1 1 0", background: meta.swatch.accent }} />
                              </div>
                              <div className="space-y-0.5">
                                <div className="flex items-center justify-between gap-1.5">
                                  <span
                                    className="text-xs font-semibold truncate"
                                    style={{
                                      fontFamily: meta.display.fontFamily,
                                      fontStyle: meta.display.fontStyle,
                                      color: active ? "var(--accent)" : "var(--fg)",
                                    }}
                                  >
                                    {meta.label}
                                  </span>
                                  {active && (
                                    <Badge variant="default" className="px-1.5 py-0 text-[10px] font-medium">
                                      Active
                                    </Badge>
                                  )}
                                </div>
                                <p
                                  className="font-sans text-[11px] leading-snug line-clamp-2"
                                  style={{ color: "var(--dim)" }}
                                >
                                  {meta.tagline}
                                </p>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {process.env.NODE_ENV !== "production" && (
                    <p
                      className="mt-4 font-sans text-[11px]"
                      style={{ color: "var(--dim-2)" }}
                    >
                      Available themes: {COSMIC_THEMES.join(" · ")}
                    </p>
                  )}
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <SectionHeader icon={DollarSign} title="Currency" />
                  <Select
                    value={settings.currency}
                    onChange={(e) => {
                      updateSettings({ currency: e.target.value });
                      toast.success(`Currency set to ${e.target.value}`);
                    }}
                    options={[
                      { value: "USD", label: "USD - US Dollar" },
                      { value: "EUR", label: "EUR - Euro" },
                      { value: "GBP", label: "GBP - British Pound" },
                      { value: "JPY", label: "JPY - Japanese Yen" },
                      { value: "THB", label: "THB - Thai Baht" },
                      { value: "CNY", label: "CNY - Chinese Yuan" },
                    ]}
                  />
                </CardContent>
              </Card>
            </div>
          </TabPanel>

          <TabPanel value="preferences">
            <div className="space-y-6">
              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <SectionHeader icon={Calendar} title="Default Date Range" />
                  <p
                    className="font-sans text-xs sm:text-sm mb-3 leading-relaxed"
                    style={{ color: "var(--dim)" }}
                  >
                    How many days of data to show by default in reports and filters.
                  </p>
                  <Select
                    value={String(settings.defaultDateRangeDays)}
                    onChange={(e) =>
                      updateSettings({
                        defaultDateRangeDays: parseInt(e.target.value),
                      })
                    }
                    options={[
                      { value: "7", label: "Last 7 days" },
                      { value: "14", label: "Last 14 days" },
                      { value: "30", label: "Last 30 days" },
                      { value: "60", label: "Last 60 days" },
                      { value: "90", label: "Last 90 days" },
                      { value: "180", label: "Last 6 months" },
                      { value: "365", label: "Last year" },
                    ]}
                  />
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <SectionHeader icon={ListOrdered} title="Items Per Page" />
                  <Select
                    value={String(settings.itemsPerPage)}
                    onChange={(e) =>
                      updateSettings({ itemsPerPage: parseInt(e.target.value) })
                    }
                    options={[
                      { value: "10", label: "10 items" },
                      { value: "25", label: "25 items" },
                      { value: "50", label: "50 items" },
                      { value: "100", label: "100 items" },
                    ]}
                  />
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <div className="flex items-center justify-between gap-4">
                    <div>
                      <SectionHeader icon={Sparkles} title="AI Auto-Suggestions" noBorder />
                      <p
                        className="font-sans text-xs sm:text-sm leading-relaxed"
                        style={{ color: "var(--dim)" }}
                      >
                        Automatically analyze spending and provide recommendations.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        updateSettings({
                          aiAutoSuggestions: !settings.aiAutoSuggestions,
                        })
                      }
                      role="switch"
                      aria-checked={settings.aiAutoSuggestions}
                      aria-label="Toggle AI auto-suggestions"
                      className={cn(
                        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors"
                      )}
                      style={{
                        background: settings.aiAutoSuggestions
                          ? "var(--accent)"
                          : "var(--pane-2)",
                        borderColor: settings.aiAutoSuggestions
                          ? "var(--accent)"
                          : "var(--pane-edge-2)",
                      }}
                    >
                      <span
                        className={cn(
                          "inline-block h-4 w-4 transform rounded-full transition-transform shadow-sm",
                          settings.aiAutoSuggestions ? "translate-x-6" : "translate-x-1"
                        )}
                        style={{
                          background: settings.aiAutoSuggestions
                            ? "var(--primary-foreground)"
                            : "var(--dim)",
                        }}
                      />
                    </button>
                  </div>
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6 space-y-4">
                  <SectionHeader icon={Cpu} title="AI Provider" noBorder />
                  <p
                    className="font-sans text-xs sm:text-sm leading-relaxed"
                    style={{ color: "var(--dim)" }}
                  >
                    Select which LLM backend powers the AI Agent, AI Insights,
                    and the natural-language View Builder.
                  </p>

                  <Select
                    label="Provider"
                    value={selectedProvider}
                    disabled={
                      providerSaving ||
                      (!aiModels && !capabilities && !settings.aiProvider)
                    }
                    onChange={(e) => handleProviderChange(e.target.value)}
                    options={AI_PROVIDER_OPTIONS}
                  />

                  <p className="font-sans text-xs" style={{ color: "var(--dim)" }}>
                    {selectedProviderMeta.description}
                  </p>

                  {selectedProviderMeta.needsBaseUrl && (
                    <div
                      className="pt-3 border-t space-y-2.5"
                      style={{ borderColor: "var(--pane-edge)" }}
                    >
                      <Input
                        label="Endpoint Base URL"
                        value={baseUrlDraft}
                        onChange={(e) => {
                          setBaseUrlDraft(e.target.value);
                          if (baseUrlError) setBaseUrlError(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleSaveBaseUrl();
                          }
                        }}
                        placeholder={
                          selectedProviderMeta.baseUrlPlaceholder ??
                          "https://your-endpoint/v1"
                        }
                        error={baseUrlError ?? undefined}
                        helperText={
                          selectedProvider === "ollama"
                            ? "Leave empty for the configured Ollama server, or use an approved keyless endpoint."
                            : "Enter the configured server URL or an approved keyless endpoint. Saved keys stay with the configured server."
                        }
                        disabled={baseUrlSaving}
                      />
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          className="rounded-xl"
                          onClick={() => void handleSaveBaseUrl()}
                          loading={baseUrlSaving}
                          disabled={providerSaving}
                        >
                          Save URL
                        </Button>
                        {(baseUrlDraft || aiModels?.base_url || settings.aiBaseUrl) && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="rounded-xl"
                            onClick={() => void handleResetBaseUrl()}
                            disabled={baseUrlSaving || providerSaving}
                          >
                            Reset
                          </Button>
                        )}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6 space-y-4">
                  <SectionHeader icon={Cpu} title="AI Model" noBorder />
                  <p
                    className="font-sans text-xs sm:text-sm leading-relaxed"
                    style={{ color: "var(--dim)" }}
                  >
                    {aiModels
                      ? `Provider: ${selectedProviderMeta.label}. Pick from the catalog or enter any custom model ID.`
                      : "Loading the provider's model list…"}
                  </p>

                  {aiModels?.stale && (
                    <p
                      className="font-sans text-xs leading-relaxed"
                      style={{ color: "var(--warn, #e8a85c)" }}
                    >
                      Could not reach {selectedProviderMeta.label} to list models
                      {aiModels.error ? ` (${aiModels.error})` : ""}. You can
                      still type any custom model ID below.
                    </p>
                  )}

                  <Select
                    label="Model"
                    // Driven by the server's `override`, not the persisted
                    // store copy — the store hydrates asynchronously and
                    // could briefly disagree with what the backend will
                    // actually use for the next AI call.
                    value={aiModels?.override ?? ""}
                    disabled={!aiModels || modelSaving}
                    onChange={(e) => handleModelChange(e.target.value)}
                    options={[
                      {
                        value: "",
                        label: aiModels
                          ? `Use server default (${aiModels.default})`
                          : "Use server default",
                      },
                      ...(aiModels?.override &&
                      !(aiModels.models ?? []).includes(aiModels.override)
                        ? [
                            {
                              value: aiModels.override,
                              label: `${aiModels.override} (custom)`,
                            },
                          ]
                        : []),
                      ...(aiModels?.models ?? []).map((m) => ({
                        value: m,
                        label: m,
                      })),
                    ]}
                  />

                  <div
                    className="pt-3 border-t space-y-2.5"
                    style={{ borderColor: "var(--pane-edge)" }}
                  >
                    <Input
                      label="Custom Model ID"
                      value={customModelDraft}
                      onChange={(e) => setCustomModelDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          if (customModelDraft.trim()) {
                            void handleModelChange(customModelDraft.trim());
                          }
                        }
                      }}
                      placeholder="Any model ID, e.g. gpt-4.1-mini, gpt-4o, o4-mini, llama3.2"
                      helperText="Works with newly released, fine-tuned, or local models not yet listed in the catalog."
                      disabled={modelSaving}
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        className="rounded-xl"
                        onClick={() =>
                          void handleModelChange(customModelDraft.trim())
                        }
                        loading={modelSaving}
                        disabled={!customModelDraft.trim()}
                      >
                        Apply Model
                      </Button>
                      {aiModels?.override && (
                        <Button
                          size="sm"
                          variant="outline"
                          className="rounded-xl"
                          onClick={() => void handleModelChange("")}
                          disabled={modelSaving}
                        >
                          Use server default
                        </Button>
                      )}
                    </div>
                  </div>
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6 space-y-3">
                  <SectionHeader icon={KeyRound} title="Provider API Key" noBorder />
                  <p className="font-sans text-xs sm:text-sm leading-relaxed" style={{ color: "var(--dim)" }}>
                    {selectedProviderMeta.keyOptional ? (
                      <>
                        API key is optional for{" "}
                        <span className="font-medium" style={{ color: "var(--fg-2)" }}>
                          {selectedProviderMeta.label}
                        </span>
                        . If your local Ollama or OpenAI-compatible server requires a bearer token, it is stored encrypted under{" "}
                        <code className="font-mono text-xs">{activeSecretKeyName}</code>.
                      </>
                    ) : (
                      <>
                        Stored encrypted on the server for{" "}
                        <code className="font-mono text-xs">{activeSecretKeyName}</code>. Leave unset to use the
                        key from the server&apos;s <code className="font-mono text-xs">.env</code>.
                      </>
                    )}
                  </p>

                  {apiKeySecret?.configured && (
                    <p className="font-sans text-xs leading-relaxed" style={{ color: "var(--dim)" }}>
                      {apiKeySecret.decryptable ? (
                        <>
                          Currently stored:{" "}
                          <code className="font-mono text-xs font-semibold" style={{ color: "var(--fg)" }}>
                            {apiKeySecret.masked}
                          </code>
                          {usingLegacySecretFallback && (
                            <span> (fallback from <code className="font-mono text-xs">{AI_PROVIDER_KEY}</code>)</span>
                          )}
                        </>
                      ) : (
                        // "set but unreadable" and "not set" need different
                        // fixes, so they are shown differently.
                        <span style={{ color: "var(--warn, #e8a85c)" }}>
                          A key is stored but cannot be decrypted — the server&apos;s
                          encryption key changed. Re-enter it below; meanwhile the{" "}
                          <code className="font-mono text-xs">.env</code> value is used.
                        </span>
                      )}
                    </p>
                  )}

                  <Input
                    type="password"
                    autoComplete="off"
                    placeholder={
                      apiKeySecret?.configured
                        ? "Enter a new key to replace the stored one"
                        : selectedProviderMeta.placeholder
                    }
                    value={apiKeyDraft}
                    disabled={keySaving}
                    onChange={(e) => setApiKeyDraft(e.target.value)}
                  />

                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      className="rounded-xl"
                      onClick={handleSaveKey}
                      disabled={keySaving || !apiKeyDraft.trim()}
                    >
                      {apiKeySecret?.configured ? "Replace key" : "Save key"}
                    </Button>
                    {apiKeySecret?.configured && (
                      <Button
                        size="sm"
                        variant="outline"
                        className="rounded-xl"
                        onClick={handleClearKey}
                        disabled={keySaving}
                      >
                        Clear
                      </Button>
                    )}
                  </div>
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6 space-y-4">
                  <SectionHeader icon={BarChart2} title="AI Usage" noBorder />

                  {!aiUsage ? (
                    <p className="font-sans text-xs" style={{ color: "var(--dim)" }}>
                      Loading usage…
                    </p>
                  ) : aiUsage.total_calls === 0 ? (
                    <p className="font-sans text-xs tabular-nums" style={{ color: "var(--dim)" }}>
                      No AI calls in the last {aiUsage.period_days} days.
                    </p>
                  ) : (
                    <>
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 font-sans">
                        <div
                          className="rounded-xl border p-3"
                          style={{
                            borderColor: "var(--pane-edge)",
                            background: "var(--pane-2)",
                          }}
                        >
                          <div className="text-[11px]" style={{ color: "var(--dim)" }}>
                            Calls
                          </div>
                          <div
                            className="text-base font-semibold tabular-nums mt-0.5"
                            style={{ color: "var(--fg)" }}
                          >
                            {aiUsage.total_calls.toLocaleString()}
                          </div>
                        </div>
                        <div
                          className="rounded-xl border p-3"
                          style={{
                            borderColor: "var(--pane-edge)",
                            background: "var(--pane-2)",
                          }}
                        >
                          <div className="text-[11px]" style={{ color: "var(--dim)" }}>
                            Input tokens
                          </div>
                          <div
                            className="text-base font-semibold tabular-nums mt-0.5"
                            style={{ color: "var(--fg)" }}
                          >
                            {aiUsage.total_input_tokens.toLocaleString()}
                          </div>
                        </div>
                        <div
                          className="rounded-xl border p-3"
                          style={{
                            borderColor: "var(--pane-edge)",
                            background: "var(--pane-2)",
                          }}
                        >
                          <div className="text-[11px]" style={{ color: "var(--dim)" }}>
                            Output tokens
                          </div>
                          <div
                            className="text-base font-semibold tabular-nums mt-0.5"
                            style={{ color: "var(--fg)" }}
                          >
                            {aiUsage.total_output_tokens.toLocaleString()}
                          </div>
                        </div>
                        {aiUsage.estimated_cost_usd !== null && (
                          <div
                            className="rounded-xl border p-3"
                            style={{
                              borderColor: "var(--pane-edge)",
                              background: "var(--pane-2)",
                            }}
                          >
                            <div className="text-[11px]" style={{ color: "var(--dim)" }}>
                              Est. cost
                            </div>
                            <div
                              className="text-base font-semibold tabular-nums mt-0.5"
                              style={{ color: "var(--fg)" }}
                            >
                              {formatUsd(aiUsage.estimated_cost_usd)}
                            </div>
                          </div>
                        )}
                      </div>

                      <div className="space-y-1 font-sans text-xs">
                        {aiUsage.by_model.map((m) => (
                          <div
                            key={m.model}
                            className="flex justify-between gap-3 py-2"
                            style={{ borderBottom: "1px dashed var(--pane-edge)" }}
                          >
                            <span className="truncate font-medium" style={{ color: "var(--fg)" }}>
                              {m.model}
                            </span>
                            <span className="tabular-nums shrink-0" style={{ color: "var(--dim)" }}>
                              {m.calls} {m.calls === 1 ? "call" : "calls"} ·{" "}
                              {m.estimated_cost_usd !== null
                                ? formatUsd(m.estimated_cost_usd)
                                : "no price"}
                            </span>
                          </div>
                        ))}
                      </div>

                      {/* Token counts are measured and exact. The cost is
                          derived, so its provenance is stated rather than
                          presented as fact. */}
                      <p className="font-sans text-xs leading-relaxed tabular-nums" style={{ color: "var(--dim)" }}>
                        Token counts are measured.
                        {aiUsage.by_model.some((m) => m.cost_source === "table")
                          ? ` Costs marked from the built-in table use prices as of ${aiUsage.prices_as_of}.`
                          : " Costs use the provider's own published prices."}
                      </p>

                      {aiUsage.models_missing_price.length > 0 && (
                        <p className="font-sans text-xs leading-relaxed" style={{ color: "var(--dim)" }}>
                          No price available for{" "}
                          {aiUsage.models_missing_price.join(", ")} — excluded
                          from the total.
                        </p>
                      )}
                    </>
                  )}
                </CardContent>
              </Card>

              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <div className="flex items-center justify-between gap-4">
                    <div>
                      <SectionHeader icon={Compass} title="Onboarding Tour" noBorder />
                      <p
                        className="font-sans text-xs sm:text-sm leading-relaxed"
                        style={{ color: "var(--dim)" }}
                      >
                        Replay the first-run walkthrough on your next visit.
                      </p>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      className="rounded-xl shrink-0"
                      onClick={handleRestartTour}
                    >
                      Restart tour
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </div>
          </TabPanel>

          <TabPanel value="about">
            <div className="space-y-6">
              <Card className="rounded-2xl">
                <CardContent className="p-6">
                  <div className="flex items-center gap-3.5 mb-6">
                    <div
                      className="p-3 rounded-xl"
                      style={{
                        background:
                          "linear-gradient(135deg, var(--accent), var(--accent-2))",
                      }}
                    >
                      <Shield size={24} style={{ color: "var(--void)" }} />
                    </div>
                    <div>
                      <h2
                        className="text-xl font-semibold"
                        style={{
                          fontFamily: "var(--display-font)",
                          fontStyle: "var(--display-style)",
                          color: "var(--fg)",
                        }}
                      >
                        Aegis
                      </h2>
                      <p className="font-sans text-sm" style={{ color: "var(--dim)" }}>
                        AI-Powered Financial Planning
                      </p>
                    </div>
                  </div>

                  <div className="space-y-1 font-sans text-xs sm:text-sm">
                    {[
                      // Sourced from package.json at build time rather than
                      // typed in here — a hardcoded literal had drifted to
                      // 1.0.0 while the repo shipped 1.2.0.
                      ["Version", APP_VERSION],
                      ["Frontend", "Next.js 15 + React 19 + shadcn/ui"],
                      ["Backend", "FastAPI + SQLAlchemy"],
                      // Read from the server rather than hardcoding a single vendor.
                      [
                        "AI Engine",
                        aiModels
                          ? `${aiModels.provider} · ${aiModels.current}`
                          : "loading…",
                      ],
                    ].map(([k, v]) => (
                      <div
                        key={k}
                        className="flex justify-between gap-4 py-2.5"
                        style={{ borderBottom: "1px dashed var(--pane-edge)" }}
                      >
                        <span style={{ color: "var(--dim)" }}>{k}</span>
                        <span className="font-medium tabular-nums" style={{ color: "var(--fg)" }}>
                          {v}
                        </span>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>

              <Card className="rounded-2xl" style={{ borderColor: "var(--bad)" }}>
                <CardContent className="p-6">
                  <SectionHeader icon={AlertTriangle} title="Danger Zone" danger />
                  <p
                    className="font-sans text-xs sm:text-sm mb-4 leading-relaxed"
                    style={{ color: "var(--dim)" }}
                  >
                    Reset all settings to their default values. This cannot be undone.
                  </p>
                  <Button
                    variant="destructive"
                    size="sm"
                    className="rounded-xl"
                    onClick={() => setShowReset(true)}
                  >
                    Reset All Settings
                  </Button>
                </CardContent>
              </Card>
            </div>
          </TabPanel>
        </Tabs>
      </motion.div>

      <Modal
        open={showReset}
        onClose={() => setShowReset(false)}
        title="Reset Settings"
        size="sm"
      >
        <ModalBody>
          <p className="text-sm font-sans leading-relaxed" style={{ color: "var(--dim)" }}>
            Are you sure you want to reset all settings to their default values?
          </p>
        </ModalBody>
        <ModalFooter>
          <Button variant="outline" className="rounded-xl" onClick={() => setShowReset(false)}>
            Cancel
          </Button>
          <Button variant="destructive" className="rounded-xl" onClick={handleReset}>
            Reset
          </Button>
        </ModalFooter>
      </Modal>
    </motion.div>
  );
}
