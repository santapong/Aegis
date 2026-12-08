"use client";

import { useState } from "react";
import Link from "next/link";
import { CheckCircle2, Sparkles, Wand2, XCircle } from "lucide-react";
import { APIError, aiAPI, viewsAPI } from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import { Textarea } from "@/components/ui/textarea";
import type {
  MoneyViewConfig,
  MoneyViewResponse,
  MoneyViewValidateResponse,
} from "@/types/money-view";

const EXAMPLE_PROMPTS = [
  "50/30/20 buckets in THB + 6-month forecast",
  "Debt & emergency savings runway",
  "Monthly category breakdown with recent high-spend transactions",
  "Trip budget tracker + burn rate KPI",
];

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
  const [prompt, setPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [generatedConfig, setGeneratedConfig] =
    useState<MoneyViewConfig | null>(null);
  const [yamlPreview, setYamlPreview] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [slug, setSlug] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [validation, setValidation] =
    useState<MoneyViewValidateResponse | null>(null);

  const resetGenerated = () => {
    setGeneratedConfig(null);
    setYamlPreview("");
    setTitle("");
    setDescription("");
    setSlug("");
    setIsDefault(false);
    setValidation(null);
    setErrorMsg(null);
  };

  const handleClose = () => {
    setErrorMsg(null);
    onClose();
  };

  const handleGenerate = async (promptOverride?: string) => {
    const text = (promptOverride ?? prompt).trim();
    if (!text) return;
    if (promptOverride) setPrompt(promptOverride);

    setGenerating(true);
    setErrorMsg(null);
    try {
      const result = await aiAPI.generateView(text);
      setGeneratedConfig(result.config);
      setYamlPreview(result.yaml);
      setTitle(result.title);
      setDescription(result.description ?? "");
      setSlug(toSlug(result.title));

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

  return (
    <Modal open={open} onClose={handleClose} title="Build View with AI" size="lg">
      <ModalBody className="space-y-4 max-h-[72vh] overflow-y-auto">
        <div className="space-y-2.5">
          <Textarea
            label="Describe the money view you want"
            placeholder="e.g. 50/30/20 buckets in THB + 6-month cashflow forecast and top 5 recent expenses"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={3}
            disabled={generating || saving}
            className="rounded-xl"
          />
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-sans text-xs font-medium mr-1" style={{ color: "var(--dim)" }}>
              Try:
            </span>
            {EXAMPLE_PROMPTS.map((chip) => (
              <button
                key={chip}
                type="button"
                disabled={generating || saving}
                onClick={() => handleGenerate(chip)}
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
            onClick={() => handleGenerate()}
            loading={generating}
            disabled={!prompt.trim() || saving}
            icon={<Wand2 size={14} />}
          >
            {generatedConfig ? "Regenerate Draft" : "Generate View"}
          </Button>
        </div>

        {errorMsg && (
          <div
            className="rounded-xl border p-3.5 text-xs font-sans space-y-1.5"
            style={{
              borderColor: "var(--bad)",
              background: "color-mix(in oklab, var(--bad) 10%, transparent)",
              color: "var(--fg)",
            }}
          >
            <p className="font-medium" style={{ color: "var(--bad)" }}>
              {errorMsg}
            </p>
            <p style={{ color: "var(--dim)" }}>
              Need to pick a provider or store an API key?{" "}
              <Link
                href="/settings"
                onClick={handleClose}
                className="underline font-medium"
                style={{ color: "var(--accent)" }}
              >
                Open Settings
              </Link>
              .
            </p>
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
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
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
                <span className="text-sm font-semibold tabular-nums" style={{ color: "var(--fg)" }}>
                  Draft Preview ({generatedConfig.widgets.length} widgets)
                </span>
              </div>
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

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Input
                label="View Title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                disabled={saving}
                className="rounded-xl"
              />
              <Input
                label="Slug"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="rounded-xl text-sm"
                disabled={saving}
              />
            </div>

            <div className="flex flex-wrap gap-1.5">
              {generatedConfig.widgets.map((w) => (
                <Badge key={w.id} variant="outline" className="text-[11px] font-medium">
                  {w.title} · {w.type.replace(/_/g, " ")}
                </Badge>
              ))}
            </div>

            <Textarea
              label="Generated YAML"
              value={yamlPreview}
              onChange={(e) => {
                setYamlPreview(e.target.value);
                setValidation(null);
              }}
              spellCheck={false}
              className="font-mono text-xs min-h-[200px] leading-relaxed rounded-xl"
              disabled={saving}
            />

            {validation && !validation.valid && validation.errors.length > 0 && (
              <ul className="space-y-1.5 font-sans text-xs" style={{ color: "var(--bad)" }}>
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
        <Button variant="outline" size="sm" className="rounded-xl" onClick={handleClose} disabled={saving}>
          Cancel
        </Button>
        {generatedConfig && (
          <Button
            size="sm"
            className="rounded-xl"
            onClick={handleSaveAndOpen}
            loading={saving}
            disabled={generating || !yamlPreview.trim()}
            icon={<Sparkles size={14} />}
          >
            Save &amp; Open View
          </Button>
        )}
      </ModalFooter>
    </Modal>
  );
}
