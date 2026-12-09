import { locale } from "./i18n";
export const fmt = (n: number) => n.toLocaleString(locale());

/** Quita los tags de texto de Ren'Py ({b}, {w=1}, {color=...}). */
export function stripTags(text: string): string {
  return text
    .replace(/\{\{/g, "\u0000")
    .replace(/\{[^{}]*\}/g, "")
    .replace(/\u0000/g, "{")
    .replace(/\[\[/g, "["); // "[[" es un corchete literal, no una variable
}

export function minutes(m: number): string {
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const r = m % 60;
  return r ? `${h} h ${r} min` : `${h} h`;
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function norm(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

export function downloadJson(name: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
