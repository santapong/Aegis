"use client";

import { desktop } from "@/lib/desktop";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  ExternalLink,
  FileCode2,
  Layers,
  LayoutGrid,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { viewsAPI } from "@/lib/api";
import { useAppStore } from "@/stores/app-store";
import { PageHead } from "@/components/shell/page-head";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { WidgetCard } from "@/components/views/WidgetCard";
import { ConfigEditorDrawer } from "@/components/views/ConfigEditorDrawer";
import { PresetPicker } from "@/components/views/PresetPicker";
import { AIViewBuilderModal } from "@/components/views/AIViewBuilderModal";
import { cn } from "@/lib/utils";
import type {
  MoneyViewResponse,
  MoneyViewSummary,
  RenderedViewResponse,
} from "@/types/money-view";

const SPAN_CLASS: Record<number, string> = {
  4: "lg:col-span-4",
  6: "lg:col-span-6",
  8: "lg:col-span-8",
  12: "lg:col-span-12",
};

interface ViewRendererProps {
  view?: RenderedViewResponse | null;
  isLoading?: boolean;
  error?: Error | null;
  onRetry?: () => void;
}

export function ViewRenderer({
  view,
  isLoading = false,
  error = null,
  onRetry,
}: ViewRendererProps) {
  if (error) {
    return (
      <Card
        className="rounded-2xl"
        style={{
          background: "var(--pane)",
          borderColor: "var(--pane-edge)",
        }}
      >
        <CardContent className="p-8 flex flex-col items-center justify-center text-center gap-3">
          <div
            className="inline-flex h-10 w-10 items-center justify-center rounded-full"
            style={{
              background: "color-mix(in oklab, var(--bad) 12%, transparent)",
              color: "var(--bad)",
            }}
          >
            <AlertTriangle size={20} />
          </div>
          <div className="text-sm font-semibold" style={{ color: "var(--fg)" }}>
            Could not render view
          </div>
          <p className="text-xs max-w-md font-sans leading-relaxed" style={{ color: "var(--dim)" }}>
            {error.message || "An error occurred while rendering widgets."}
          </p>
          {onRetry && (
            <Button
              size="sm"
              variant="outline"
              className="rounded-xl"
              onClick={onRetry}
              icon={<RefreshCw size={14} />}
            >
              Retry
            </Button>
          )}
        </CardContent>
      </Card>
    );
  }

  if (isLoading) {
    return (
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {[4, 4, 4, 6, 6, 12].map((span, idx) => (
          <div key={idx} className={SPAN_CLASS[span] ?? "lg:col-span-6"}>
            <Skeleton height={span === 4 ? 140 : 280} />
          </div>
        ))}
      </div>
    );
  }

  if (!view || view.widgets.length === 0) {
    return (
      <Card
        className="rounded-2xl"
        style={{
          background: "var(--pane)",
          borderColor: "var(--pane-edge)",
        }}
      >
        <CardContent className="p-6">
          <EmptyState
            icon={LayoutGrid}
            title="This view has no widgets yet"
            description="Open Edit YAML to add widgets or apply a built-in preset."
          />
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {view.widgets.map((widget) => {
        const spanClass = SPAN_CLASS[widget.span] ?? "lg:col-span-6";
        return (
          <div key={widget.id} className={cn("min-w-0", spanClass)}>
            <WidgetCard widget={widget} />
          </div>
        );
      })}
    </div>
  );
}

export function MoneyViewWorkspace({ initialSlug }: { initialSlug?: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const toggleAIPanel = useAppStore((s) => s.toggleAIPanel);

  const [selectedSlug, setSelectedSlug] = useState<string | null>(
    initialSlug ?? null,
  );
  const [editorOpen, setEditorOpen] = useState(false);
  const [presetsOpen, setPresetsOpen] = useState(false);
  const [aiModalOpen, setAiModalOpen] = useState(false);

  useEffect(() => {
    if (initialSlug) {
      setSelectedSlug(initialSlug);
    }
  }, [initialSlug]);

  const {
    data: views = [],
    isLoading: viewsLoading,
    error: viewsError,
    refetch: refetchViews,
  } = useQuery<MoneyViewSummary[]>({
    queryKey: ["views"],
    queryFn: () => viewsAPI.list(),
  });

  const activeSlug = initialSlug
    ? initialSlug
    : (selectedSlug && views.some((v) => v.slug === selectedSlug)
        ? selectedSlug
        : views.find((v) => v.is_default)?.slug ?? views[0]?.slug) ?? null;

  const activeViewSummary =
    views.find((v) => v.slug === activeSlug) ?? null;

  const {
    data: renderedView,
    isLoading: renderLoading,
    isFetching: renderFetching,
    error: renderError,
    refetch: refetchRender,
  } = useQuery<RenderedViewResponse>({
    queryKey: ["view-render", activeSlug],
    queryFn: () => viewsAPI.render(activeSlug!),
    enabled: Boolean(activeSlug),
    // A posting, refund or budget change may have happened on another screen.
    refetchOnMount: "always",
    staleTime: 0,
  });

  const handleSelectSlug = (slug: string) => {
    setSelectedSlug(slug);
    if (initialSlug && slug !== initialSlug) {
      router.push(`/views/${encodeURIComponent(slug)}`);
    }
  };

  const invalidateViewCaches = async (slug?: string) => {
    await queryClient.invalidateQueries({ queryKey: ["views"] });
    if (slug) {
      await queryClient.invalidateQueries({ queryKey: ["view", slug] });
      await queryClient.invalidateQueries({ queryKey: ["view-render", slug] });
    } else {
      await queryClient.invalidateQueries({ queryKey: ["view-render"] });
    }
  };

  const handleViewSaved = async (updated: MoneyViewResponse) => {
    await invalidateViewCaches(updated.slug);
    setSelectedSlug(updated.slug);
  };

  const handleViewCreated = async (created: MoneyViewResponse) => {
    await invalidateViewCaches();
    handleSelectSlug(created.slug);
  };

  const handleViewDeleted = async (deletedSlug: string) => {
    await invalidateViewCaches();
    const remaining = views.filter((v) => v.slug !== deletedSlug);
    const fallbackSlug =
      remaining.find((v) => v.is_default)?.slug ?? remaining[0]?.slug ?? null;
    if (initialSlug) {
      if (fallbackSlug) {
        router.push(`/views/${encodeURIComponent(fallbackSlug)}`);
      } else {
        router.push("/");
      }
    } else {
      setSelectedSlug(fallbackSlug);
    }
  };

  const combinedError =
    (viewsError as Error | null) ?? (renderError as Error | null);

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      <PageHead
        eyebrow={
          <span className="normal-case tracking-normal font-sans text-xs font-medium">
            Money Workspace
          </span>
        }
        title={
          <span className="inline-flex flex-wrap items-center gap-2.5">
            <span>
              {renderedView?.title ?? activeViewSummary?.title ?? "Money Workspace"}
            </span>
            {renderedView?.currency && (
              <Badge
                variant="neutral"
                className="px-2.5 py-0.5 text-xs font-medium tabular-nums"
              >
                {renderedView.currency}
              </Badge>
            )}
          </span>
        }
        crumb={
          <span
            className="font-sans text-xs sm:text-sm tabular-nums"
            style={{ color: "var(--dim)" }}
          >
            {renderedView?.description ??
              activeViewSummary?.description ??
              (renderedView
                ? `${renderedView.date_range.start} → ${renderedView.date_range.end}`
                : "Config-driven money views over your recorded activity.")}
          </span>
        }
        actions={
          <>
            {activeSlug && (
              <Button
                variant="outline"
                size="sm"
                className="rounded-xl"
                onClick={() => refetchRender()}
                loading={renderFetching && !renderLoading}
                icon={<RefreshCw size={13} />}
              >
                Refresh
              </Button>
            )}
            {!desktop && <Button
              size="sm"
              className="rounded-xl"
              onClick={toggleAIPanel}
              data-tour-id="ai-advisor"
              icon={<Bot size={14} />}
            >
              AI Advisor
            </Button>}
          </>
        }
      />

      {/* View Tab Bar */}
      <div
        className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-2"
        style={{
          background: "var(--pane)",
          borderColor: "var(--pane-edge)",
        }}
      >
        <div
          className="flex flex-wrap items-center gap-1.5 min-w-0"
          role="tablist"
          aria-label="Saved money views"
        >
          {viewsLoading ? (
            <div className="flex items-center gap-2 px-2">
              <Skeleton width={96} height={32} />
              <Skeleton width={112} height={32} />
            </div>
          ) : views.length > 0 ? (
            views.map((view) => {
              const isActive = view.slug === activeSlug;
              return (
                <button
                  key={view.id}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  onClick={() => handleSelectSlug(view.slug)}
                  className={cn(
                    "inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-medium transition-all",
                    isActive
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "text-[var(--fg-2)] hover:text-[var(--fg)] hover:bg-[var(--pane-2)]"
                  )}
                >
                  <span className="truncate max-w-[180px]">{view.title}</span>
                  {view.is_default && (
                    <Badge
                      variant={isActive ? "outline" : "neutral"}
                      className={cn(
                        "px-1.5 py-0 text-[10px] font-medium",
                        isActive &&
                          "bg-primary-foreground/15 text-primary-foreground ring-primary-foreground/25"
                      )}
                    >
                      Default
                    </Badge>
                  )}
                </button>
              );
            })
          ) : (
            <span className="px-2.5 font-sans text-xs" style={{ color: "var(--dim)" }}>
              No saved views
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!desktop && !initialSlug && activeSlug && (
            <Link
              href={`/views/${encodeURIComponent(activeSlug)}`}
              className="inline-flex items-center gap-1.5 rounded-xl border px-3 h-8 text-xs font-sans font-medium transition-colors hover:bg-[var(--pane)]"
              style={{
                borderColor: "var(--pane-edge)",
                background: "var(--pane-2)",
                color: "var(--fg-2)",
              }}
              title={`Open /views/${activeSlug}`}
            >
              <ExternalLink size={12} />
              <span className="hidden sm:inline">/views/{activeSlug}</span>
            </Link>
          )}
          <Button
            size="sm"
            variant="outline"
            className="rounded-xl"
            onClick={() => setPresetsOpen(true)}
            icon={<Layers size={13} />}
          >
            Presets
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="rounded-xl"
            onClick={() => setEditorOpen(true)}
            icon={<FileCode2 size={13} />}
          >
            Edit YAML
          </Button>
          {!desktop && <Button
            size="sm"
            className="rounded-xl"
            onClick={() => setAiModalOpen(true)}
            icon={<Sparkles size={13} />}
          >
            Build with AI
          </Button>}
        </div>
      </div>

      {/* Main View Body */}
      {!viewsLoading && !viewsError && views.length === 0 && !initialSlug ? (
        <Card
          className="rounded-2xl"
          style={{
            background: "var(--pane)",
            borderColor: "var(--pane-edge)",
          }}
        >
          <CardContent className="p-8">
            <EmptyState
              icon={LayoutGrid}
              title="Create your first money view"
              description={desktop ? "Apply a preset or write a YAML configuration." : "Apply a curated preset, build one from plain English with AI, or write a YAML configuration."}
              action={
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    className="rounded-xl"
                    onClick={() => setPresetsOpen(true)}
                    icon={<Layers size={14} />}
                  >
                    Browse Presets
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="rounded-xl"
                    onClick={() => setEditorOpen(true)}
                    icon={<FileCode2 size={14} />}
                  >
                    Create YAML
                  </Button>
                  {!desktop && <Button
                    size="sm"
                    className="rounded-xl"
                    onClick={() => setAiModalOpen(true)}
                    icon={<Sparkles size={14} />}
                  >
                    Build with AI
                  </Button>}
                </div>
              }
            />
          </CardContent>
        </Card>
      ) : (
        <ViewRenderer
          view={renderedView}
          isLoading={renderLoading || (viewsLoading && !activeSlug)}
          error={combinedError}
          onRetry={() => {
            if (viewsError) void refetchViews();
            if (activeSlug) void refetchRender();
          }}
        />
      )}

      <ConfigEditorDrawer
        open={editorOpen}
        onOpenChange={setEditorOpen}
        activeSlug={activeSlug}
        onSaved={handleViewSaved}
        onCreated={handleViewCreated}
      />

      <PresetPicker
        open={presetsOpen}
        onClose={() => setPresetsOpen(false)}
        views={views}
        activeView={activeViewSummary}
        onApplied={handleViewCreated}
        onDeleted={handleViewDeleted}
      />

      {!desktop && <AIViewBuilderModal
        open={aiModalOpen}
        onClose={() => setAiModalOpen(false)}
        onCreated={handleViewCreated}
      />}
    </div>
  );
}
