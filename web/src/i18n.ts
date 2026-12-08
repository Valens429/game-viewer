import { useSyncExternalStore } from "react";
import { EN } from "./en";

export type Lang = "es" | "en";
const KEY = "rpyview.lang";

function initial(): Lang {
  try {
    const s = localStorage.getItem(KEY);
    if (s === "es" || s === "en") return s;
  } catch {
    /* sin localStorage */
  }
  return (navigator.language || "es").toLowerCase().startsWith("es") ? "es" : "en";
}

let lang: Lang = initial();
const subs = new Set<() => void>();
if (typeof document !== "undefined") document.documentElement.lang = lang;

export const getLang = (): Lang => lang;

export function setLang(l: Lang) {
  if (l === lang) return;
  lang = l;
  try {
    localStorage.setItem(KEY, l);
  } catch {
    /* ignorar */
  }
  document.documentElement.lang = l;
  subs.forEach((f) => f());
}

/** Se vuelve a renderizar cuando cambia el idioma. */
export function useLang(): Lang {
  return useSyncExternalStore(
    (cb) => {
      subs.add(cb);
      return () => subs.delete(cb);
    },
    getLang,
  );
}

/**
 * Traduce un texto escrito en español. En inglés busca la clave en `EN` (si falta, deja el español).
 * Los `{nombre}` se reemplazan con `vars`.
 */
export function t(es: string, vars?: Record<string, string | number>): string {
  let s = lang === "en" ? (EN[es] ?? es) : es;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m));
  return s;
}

/** Configuración regional para números y fechas. */
export const locale = (): string => (lang === "en" ? "en-US" : "es-AR");

/** Traduce mensajes que genera el servidor (en español) con patrones; `$n` = grupo n, también traducido. */
export function tServer(msg: string, depth = 0): string {
  if (lang !== "en" || !msg) return msg;
  for (const [re, en] of SERVER) {
    const m = re.exec(msg);
    if (m) return en.replace(/\$(\d)/g, (_, i: string) => (depth < 2 ? tServer(m[+i] ?? "", depth + 1) : (m[+i] ?? "")));
  }
  return msg;
}

const SERVER: [RegExp, string][] = [];
export function addServerPatterns(p: [RegExp, string][]) {
  SERVER.push(...p);
}
