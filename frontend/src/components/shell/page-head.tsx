import { cn } from "@/lib/utils";

interface PageHeadProps {
  eyebrow?: React.ReactNode;
  title: React.ReactNode;
  crumb?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

/**
 * PageHead — unified workspace page header: optional category pill/label ->
 * crisp title -> optional subtitle/crumb -> aligned action slot.
 */
export function PageHead({ eyebrow, title, crumb, actions, className }: PageHeadProps) {
  return (
    <header
      className={cn(
        "page-head flex flex-wrap items-end justify-between gap-4 pb-5 mb-4",
        className
      )}
      style={{ borderBottom: "1px solid var(--pane-edge)" }}
    >
      <div className="flex flex-col min-w-0">
        {eyebrow && (
          <div
            className="eyebrow inline-flex items-center gap-2 self-start rounded-full px-2.5 py-0.5 mb-2 font-sans text-xs font-medium"
            style={{
              background: "var(--accent-soft)",
              color: "var(--fg-2)",
            }}
          >
            <span className="pip w-1.5 h-1.5 rounded-full shrink-0" />
            <span>{eyebrow}</span>
          </div>
        )}
        <h1 className="text-2xl sm:text-[28px] font-semibold tracking-tight text-foreground">
          {title}
        </h1>
        {crumb && (
          <div className="crumb mt-1.5 font-sans text-sm leading-relaxed" style={{ color: "var(--dim)" }}>
            {crumb}
          </div>
        )}
      </div>
      {actions && <div className="head-actions flex items-center gap-2 shrink-0">{actions}</div>}
    </header>
  );
}
