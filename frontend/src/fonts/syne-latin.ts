import localFont from "next/font/local";

// Keep the demo and docs on the same licensed Latin asset as the landing page.
export const syne = localFont({
  src: "../../public/fonts/aegis-syne.woff2",
  weight: "400 800",
  display: "swap",
  variable: "--font-syne",
});
