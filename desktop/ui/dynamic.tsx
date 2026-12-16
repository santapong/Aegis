import { lazy, Suspense, type ComponentType } from "react";

// The existing chart pages use next/dynamic. Desktop always renders locally.
export default function dynamic<P extends object>(
  load: () => Promise<ComponentType<P> | { default: ComponentType<P> }>,
  options: { ssr?: boolean; loading?: ComponentType } = {},
) {
  const Child = lazy(async () => {
    const module = await load();
    return "default" in module ? module : { default: module };
  }) as ComponentType<P>;
  const Loading = options.loading;
  return function LocalComponent(props: P) {
    return <Suspense fallback={Loading ? <Loading /> : null}><Child {...props} /></Suspense>;
  };
}
