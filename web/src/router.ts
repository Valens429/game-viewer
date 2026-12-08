import { useEffect, useState } from "react";

export type Route = { aid: string | null; tab: string; arg: string | null };

function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] !== "a" || !parts[1]) return { aid: null, tab: "", arg: null };
  return {
    aid: decodeURIComponent(parts[1]),
    tab: parts[2] ?? "resumen",
    arg: parts[3] ? decodeURIComponent(parts.slice(3).join("/")) : null,
  };
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export function href(aid: string, tab?: string, arg?: string | null): string {
  let h = `#/a/${encodeURIComponent(aid)}`;
  if (tab) h += `/${tab}`;
  if (tab && arg) h += `/${encodeURIComponent(arg)}`;
  return h;
}

export function navigate(h: string) {
  window.location.hash = h;
}
