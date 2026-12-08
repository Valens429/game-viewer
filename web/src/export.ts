import { t, getLang, locale } from "./i18n";
// Exportar el guion completo a Markdown o a una página HTML imprimible (→ PDF).

import type { Analysis, BodyNode } from "./types";
import { stripTags } from "./util";

type Line = { kind: "h" | "say" | "narr" | "choice" | "flow" | "cond"; depth: number; who?: string; color?: string; text: string };

function flatten(data: Analysis): Line[] {
  const chars = new Map(data.characters.map((c) => [c.id, c]));
  const out: Line[] = [];
  const walk = (nodes: BodyNode[], depth: number) => {
    for (const n of nodes) {
      switch (n.t) {
        case "say": {
          const c = chars.get(n.who);
          if (n.who === "narrator") out.push({ kind: "narr", depth, text: stripTags(n.text) });
          else out.push({ kind: "say", depth, who: c?.name ?? n.who, color: c?.color, text: stripTags(n.text) });
          break;
        }
        case "menu":
          walk(n.captions, depth);
          for (const ch of n.choices) {
            out.push({ kind: "choice", depth, text: stripTags(ch.text) + (ch.cond ? `  [${t("si")} ${ch.cond}]` : "") });
            walk(ch.body, depth + 1);
          }
          break;
        case "if":
          for (const b of n.branches) {
            out.push({ kind: "cond", depth, text: b.cond === null ? t("si no") : `${t("si")} ${b.cond}` });
            walk(b.body, depth + 1);
          }
          break;
        case "while":
          out.push({ kind: "cond", depth, text: `${t("mientras")} ${n.cond}` });
          walk(n.body, depth + 1);
          break;
        case "jump":
          out.push({ kind: "flow", depth, text: `→ ${t("salta a")} ${n.text}` });
          break;
        case "call":
          out.push({ kind: "flow", depth, text: `↪ ${t("llama a")} ${n.text}` });
          break;
        case "return":
          out.push({ kind: "flow", depth, text: "⏎ return" });
          break;
        case "scene":
          out.push({ kind: "flow", depth, text: `[${t("escena")}: ${n.image}]` });
          break;
      }
    }
  };
  for (const l of data.labels) {
    out.push({ kind: "h", depth: 0, text: l.name });
    walk(l.body, 0);
  }
  return out;
}

export function toMarkdown(data: Analysis): string {
  const lines = [`# ${data.game.name}`, ""];
  for (const l of flatten(data)) {
    const pad = "  ".repeat(l.depth);
    switch (l.kind) {
      case "h":
        lines.push("", `## ${l.text}`, "");
        break;
      case "say":
        lines.push(`${pad}**${l.who}:** ${l.text}  `);
        break;
      case "narr":
        lines.push(`${pad}*${l.text}*  `);
        break;
      case "choice":
        lines.push(`${pad}- ◆ **${l.text}**`);
        break;
      case "cond":
        lines.push(`${pad}- _${l.text}_`);
        break;
      case "flow":
        lines.push(`${pad}\`${l.text}\`  `);
        break;
    }
  }
  return lines.join("\n") + "\n";
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export function toHtml(data: Analysis): string {
  const body = flatten(data)
    .map((l) => {
      const style = `margin-left:${l.depth * 22}px`;
      switch (l.kind) {
        case "h":
          return `<h2 id="${esc(l.text)}">${esc(l.text)}</h2>`;
        case "say":
          return `<p style="${style}"><b style="color:${l.color ?? "#333"}">${esc(l.who ?? "")}:</b> ${esc(l.text)}</p>`;
        case "narr":
          return `<p style="${style}" class="narr">${esc(l.text)}</p>`;
        case "choice":
          return `<p style="${style}" class="choice">◆ ${esc(l.text)}</p>`;
        case "cond":
          return `<p style="${style}" class="cond">${esc(l.text)}</p>`;
        case "flow":
          return `<p style="${style}" class="flow">${esc(l.text)}</p>`;
      }
    })
    .join("\n");
  const s = data.stats;
  return `<!doctype html>
<html lang="${getLang()}"><head><meta charset="utf-8"><title>${esc(data.game.name)} — ${t("guion")}</title>
<style>
body{font-family:Georgia,serif;max-width:760px;margin:40px auto;padding:0 20px;color:#222;line-height:1.5}
h1{font-family:system-ui,sans-serif}h2{font-family:system-ui,sans-serif;font-size:16px;border-bottom:1px solid #ddd;padding-bottom:4px;margin-top:32px;break-after:avoid}
p{margin:4px 0}.narr{font-style:italic;color:#555}.choice{font-weight:bold;color:#b5651d;margin-top:10px}
.cond{font-family:monospace;font-size:12px;color:#2b6a9b}.flow{font-family:monospace;font-size:12px;color:#888}
.meta{color:#777;font-family:system-ui,sans-serif;font-size:13px}
</style></head><body>
<h1>${esc(data.game.name)}</h1>
<p class="meta">${s.words.toLocaleString(locale())} ${t("palabras")} · ${s.labels} ${t("escenas")} · ${s.menus} ${t("decisiones")} · ${s.endings} ${t("finales")} · ${t("generado con Ren'Py Viewer")}</p>
${body}
</body></html>`;
}

export function download(name: string, text: string, type: string) {
  const blob = new Blob([text], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
