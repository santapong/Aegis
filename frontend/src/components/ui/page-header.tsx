"use client";

import { ReactNode } from "react";

interface PageHeaderProps {
  /** Optional 3-letter monospace code (DSH, TXN, BDG…). Hidden in Horizon. */
  code?: string;
  /** Optional eyebrow/category label. */
  eyebrow?: string;
  title: string;
  subtitle?: ReactNode;
  action?: ReactNode;
}

/**
 * PageHeader — unified warm workspace page header with optional category pill,
 * crisp heading, muted subtitle, solid warm divider, and aligned action slot.
 */
export function PageHeader({ code, eyebrow, title, subtitle, action }: PageHeaderProps) {
  return (
    <div
      className="aegis-page-heading flex flex-wrap items-end justify-between gap-4 pb-5 mb-4"
      style={{ borderBottom: "1px solid var(--pane-edge)" }}
    >
      <div className="min-w-0">
        {eyebrow ? (
          <div
            className="aegis-opener-eyebrow inline-flex items-center gap-2 rounded-full px-2.5 py-0.5 mb-2 font-sans text-xs font-medium"
            style={{
              background: "var(--accent-soft)",
              color: "var(--fg-2)",
            }}
          >
            <span
              className="inline-block w-1.5 h-1.5 rounded-full shrink-0"
              style={{ background: "var(--accent)", boxShadow: "var(--hero-glow)" }}
            />
            <span>{eyebrow}</span>
          </div>
        ) : code ? (
          <div className="aegis-code mb-2">{code}</div>
        ) : null}
        <h1 className="aegis-opener-title text-2xl sm:text-[28px] font-semibold tracking-tight text-foreground">
          {title}
        </h1>
        {subtitle && (
          <p className="aegis-opener-sub mt-1.5 font-sans text-sm leading-relaxed" style={{ color: "var(--dim)" }}>
            {subtitle}
          </p>
        )}
      </div>
      {action && <div className="flex items-center gap-2 shrink-0">{action}</div>}
    </div>
  );
}
