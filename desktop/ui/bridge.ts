import { useToastStore } from "@/stores/toast-store";

export type Profile = { id: string; username: string; currency: string; created_at: string };
type FileResult = { name?: string; saved?: string; cancelled?: boolean };
const fetchLocal = window.fetch.bind(window);

// File-backed multipart bodies cannot be read reliably from a WebKit custom
// scheme. Flatten them here, preserving the browser-generated MIME boundary.
window.fetch = async (input, init) => {
  if (typeof input !== "string" || !/^\/(api|desktop)\//.test(input))
    throw new Error("Aegis Desktop accepts local requests only.");
  const headers = new Headers(init?.headers);
  headers.set("X-Aegis-Bytes", "1");
  let body = init?.body;
  if (body instanceof FormData) {
    const buffer = new Response(body);
    headers.set("Content-Type", buffer.headers.get("Content-Type")!);
    body = await buffer.arrayBuffer();
  }
  return fetchLocal(input, { ...init, headers, body });
};

export async function action<T = FileResult>(name: string, payload?: object): Promise<T> {
  const response = await fetch("/desktop/" + name, {
    method: payload ? "POST" : "GET",
    body: payload && JSON.stringify(payload),
    headers: { "Content-Type": "application/json" },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Aegis could not finish this action.");
  return data as T;
}

export function lock() {
  void action("lock", {}).catch(() => {
    // Destroying the WebView also cancels any pending responses.
  });
}

export async function backup() {
  const toast = useToastStore.getState().addToast;
  try {
    const file = await action("backup", {});
    if (file.saved) toast({ type: "success", message: "Encrypted backup saved", description: file.saved });
  } catch (error) {
    toast({ type: "error", message: "Backup failed", description: (error as Error).message });
  }
}

// A WebKit download can otherwise choose an implicit location. Keep control
// of the destination in the native file chooser, including for Blob exports.
document.addEventListener("click", async event => {
  const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[download]") : null;
  if (!link) return;
  event.preventDefault();
  const toast = useToastStore.getState().addToast;
  try {
    const file = link.download || link.pathname;
    const ext = file.split(".").pop()?.toLowerCase();
    if (!ext || !["pdf", "csv", "yaml", "json"].includes(ext)) throw new Error("Unsupported file type.");
    if (!link.href.startsWith("blob:") && !link.href.startsWith("aegis://app/docs/"))
      throw new Error("Only local exports can be saved.");
    const response = await fetchLocal(link.href);
    if (!response.ok) throw new Error("Could not read the file.");
    const result = await fetch("/desktop/export?ext=" + ext, {
      method: "POST", body: await response.arrayBuffer(),
    });
    const saved = await result.json();
    if (!result.ok) throw new Error(saved.detail);
    if (saved.saved) toast({ type: "success", message: "File saved", description: saved.saved });
  } catch (error) {
    toast({ type: "error", message: "Export failed", description: (error as Error).message });
  }
}, true);
