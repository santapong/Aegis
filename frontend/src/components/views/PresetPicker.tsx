"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Layers, Sparkles, Trash2 } from "lucide-react";
import { APIError, viewsAPI } from "@/lib/api";
import { useToast } from "@/hooks/use-toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal, ModalBody, ModalFooter } from "@/components/ui/modal";
import type {
  MoneyViewResponse,
  MoneyViewSummary,
  ViewPresetResponse,
} from "@/types/money-view";

interface PresetPickerProps {
  open: boolean;
  onClose: () => void;
  views: MoneyViewSummary[];
  activeView: MoneyViewSummary | null;
  onApplied: (view: MoneyViewResponse) => void;
  onDeleted: (deletedSlug: string) => void;
}

export function PresetPicker({
  open,
  onClose,
  views,
  activeView,
  onApplied,
  onDeleted,
}: PresetPickerProps) {
  const { toast } = useToast();
  const [applyingId, setApplyingId] = useState<string | null>(null);
  const [setAsDefault, setSetAsDefault] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const {
    data: presets,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ["view-presets"],
    queryFn: () => viewsAPI.presets(),
    enabled: open,
  });

  const canDeleteActive =
    Boolean(activeView) && views.length > 1 && !activeView?.is_default;

  const handleApply = async (preset: ViewPresetResponse) => {
    setApplyingId(preset.id);
    try {
      const taken = new Set(views.map((view) => view.slug));
      let slug = preset.slug;
      for (let n = 2; taken.has(slug); n++) slug = preset.slug + "-" + n;
      const applied = await viewsAPI.applyPreset(preset.id, { slug, set_default: setAsDefault });
      toast.success(`Applied preset "${applied.title}"`);
      onApplied(applied);
      onClose();
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not apply preset";
      toast.error("Preset apply failed", msg);
    } finally {
      setApplyingId(null);
    }
  };

  const handleDeleteCurrent = async () => {
    if (!activeView || !canDeleteActive) return;
    setDeleting(true);
    try {
      await viewsAPI.remove(activeView.slug);
      toast.success(`Deleted view "${activeView.title}"`);
      onDeleted(activeView.slug);
      onClose();
    } catch (err) {
      const msg =
        err instanceof APIError
          ? err.detail || err.message
          : "Could not delete view";
      toast.error("Delete failed", msg);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="View Presets & Management"
      size="lg"
    >
      <ModalBody className="space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs font-sans leading-relaxed" style={{ color: "var(--dim)" }}>
            Start from a curated financial layout or manage your current custom
            view.
          </p>
          <label
            className="flex items-center gap-2 text-xs font-sans font-medium cursor-pointer select-none"
            style={{ color: "var(--fg-2)" }}
          >
            <input
              type="checkbox"
              checked={setAsDefault}
              onChange={(e) => setSetAsDefault(e.target.checked)}
              className="accent-[var(--accent)]"
            />
            <span>Set applied preset as default</span>
          </label>
        </div>

        {isLoading ? (
          <div className="space-y-3">
            {[0, 1, 2].map((idx) => (
              <div
                key={idx}
                className="h-24 rounded-2xl border animate-pulse"
                style={{
                  borderColor: "var(--pane-edge)",
                  background: "var(--pane-2)",
                }}
              />
            ))}
          </div>
        ) : error ? (
          <div
            className="rounded-2xl border p-4 text-xs font-sans space-y-2.5"
            style={{
              borderColor: "var(--bad)",
              background: "var(--pane-2)",
              color: "var(--fg)",
            }}
          >
            <p>Could not load presets.</p>
            <Button
              size="sm"
              variant="outline"
              className="rounded-xl"
              onClick={() => refetch()}
            >
              Retry
            </Button>
          </div>
        ) : presets && presets.length > 0 ? (
          <div className="space-y-3">
            {presets.map((preset) => {
              const range =
                typeof preset.config.global_filters.date_range === "string"
                  ? preset.config.global_filters.date_range
                  : `${preset.config.global_filters.date_range.start} → ${preset.config.global_filters.date_range.end}`;

              return (
                <div
                  key={preset.id}
                  className="rounded-2xl border p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 transition-colors hover:border-[var(--pane-edge-2)]"
                  style={{
                    borderColor: "var(--pane-edge)",
                    background: "var(--pane-2)",
                  }}
                >
                  <div className="space-y-1.5 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg"
                        style={{
                          background: "var(--accent-soft)",
                          color: "var(--accent)",
                        }}
                        aria-hidden="true"
                      >
                        <Layers size={14} />
                      </span>
                      <h4
                        className="text-sm font-semibold"
                        style={{ color: "var(--fg)" }}
                      >
                        {preset.title}
                      </h4>
                      <Badge variant="outline" className="text-[11px] font-medium">
                        {preset.slug}
                      </Badge>
                    </div>
                    <p className="text-xs font-sans leading-relaxed" style={{ color: "var(--dim)" }}>
                      {preset.description}
                    </p>
                    <div
                      className="flex flex-wrap items-center gap-2 font-sans text-xs tabular-nums"
                      style={{ color: "var(--fg-2)" }}
                    >
                      <span>{preset.config.widgets.length} widgets</span>
                      <span aria-hidden="true">·</span>
                      <span>Range {range}</span>
                      {preset.config.global_filters.currency && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span>{preset.config.global_filters.currency}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <Button
                    size="sm"
                    onClick={() => handleApply(preset)}
                    loading={applyingId === preset.id}
                    disabled={applyingId !== null && applyingId !== preset.id}
                    icon={<Sparkles size={13} />}
                    className="shrink-0 rounded-xl"
                  >
                    Apply Preset
                  </Button>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-xs font-sans py-4" style={{ color: "var(--dim)" }}>
            No presets available.
          </p>
        )}

        {canDeleteActive && activeView && (
          <div
            className="rounded-2xl border p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            style={{
              borderColor: "color-mix(in oklab, var(--bad) 45%, transparent)",
              background: "color-mix(in oklab, var(--bad) 7%, transparent)",
            }}
          >
            <div className="space-y-1">
              <div
                className="text-xs font-semibold"
                style={{ color: "var(--fg)" }}
              >
                Delete active custom view ({activeView.title})
              </div>
              <p className="text-xs font-sans leading-relaxed" style={{ color: "var(--dim)" }}>
                Removes{" "}
                <span className="font-medium" style={{ color: "var(--fg)" }}>
                  {activeView.slug}
                </span>{" "}
                from your saved workspace views. Your underlying financial
                records are untouched.
              </p>
            </div>
            <Button
              size="sm"
              variant="destructive"
              onClick={handleDeleteCurrent}
              loading={deleting}
              icon={<Trash2 size={13} />}
              className="shrink-0 rounded-xl"
            >
              Delete Custom View
            </Button>
          </div>
        )}
      </ModalBody>
      <ModalFooter>
        <Button variant="outline" size="sm" className="rounded-xl" onClick={onClose}>
          Close
        </Button>
      </ModalFooter>
    </Modal>
  );
}
