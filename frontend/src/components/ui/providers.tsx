"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, useEffect, useRef } from "react";
import { useAppStore, COSMIC_THEMES, type CosmicTheme } from "@/stores/app-store";
import { ToastContainer } from "./toast";
import { TooltipProvider } from "./tooltip";
import { useAuthStore } from "@/stores/auth-store";
import { GlobalShortcuts } from "@/components/global-shortcuts";
import { OnboardingTour } from "@/components/onboarding-tour";

/**
 * ThemeSync — writes the current cosmic theme as a `.theme-{name}` class on
 * <body>. Removes any previously-applied cosmic theme classes first to avoid
 * stacking when the user switches.
 */
function ThemeSync() {
  const theme = useAppStore((s) => s.theme);

  useEffect(() => {
    const body = document.body;
    COSMIC_THEMES.forEach((t: CosmicTheme) => {
      body.classList.remove(`theme-${t}`);
    });
    // Also strip legacy `.dark` from <html> in case it's persisted from v1.
    document.documentElement.classList.remove("dark");
    body.classList.add(`theme-${theme}`);
  }, [theme]);

  return null;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // 60 s matches the backend cache TTL (`CACHE_DEFAULT_TTL`).
            // With these aligned, a cached BE read is never refetched
            // by the FE before its cache window closes — saves a hot
            // round-trip per dashboard mount.
            staleTime: 60_000,
            // The dashboard hits 6 endpoints; refetch-on-focus turned
            // every tab-flip into a 6× refetch storm. Mutations
            // already invalidate the relevant scopes, so stale data
            // on focus is rare and the cost saved is large.
            refetchOnWindowFocus: false,
            retry: 1,
          },
        },
      })
  );

  const userId = useAuthStore((s) => s.user?.id);
  const priorUser = useRef(userId);
  useEffect(() => {
    if (priorUser.current !== undefined && priorUser.current !== userId) queryClient.clear();
    priorUser.current = userId;
  }, [userId, queryClient]);

  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={300}>
        <ThemeSync />
        <GlobalShortcuts />
        <OnboardingTour />
        {children}
        <ToastContainer />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
