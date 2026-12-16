import { lazy, Suspense, useEffect, useRef, useState, type ComponentType } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ArrowLeftRight, Banknote, CalendarDays, ChartColumn, ChartNoAxesGantt, ChevronLeft,
  ChevronRight, DatabaseBackup, FolderLock, HardDrive, House, Landmark, LayoutGrid, LockKeyhole,
  PiggyBank, Plane, Route, ShieldCheck, TrendingUp, Vault, Wallet, type LucideIcon } from "lucide-react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ToastContainer } from "@/components/ui/toast";
import { ThemeToggle } from "@/components/theme-toggle";
import { AegisMark } from "@/components/brand";
import { useAppStore } from "@/stores/app-store";
import { backup, lock, type Profile } from "./bridge";
import Link, { useLocation, useRouter } from "./navigation";
import Overview from "./overview";

const pages: Record<string, ComponentType> = {
  "/transactions": lazy(() => import("@/app/transactions/page")),
  "/reports": lazy(() => import("@/app/reports/page")),
  "/budgets": lazy(() => import("@/app/budgets/page")),
  "/savings": lazy(() => import("@/app/savings/page")),
  "/debts": lazy(() => import("@/app/debts/page")),
  "/plans": lazy(() => import("@/app/plans/page")),
  "/calendar": lazy(() => import("@/app/calendar/page")),
  "/gantt": lazy(() => import("@/app/gantt/page")),
  "/trips": lazy(() => import("@/app/trips/page")),
  "/trips/:id": lazy(() => import("@/app/trips/[id]/page")),
  "/investments": lazy(() => import("@/app/investments/page")),
  "/cashflow": lazy(() => import("@/components/cashflow/workspace")),
  "/views": lazy(() => import("@/app/(dashboard)/page")),
  "/views/:id": lazy(() => import("@/app/views/[slug]/page")),
};

const groups: [string, [string, string, LucideIcon][]][] = [
  ["Ledger", [["/", "Overview", House], ["/transactions", "Transactions", ArrowLeftRight],
    ["/budgets", "Budgets", Wallet], ["/reports", "Reports", ChartColumn], ["/views", "Money views", LayoutGrid]]],
  ["Money", [["/savings", "Savings", PiggyBank], ["/debts", "Debts", Banknote],
    ["/investments", "Investments", TrendingUp], ["/trips", "Trips", Plane]]],
  ["Planning", [["/calendar", "Calendar", CalendarDays], ["/plans", "Plans", Route],
    ["/gantt", "Timeline", ChartNoAxesGantt], ["/cashflow", "Cash planning", Landmark]]],
];

function Settings({ user }: { user: Profile }) {
  return <div className="d-settings">
    <h1>Vault & backups</h1>
    <section>
      <h2><Vault size={21} /> Personal vault</h2>
      <p>Amounts in your personal ledger use {user.currency}. The app stores the ledger, saved views and cash workspaces in an encrypted file on this device.</p>
      <code>~/.local/share/aegis-desktop/personal.aegis</code>
      <p>If you use a custom XDG data directory, look for the aegis-desktop folder there. The vault locks after 15 minutes of inactivity. Press <kbd>Ctrl</kbd> + <kbd>L</kbd> to lock it now.</p>
      <button className="d-secondary" onClick={lock}><LockKeyhole size={16} /> Lock vault</button>
    </section>
    <section>
      <h2><DatabaseBackup size={21} /> Encrypted backup</h2>
      <p>Save a separate .aegis copy somewhere you control, ideally on another drive. Use a new name for each backup. You’ll need the original passphrase to open it.</p>
      <button className="d-primary" onClick={backup}><HardDrive size={16} /> Save backup</button>
      <h3>Restore a copy</h3>
      <p>Lock the vault, choose “Restore from backup” and select a trusted .aegis file. Aegis verifies it and saves the old vault in the same data folder before switching. CSV and PDF files are readable exports and cannot restore your workspace.</p>
    </section>
    <section>
      <h2><ShieldCheck size={21} /> Using this edition</h2>
      <p>Transactions, budgets and reports share your personal ledger. Enter regular income and expenses in Transactions. For a separate forecast with account balances and future bills, choose Cash planning.</p>
      <p>Investment prices are manual. This offline edition has no bank sync, payment processing, AI services or remote sign-in. Back up before installing a new version.</p>
      <small>Aegis Desktop {process.env.NEXT_PUBLIC_APP_VERSION} · Linux</small>
    </section>
  </div>;
}

export default function Workspace({ user }: {user: Profile}) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 0, refetchOnWindowFocus: false, networkMode: "always" },
      mutations: { retry: false, networkMode: "always" },
    },
  }));
  const route = useLocation();
  const path = route.split("?")[0];
  const key = path.replace(/^(\/(?:views|trips))\/[^/]+$/, "$1/:id");
  const Page = pages[key];
  const router = useRouter();
  const [compact, setCompact] = useState(false);
  const theme = useAppStore(state => state.theme);
  const scroll = useRef<HTMLElement>(null);
  useEffect(() => {
    document.body.classList.toggle("theme-horizon-dark", theme === "horizon-dark");
    document.body.classList.toggle("theme-horizon", theme !== "horizon-dark");
  }, [theme]);
  useEffect(() => {
    scroll.current?.scrollTo({ top: 0 });
  }, [route, path, router]);
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!e.ctrlKey || e.altKey || e.metaKey) return;
      if (e.key === "l") { e.preventDefault(); lock(); }
      if (document.querySelector('[role="dialog"]')) return;
      if (e.key === "b") { e.preventDefault(); void backup(); }
      if (e.key === "1") { e.preventDefault(); router.push("/"); }
      if (e.key === "2") { e.preventDefault(); router.push("/transactions"); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router]);

  return <QueryClientProvider client={client}>
    <TooltipProvider>
      <div className={"d-workspace" + (compact ? " is-compact" : "")}>
        <aside className="d-rail">
          <header>
            <Link href="/" aria-label="Aegis home"><AegisMark size={32} /><span>aegis.</span></Link>
            <button onClick={() => setCompact(!compact)} aria-label={compact ? "Expand sidebar" : "Collapse sidebar"}>
              {compact ? <ChevronRight size={17} /> : <ChevronLeft size={17} />}</button>
          </header>
          <nav aria-label="Workspace">{groups.map(([title, links]) => <section key={title}>
            <h2>{title}</h2>
            {links.map(([href, label, Icon]) => <Link key={href} href={href} title={label} aria-label={label}
              aria-current={path === href || path.startsWith(href + "/") ? "page" : undefined}>
              <Icon size={17} strokeWidth={1.8} /><span>{label}</span>
            </Link>)}
          </section>)}</nav>
          <footer><Link href="/settings" aria-label="Vault and backups" title="Vault and backups"
            aria-current={path === "/settings" ? "page" : undefined}>
            <FolderLock size={17} /><span>Vault & backups</span>
          </Link></footer>
        </aside>
        <div className="d-body">
          <div className="d-tools">
            <span className="d-local"><ShieldCheck size={16} /> On this device <span>·</span> {user.currency}</span>
            <ThemeToggle />
            <button title="Save an encrypted backup (Ctrl+B)" onClick={backup}><DatabaseBackup size={16} /> Back up</button>
            <button title="Lock vault (Ctrl+L)" onClick={lock}><LockKeyhole size={15} /> Lock</button>
          </div>
          <main className="d-content" ref={scroll}>
            <Suspense fallback={<div className="d-wait" role="status">Loading…</div>}>
              {path === "/" ? <Overview currency={user.currency} /> : path === "/settings" ? <Settings user={user} />
                : Page ? <Page key={path}/> : <Link href="/">Return to your overview</Link>}
            </Suspense>
          </main>
        </div>
      </div>
      <ToastContainer />
    </TooltipProvider>
  </QueryClientProvider>;
}
