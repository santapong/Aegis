import { useMemo, useSyncExternalStore, type AnchorHTMLAttributes } from "react";

function subscribe(refresh: () => void) {
  window.addEventListener("hashchange", refresh);
  return () => window.removeEventListener("hashchange", refresh);
}

export function useLocation() {
  return useSyncExternalStore(subscribe, () => window.location.hash.slice(1) || "/");
}

const router = {
  push(href: string) { window.location.hash = href; },
  replace(href: string) { window.location.replace("#" + href); },
};

export function useRouter() { return router; }
export function usePathname() { return useLocation().split("?")[0]; }
export function useSearchParams() {
  const route = useLocation();
  return useMemo(() => new URLSearchParams(route.split("?")[1]), [route]);
}
export function useParams<T>() {
  const part = usePathname().split("/")[2] || "";
  return { id: part, slug: part } as T;
}

export default function Link({ href, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <a href={"#" + href} {...props} />;
}
