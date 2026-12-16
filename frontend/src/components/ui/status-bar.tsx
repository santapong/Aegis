"use client";

import Link from "next/link";

/** Navigation hints only. No invented connectivity, latency or financial data. */
export function StatusBar() {
  return (
    <div
      className="aegis-status relative z-[1] flex h-8 shrink-0 items-center gap-3 px-4 font-sans text-xs"
      aria-label="Workspace shortcuts"
      style={{
        background: "var(--pane)",
        borderTop: "1px solid var(--pane-edge)",
        color: "var(--dim)",
      }}
    >
      <span className="truncate font-medium" style={{ color: "var(--fg-2)" }}>
        Aegis <span className="font-normal" style={{ color: "var(--dim)" }}>· Room to look ahead</span>
      </span>
      <span className="ml-auto flex items-center gap-4 shrink-0">
        <Link
          href="/docs"
          className="transition-colors hover:text-foreground"
          style={{ color: "var(--dim)" }}
        >
          Help &amp; guides
        </Link>
        <span className="hidden md:inline-flex items-center gap-1.5" style={{ color: "var(--dim)" }}>
          <kbd className="aegis-kbd rounded-md px-1.5 py-0.5 text-[10px] font-medium">?</kbd>
          <span>Shortcuts</span>
        </span>
      </span>
    </div>
  );
}
