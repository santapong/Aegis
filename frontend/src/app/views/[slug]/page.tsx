"use client";

import { useParams } from "next/navigation";
import { MoneyViewWorkspace } from "@/components/views/ViewRenderer";

export default function MoneyViewPage() {
  const params = useParams<{ slug?: string | string[] }>();
  const rawSlug = params?.slug;
  const slug = Array.isArray(rawSlug) ? rawSlug[0] : rawSlug;

  return <MoneyViewWorkspace initialSlug={slug} />;
}
