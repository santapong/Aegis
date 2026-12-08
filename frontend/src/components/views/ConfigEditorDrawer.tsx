"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Download, FileCode2, Plus, Save, ShieldCheck, XCircle } from "lucide-react";
import { APIError, viewsAPI } from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import type {
  MoneyViewResponse,
  MoneyViewValidateResponse,
} from "@/types/money-view";

const STARTER_YAML = `schema_version: 1
global_filters:
  date_range: 30d
  currency: USD
  categories: []
  exclude_categories: []
  tags: []
  transaction_type: all
category_groups: {}
layout:
  columns: 12
widgets:
  - id: total-expense
    title: Monthly Spending
    type: kpi_card
    span: 4
    query:
      metric: total_expense
      compare_previous: true
`;

interface ConfigEditorDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  activeSlug: string | null;
  onSaved: (view: MoneyViewResponse) => void;
  onCreated: (view: MoneyViewResponse) => void;
}

function slugifySuggestion(base: string): string {
  const cleaned = base
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 56);
  return cleaned ? `${cleaned}-copy` : "custom-view";
}

function triggerBlobDownload(filename: string, text: string, mime: string) {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function ConfigEditorDrawer({
  open,
  onOpenChange,
  activeSlug,
  onSaved,
  onCreated,
}: ConfigEditorDrawerProps) {
  const { toast } = useToast();
  const [format, setFormat] = useState<"yaml" | "json">("yaml");
  const [editorText, setEditorText] = useState(STARTER_YAML);
  const [title, setTitle] = useState("Custom Money View");
  const [newSlug, setNewSlug] = useState("custom-view");
  const [description, setDescription] = useState("");
  const [isDefault, setIsDefault] = useState(false);

  const [validation, setValidation] = useState<MoneyViewValidateResponse | null>(
    null,
  );
  const [actionError, setActionError] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [switchingFormat, setSwitchingFormat] = useState(false);
  const [downloading, setDownloading] = useState<"yaml" | "json" | null>(null);

  const { data: viewDetail, isLoading } = useQuery({
    queryKey: ["view", activeSlug],
    queryFn: () => viewsAPI.get(activeSlug!),
    enabled: open && Boolean(activeSlug),
  });

  useEffect(() => {
    if (!open) return;
    setValidation(null);
    setActionError(null);
    if (viewDetail) {
      setFormat("yaml");
      setEditorText(viewDetail.yaml);
      setTitle(viewDetail.title);
      setNewSlug(slugifySuggestion(viewDetail.slug));
      setDescription(viewDetail.description ?? "");
      setIsDefault(viewDetail.is_default);
    } else if (!activeSlug) {
      setFormat("yaml");
      setEditorText(STARTER_YAML);
      setTitle("Custom Money View");
      setNewSlug("custom-view");
      setDescription("");
      setIsDefault(false);
    }
  }, [open, viewDetail, activeSlug]);

  const handleSwitchFormat = async (target: "yaml" | "json") => {
    if (target === format) return;
    setActionError(null);
    setSwitchingFormat(true);
    try {
      const res = await viewsAPI.validate({ raw: editorText, format });
      setValidation(res);
      if (!res.valid) {
        toast.error(
          "Fix config errors before switching format",
          res.errors[0]?.message,
        );
        return;
      }
      if (target === "json" && res.config) {
        setEditorText(JSON.stringify(res.config, null, 2));
        setFormat("json");
      } else if (target === "yaml" && res.yaml) {
        setEditorText(res.yaml);
        setFormat("yaml");
      }
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not convert format";
      setActionError(msg);
      toast.error("Format conversion failed", msg);
    } finally {
      setSwitchingFormat(false);
    }
  };

  const handleValidate = async () => {
    setActionError(null);
    setValidating(true);
    try {
      const res = await viewsAPI.validate({ raw: editorText, format });
      setValidation(res);
      if (res.valid) {
        toast.success("Config is valid");
      } else {
        toast.error("Config validation failed", `${res.errors.length} issue(s)`);
      }
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Validation request failed";
      setActionError(msg);
      toast.error("Validation error", msg);
    } finally {
      setValidating(false);
    }
  };

  const handleSaveView = async () => {
    if (!activeSlug) return;
    setActionError(null);
    setSaving(true);
    try {
      const updated = await viewsAPI.update(activeSlug, {
        title: title.trim() || undefined,
        description: description.trim() || undefined,
        is_default: isDefault,
        raw: editorText,
        format,
      });
      toast.success(`Saved "${updated.title}"`);
      onSaved(updated);
      onOpenChange(false);
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not save view";
      setActionError(msg);
      toast.error("Save failed", msg);
    } finally {
      setSaving(false);
    }
  };

  const handleCreateNew = async () => {
    const cleanSlug = newSlug.trim().toLowerCase();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      setActionError("Please enter a title before creating a new view.");
      return;
    }
    if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(cleanSlug)) {
      setActionError(
        "Slug must start with a lowercase letter or digit and use only a-z, 0-9, - or _.",
      );
      return;
    }
    setActionError(null);
    setCreating(true);
    try {
      const created = await viewsAPI.importView({
        slug: cleanSlug,
        title: cleanTitle,
        description: description.trim() || undefined,
        is_default: isDefault,
        raw: editorText,
        format,
      });
      toast.success(`Created view "${created.title}"`);
      onCreated(created);
      onOpenChange(false);
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not create view";
      setActionError(msg);
      toast.error("Create failed", msg);
    } finally {
      setCreating(false);
    }
  };

  const handleDownload = async (targetFormat: "yaml" | "json") => {
    const baseName = activeSlug || newSlug.trim() || "money-view";
    const ext = targetFormat === "yaml" ? "yaml" : "json";
    const mime =
      targetFormat === "yaml" ? "application/x-yaml" : "application/json";

    setDownloading(targetFormat);
    try {
      let text = "";
      if (targetFormat === format && editorText.trim()) {
        text = editorText;
      } else {
        const res = await viewsAPI.validate({ raw: editorText, format });
        if (res.valid) {
          text =
            targetFormat === "yaml"
              ? (res.yaml ?? editorText)
              : JSON.stringify(res.config, null, 2);
        } else if (activeSlug) {
          text = await viewsAPI.exportText(activeSlug, targetFormat);
        } else {
          setValidation(res);
          toast.error("Fix config errors before downloading in the other format");
          return;
        }
      }
      triggerBlobDownload(`${baseName}.${ext}`, text, mime);
      toast.success(`Downloaded ${baseName}.${ext}`);
    } catch (err) {
      const msg =
        err instanceof APIError ? err.detail || err.message : "Download failed";
      toast.error("Download failed", msg);
    } finally {
      setDownloading(null);
    }
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full sm:max-w-2xl flex flex-col p-0 gap-0"
        style={{
          background: "var(--pane)",
          borderColor: "var(--pane-edge)",
        }}
      >
        <SheetHeader
          className="px-6 py-4 border-b"
          style={{ borderColor: "var(--pane-edge)" }}
        >
          <div className="flex items-center gap-2.5 pr-8">
            <span
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
              style={{
                background: "var(--accent-soft)",
                color: "var(--accent)",
              }}
              aria-hidden="true"
            >
              <FileCode2 size={16} />
            </span>
            <SheetTitle style={{ color: "var(--fg)" }}>
              Config Editor
            </SheetTitle>
            {activeSlug && (
              <Badge variant="outline" className="text-[11px] font-medium">
                {activeSlug}
              </Badge>
            )}
          </div>
          <SheetDescription style={{ color: "var(--dim)" }}>
            Edit the declarative YAML or JSON layout, validate against the
            schema, save changes, or fork into a new view.
          </SheetDescription>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-4">
          {isLoading && activeSlug ? (
            <p className="font-sans text-xs" style={{ color: "var(--dim)" }}>
              Loading view configuration…
            </p>
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Input
                  label="View Title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="My Money View"
                  className="rounded-xl"
                />
                <Input
                  label="Slug (for Create New View)"
                  value={newSlug}
                  onChange={(e) => setNewSlug(e.target.value)}
                  placeholder="my-money-view"
                  className="rounded-xl text-sm"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto] gap-3 items-end">
                <Input
                  label="Description (optional)"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="What this workspace tracks"
                  className="rounded-xl"
                />
                <label className="flex items-center gap-2 h-9 px-3.5 rounded-xl border text-xs font-medium cursor-pointer select-none"
                  style={{
                    borderColor: "var(--pane-edge)",
                    background: "var(--pane-2)",
                    color: "var(--fg-2)",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={isDefault}
                    onChange={(e) => setIsDefault(e.target.checked)}
                    className="accent-[var(--accent)]"
                  />
                  <span>Set as default</span>
                </label>
              </div>

              {/* Format Switcher + Status */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div
                  className="inline-flex rounded-xl p-1 border"
                  style={{
                    background: "var(--pane-2)",
                    borderColor: "var(--pane-edge)",
                  }}
                >
                  {(["yaml", "json"] as const).map((fmt) => {
                    const active = format === fmt;
                    return (
                      <button
                        key={fmt}
                        type="button"
                        disabled={switchingFormat}
                        onClick={() => handleSwitchFormat(fmt)}
                        className="px-3 py-1 rounded-lg font-sans text-xs font-medium uppercase transition-all"
                        style={{
                          background: active ? "var(--pane)" : "transparent",
                          color: active ? "var(--accent)" : "var(--dim)",
                          boxShadow: active
                            ? "0 1px 2px rgba(0,0,0,0.06)"
                            : "none",
                        }}
                      >
                        {fmt}
                      </button>
                    );
                  })}
                </div>

                {validation && (
                  <div>
                    {validation.valid ? (
                      <Badge variant="success" className="gap-1">
                        <CheckCircle2 size={12} /> Valid {format.toUpperCase()}
                      </Badge>
                    ) : (
                      <Badge variant="danger" className="gap-1 tabular-nums">
                        <XCircle size={12} /> {validation.errors.length} error
                        {validation.errors.length === 1 ? "" : "s"}
                      </Badge>
                    )}
                  </div>
                )}
              </div>

              <Textarea
                label={`${format.toUpperCase()} Configuration`}
                value={editorText}
                onChange={(e) => {
                  setEditorText(e.target.value);
                  if (validation) setValidation(null);
                }}
                spellCheck={false}
                className="font-mono text-xs min-h-[320px] leading-relaxed rounded-xl"
              />

              {actionError && (
                <div
                  className="rounded-xl border p-3.5 text-xs font-sans leading-relaxed"
                  style={{
                    borderColor: "var(--bad)",
                    background:
                      "color-mix(in oklab, var(--bad) 10%, transparent)",
                    color: "var(--bad)",
                  }}
                >
                  {actionError}
                </div>
              )}

              {validation && !validation.valid && validation.errors.length > 0 && (
                <div
                  className="rounded-xl border p-3.5 space-y-2"
                  style={{
                    borderColor: "var(--bad)",
                    background:
                      "color-mix(in oklab, var(--bad) 8%, transparent)",
                  }}
                >
                  <div
                    className="font-sans text-xs font-semibold"
                    style={{ color: "var(--bad)" }}
                  >
                    Schema validation errors
                  </div>
                  <ul className="space-y-1.5 font-sans text-xs">
                    {validation.errors.map((err, idx) => (
                      <li key={idx} style={{ color: "var(--fg)" }}>
                        <code
                          className="font-mono text-[11px] font-medium"
                          style={{ color: "var(--bad)" }}
                        >
                          {err.loc}
                        </code>
                        {": "}
                        {err.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div
          className="px-6 py-4 border-t flex flex-wrap items-center justify-between gap-2"
          style={{
            borderColor: "var(--pane-edge)",
            background: "var(--pane-2)",
          }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="rounded-xl"
              onClick={handleValidate}
              loading={validating}
              icon={<ShieldCheck size={14} />}
            >
              Validate
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="rounded-xl"
              onClick={() => handleDownload("yaml")}
              loading={downloading === "yaml"}
              icon={<Download size={14} />}
            >
              YAML
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="rounded-xl"
              onClick={() => handleDownload("json")}
              loading={downloading === "json"}
              icon={<Download size={14} />}
            >
              JSON
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="rounded-xl"
              onClick={handleCreateNew}
              loading={creating}
              icon={<Plus size={14} />}
            >
              Create New View
            </Button>
            {activeSlug && (
              <Button
                type="button"
                size="sm"
                className="rounded-xl"
                onClick={handleSaveView}
                loading={saving}
                icon={<Save size={14} />}
              >
                Save View
              </Button>
            )}
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
}
