"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import { cn } from "@/lib/utils";
import { capabilitiesAPI } from "@/lib/api";
import { useAppStore } from "@/stores/app-store";
import { useAuthStore } from "@/stores/auth-store";
import {
  Bot,
  Settings,
  PanelLeftClose,
  PanelLeft,
  Menu,
  LogOut,
  LayoutDashboard,
  ArrowLeftRight,
  BarChart3,
  Wallet,
  PiggyBank,
  TrendingUp,
  Banknote,
  Calendar as CalendarIcon,
  GanttChartSquare,
  Plane,
  Sparkles,
  BookOpen,
  Compass,
  ChevronDown,
  type LucideIcon,
} from "lucide-react";
import { ThemeToggle } from "@/components/theme-toggle";
import { AegisMark } from "@/components/brand";

function BrandMark({ size = 28 }: { size?: number }) {
  return <AegisMark size={size} />;
}

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  tourId?: string;
}

interface NavCluster {
  label: string;
  items: NavItem[];
}

/**
 * Four navigation clusters — Overview, Money, Plan, System.
 */
const STATIC_CLUSTERS: NavCluster[] = [
  {
    label: "Money",
    items: [
      { href: "/budgets", label: "Budgets", icon: Wallet, tourId: "sidebar-budgets" },
      { href: "/savings", label: "Savings", icon: PiggyBank },
      { href: "/investments", label: "Investments", icon: TrendingUp },
      { href: "/debts", label: "Debts", icon: Banknote },
    ],
  },
  {
    label: "Plan",
    items: [
      { href: "/calendar", label: "Calendar", icon: CalendarIcon },
      { href: "/gantt", label: "Gantt", icon: GanttChartSquare },
      { href: "/trips", label: "Trips", icon: Plane },
      { href: "/plans", label: "Scenarios", icon: Sparkles },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/docs", label: "Docs", icon: BookOpen },
      { href: "/settings", label: "Settings", icon: Settings },
      { href: "/welcome", label: "Onboarding", icon: Compass },
    ],
  },
];

function buildOverviewCluster(
  cashflowWorkspaces: boolean,
  financeLedger: boolean,
): NavCluster {
  const dashboardItem: NavItem = {
    href: "/",
    label: "Dashboard",
    icon: LayoutDashboard,
    tourId: "sidebar-dashboard",
  };
  const transactionsItem: NavItem = {
    href: "/transactions",
    label: financeLedger ? "Unassigned records" : "Transactions",
    icon: ArrowLeftRight,
    tourId: "sidebar-transactions",
  };
  const reportsItem: NavItem = {
    href: "/reports",
    label: "Reports",
    icon: BarChart3,
  };
  const cashflowItem: NavItem = {
    href: "/cashflow",
    label: "Cash planning",
    icon: Wallet,
  };
  const accountsItem: NavItem = {
    href: "/accounts",
    label: "Tracked accounts",
    icon: Wallet,
  };
  const reviewItem: NavItem = {
    href: "/review",
    label: "Review & activity",
    icon: ArrowLeftRight,
  };

  if (financeLedger) {
    return {
      label: "Overview",
      items: [
        ...(cashflowWorkspaces ? [cashflowItem] : []),
        accountsItem,
        reviewItem,
        dashboardItem,
        transactionsItem,
        reportsItem,
      ],
    };
  }

  return {
    label: "Overview",
    items: [
      dashboardItem,
      transactionsItem,
      reportsItem,
      ...(cashflowWorkspaces ? [cashflowItem] : []),
    ],
  };
}

export function Sidebar() {
  const pathname = usePathname();
  // Discrete selectors — subscribing to the whole store re-renders the
  // sidebar (with motion + sparklines) on every unrelated state change.
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const toggleSidebar = useAppStore((s) => s.toggleSidebar);
  const collapsedClusters = useAppStore((s) => s.collapsedClusters);
  const toggleCluster = useAppStore((s) => s.toggleCluster);
  const toggleAIPanel = useAppStore((s) => s.toggleAIPanel);
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);

  const { data: capabilities } = useQuery({
    queryKey: ["capabilities"],
    queryFn: () => capabilitiesAPI.get(),
    staleTime: 60_000,
  });

  const clusters = useMemo(
    () => [
      buildOverviewCluster(
        capabilities?.cashflow_workspaces === true,
        capabilities?.finance_ledger === true,
      ),
      ...STATIC_CLUSTERS,
    ],
    [capabilities?.cashflow_workspaces, capabilities?.finance_ledger],
  );

  useEffect(() => {
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      useAppStore.setState({ sidebarOpen: false });
    }
  }, [pathname]);

  return (
    <>
      {/* Mobile header */}
      <div
        className="lg:hidden fixed top-0 left-0 right-0 z-40 flex items-center justify-between px-4 py-3 border-b"
        style={{
          background: "color-mix(in oklab, var(--void) 92%, transparent)",
          borderColor: "var(--pane-edge)",
          backdropFilter: "blur(16px)",
        }}
      >
        <button
          type="button"
          onClick={toggleSidebar}
          className="p-2 rounded-xl transition-colors hover:bg-[var(--pane-2)]"
          style={{ color: "var(--fg-2)" }}
          aria-label="Open navigation"
        >
          <Menu size={20} />
        </button>
        <div className="flex items-center gap-2">
          <BrandMark size={24} />
          <span className="text-[15px] font-semibold tracking-tight" style={{ color: "var(--fg)" }}>
            Aegis
          </span>
        </div>
        <div className="flex items-center gap-1">
          <ThemeToggle />
          <button
            type="button"
            onClick={toggleAIPanel}
            data-tour-id="ai-advisor"
            className="p-2 rounded-xl transition-colors hover:bg-[var(--pane-2)]"
            style={{ color: "var(--fg-2)" }}
            aria-label="Open AI advisor"
          >
            <Bot size={20} />
          </button>
        </div>
      </div>

      <AnimatePresence>
        {sidebarOpen && (
          <motion.div
            className="lg:hidden fixed inset-0 bg-black/60 backdrop-blur-sm z-40"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={toggleSidebar}
          />
        )}
      </AnimatePresence>

      <aside
        className={cn(
          "aegis-sidebar h-screen min-h-0 overflow-hidden flex flex-col transition-all duration-300 z-50",
          "fixed lg:relative",
          sidebarOpen ? "w-[260px] translate-x-0" : "w-[68px] -translate-x-full lg:translate-x-0"
        )}
        style={{
          borderRight: "1px solid var(--pane-edge)",
          background:
            "linear-gradient(180deg, color-mix(in oklab, var(--void) 88%, transparent), color-mix(in oklab, var(--void) 70%, transparent))",
          backdropFilter: "blur(20px)",
          WebkitBackdropFilter: "blur(20px)",
        }}
      >
        {/* Brand block */}
        <div
          className="flex shrink-0 items-center justify-between px-4 pt-4 pb-3.5"
          style={{ borderBottom: "1px solid var(--pane-edge)" }}
        >
          {sidebarOpen ? (
            <div className="flex items-center gap-2.5 min-w-0">
              <BrandMark size={28} />
              <div className="min-w-0 leading-tight">
                <div
                  className="text-[16px] font-semibold tracking-tight truncate"
                  style={{ color: "var(--fg)" }}
                >
                  Aegis
                </div>
                <div
                  className="text-[11px] font-medium truncate"
                  style={{ color: "var(--dim)" }}
                >
                  Personal Financial OS
                </div>
              </div>
            </div>
          ) : (
            <div className="mx-auto">
              <BrandMark size={24} />
            </div>
          )}
          {sidebarOpen && (
            <button
              type="button"
              onClick={toggleSidebar}
              className="p-1.5 rounded-lg transition-colors hover:bg-[var(--pane-2)] shrink-0"
              style={{ color: "var(--dim)" }}
              aria-label="Collapse sidebar"
            >
              <PanelLeftClose size={16} />
            </button>
          )}
        </div>

        {!sidebarOpen && (
          <button
            type="button"
            onClick={toggleSidebar}
            className="mx-auto my-2 p-1.5 rounded-lg transition-colors hover:bg-[var(--pane-2)] shrink-0"
            style={{ color: "var(--dim)" }}
            aria-label="Expand sidebar"
          >
            <PanelLeft size={16} />
          </button>
        )}

        <nav className="min-h-0 flex-1 px-3 py-4 overflow-y-auto flex flex-col gap-5">
          {clusters.map((cluster) => {
            // A collapsed cluster stays open while it holds the active route,
            // so the current location is never hidden from the user.
            const isRouteActive = (href: string) =>
              href === "/"
                ? pathname === "/" || pathname.startsWith("/views/")
                : pathname === href;
            const hasActive = cluster.items.some((i) => isRouteActive(i.href));
            const collapsed =
              sidebarOpen && !hasActive && collapsedClusters.includes(cluster.label);
            return (
              <div key={cluster.label} className="flex flex-col gap-1">
                {sidebarOpen && (
                  <button
                    type="button"
                    onClick={() => toggleCluster(cluster.label)}
                    aria-expanded={!collapsed}
                    className="flex items-center justify-between px-3 pb-1.5 font-sans text-[11px] font-medium tracking-wide transition-colors hover:text-foreground"
                    style={{ color: "var(--dim)" }}
                  >
                    <span>{cluster.label}</span>
                    <ChevronDown
                      size={12}
                      style={{
                        transition: "transform 0.2s",
                        transform: collapsed ? "rotate(-90deg)" : "none",
                      }}
                    />
                  </button>
                )}
                {!collapsed && (
                  <div className="flex flex-col gap-0.5">
                    {cluster.items.map((item) => {
                      const Icon = item.icon;
                      const isActive = isRouteActive(item.href);
                      return (
                        <Link
                          key={item.href}
                          href={item.href}
                          aria-current={isActive ? "page" : undefined}
                          data-tour-id={item.tourId}
                          title={!sidebarOpen ? item.label : undefined}
                          className={cn(
                            "group relative flex items-center rounded-xl text-[13.5px] font-medium transition-colors",
                            sidebarOpen ? "gap-3 px-3 py-2.5" : "justify-center px-2 py-2.5",
                            !isActive && "hover:bg-[var(--pane-2)]"
                          )}
                          style={{
                            color: isActive ? "var(--accent)" : "var(--fg-2)",
                            background: isActive ? "var(--h-selected, var(--accent-soft))" : undefined,
                          }}
                        >
                          {isActive && (
                            <span
                              aria-hidden
                              className="absolute left-1 top-2.5 bottom-2.5 w-[2.5px] rounded-full"
                              style={{
                                background: "var(--accent)",
                                boxShadow: "var(--hero-glow)",
                              }}
                            />
                          )}
                          <Icon
                            size={16}
                            className="shrink-0"
                            style={{ color: isActive ? "var(--accent)" : "var(--dim)" }}
                          />
                          {sidebarOpen && (
                            <span className="flex-1 truncate" style={{ color: "inherit" }}>
                              {item.label}
                            </span>
                          )}
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <div
          className="shrink-0 p-3 space-y-1"
          style={{ borderTop: "1px solid var(--pane-edge)" }}
        >
          <div className={cn("flex items-center py-1", sidebarOpen ? "justify-between px-2" : "justify-center")}>
            {sidebarOpen && (
              <span className="text-xs font-medium" style={{ color: "var(--dim)" }}>
                Appearance
              </span>
            )}
            <ThemeToggle />
          </div>
          <button
            type="button"
            onClick={toggleAIPanel}
            data-tour-id="ai-advisor"
            aria-label={!sidebarOpen ? "AI advisor" : undefined}
            className={cn(
              "w-full flex items-center rounded-xl text-left text-[13px] font-medium transition-colors hover:bg-[var(--pane-2)]",
              sidebarOpen ? "gap-3 px-3 py-2" : "justify-center px-2 py-2"
            )}
            style={{ color: "var(--accent)" }}
          >
            <Bot size={16} className="shrink-0" />
            {sidebarOpen && <span className="truncate">AI Advisor</span>}
          </button>

          {user && (
            <>
              <div className="my-1.5" style={{ borderTop: "1px solid var(--pane-edge)" }} />
              <div className={cn("flex items-center py-1.5", sidebarOpen ? "gap-2.5 px-2" : "justify-center")}>
                <div
                  className="flex h-8 w-8 items-center justify-center rounded-full text-xs font-semibold shrink-0"
                  style={{
                    background: "var(--h-selected, var(--accent-soft))",
                    color: "var(--accent)",
                  }}
                >
                  {user.username.charAt(0).toUpperCase()}
                </div>
                {sidebarOpen && (
                  <div className="flex-1 min-w-0 leading-tight">
                    <p className="text-[13px] font-medium truncate" style={{ color: "var(--fg)" }}>
                      {user.username}
                    </p>
                    <p className="text-[11px] truncate" style={{ color: "var(--dim)" }}>
                      {user.email}
                    </p>
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={logout}
                aria-label={!sidebarOpen ? "Sign out" : undefined}
                className={cn(
                  "w-full flex items-center rounded-xl text-left text-[13px] font-medium transition-colors hover:bg-[var(--pane-2)]",
                  sidebarOpen ? "gap-3 px-3 py-2" : "justify-center px-2 py-2"
                )}
                style={{ color: "var(--dim)" }}
              >
                <LogOut size={16} className="shrink-0" />
                {sidebarOpen && <span className="truncate">Sign out</span>}
              </button>
            </>
          )}
        </div>
      </aside>
    </>
  );
}
