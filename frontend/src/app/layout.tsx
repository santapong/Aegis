import type { Metadata } from "next";
import Script from "next/script";
import { Plus_Jakarta_Sans, IBM_Plex_Sans_Thai, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import "./horizon.css";
import "./public-brand.css";
import { Providers } from "@/components/ui/providers";
import { AuthGate } from "@/components/auth/auth-gate";
import { Backdrop } from "@/components/shell/backdrop";
import { cn } from "@/lib/utils";
import { SITE_URL, SITE_NAME, SITE_DESCRIPTION } from "@/lib/site";

const jakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
  display: "swap",
});

const thai = IBM_Plex_Sans_Thai({
  subsets: ["thai", "latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-thai",
  display: "swap",
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: `${SITE_NAME} — A clearer today. A bigger tomorrow.`,
    template: `%s — ${SITE_NAME}`,
  },
  description: SITE_DESCRIPTION,
  icons: {
    icon: [{ url: "/brand/aegis-union-icon.svg", type: "image/svg+xml" }],
    apple: [{ url: "/apple-icon.png", sizes: "180x180", type: "image/png" }],
  },
  robots: {
    // App/data routes are login-gated and offer nothing to a crawler;
    // per-page metadata on the public routes (landing, welcome) narrows
    // this back open where it matters. See app/robots.ts for the crawl
    // rules that actually govern indexing.
    index: false,
    follow: false,
  },
};

/**
 * Pre-hydration body-class script — runs before React mounts so users with
 * a persisted non-default theme don't see an Observatory flash for one
 * paint before ThemeSync swaps. Reads the persisted Zustand store from
 * localStorage and applies `.theme-{name}` to <body>. Safe to fail
 * silently — ThemeSync still reconciles after hydration.
 */
const PREHYDRATE_THEME = `
(function () {
  try {
    var raw = localStorage.getItem('aegis-app-store');
    if (!raw) return;
    var parsed = JSON.parse(raw);
    var t = parsed && parsed.state && parsed.state.theme;
    var allowed = ['horizon', 'horizon-dark', 'meridian', 'pulse', 'observatory', 'constellation', 'supernova'];
    if (allowed.indexOf(t) === -1) return;
    document.body.classList.remove('theme-horizon', 'theme-horizon-dark', 'theme-meridian', 'theme-pulse', 'theme-observatory', 'theme-constellation', 'theme-supernova');
    document.body.classList.add('theme-' + t);
  } catch (e) {}
})();
`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body
        className={cn(
          jakarta.variable,
          thai.variable,
          mono.variable,
          "antialiased font-sans theme-horizon"
        )}
      >
        <Script
          id="aegis-prehydrate-theme"
          strategy="beforeInteractive"
          dangerouslySetInnerHTML={{ __html: PREHYDRATE_THEME }}
        />
        <Providers>
          <Backdrop />
          <div className="relative z-[1]">
            <AuthGate>{children}</AuthGate>
          </div>
        </Providers>
      </body>
    </html>
  );
}
