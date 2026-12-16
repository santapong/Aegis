"use client";

import Link from "next/link";
import { AegisBrand } from "@/components/brand";
import { useAuthStore } from "@/stores/auth-store";

/**
 * Top bar for OPEN_APP_PAGES (changelog) — routes reachable without
 * login but rendered outside the Sidebar/StatusBar shell for signed-out
 * visitors (see AuthGate). Signed-in visitors already have the sidebar for
 * navigation, so this renders nothing for them.
 */
export function PublicPageHeader() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  if (isAuthenticated) return null;

  return (
    <div data-theme="horizon-changelog" className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 px-4 py-3 md:px-6 border-b border-border bg-background/80 backdrop-blur">
      <Link href="/landing" className="font-mono text-sm font-semibold tracking-wide">
        <AegisBrand />
      </Link>
      <nav aria-label="Public pages" className="flex flex-wrap items-center gap-4 whitespace-nowrap text-sm">
        <Link href="/docs" className="text-muted-foreground hover:text-foreground transition-colors">
          Docs
        </Link>
        <Link href="/changelog" className="text-muted-foreground hover:text-foreground transition-colors">
          Changelog
        </Link>
        <Link href="/login" className="text-muted-foreground hover:text-foreground transition-colors">
          Sign in
        </Link>
      </nav>
    </div>
  );
}
