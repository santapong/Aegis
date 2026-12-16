import { defineConfig } from "vite";
import tailwind from "@tailwindcss/postcss";
import { resolve } from "node:path";
const local = name => resolve(process.cwd(), name);

export default defineConfig({
  envFile: false,
  define: {
    "process.env.NEXT_PUBLIC_AEGIS_DESKTOP": '"1"',
    "process.env.NEXT_PUBLIC_API_URL": '""',
    "process.env.NEXT_PUBLIC_APP_VERSION": JSON.stringify(process.env.AEGIS_PACKAGE_VERSION),
  },
  resolve: {
    alias: {
      "@": local("src"),
      "next/navigation": local("ui/navigation.tsx"),
      "next/link": local("ui/navigation.tsx"),
      "next/dynamic": local("ui/dynamic.tsx"),
    },
  },
  esbuild: { jsx: "automatic" },
  css: { postcss: { plugins: [tailwind()] } },
  build: {
    target: "safari17",
    rollupOptions: {
      onwarn(warning, warn) {
        if (warning.code !== "MODULE_LEVEL_DIRECTIVE") warn(warning);
      },
    },
  },
});
