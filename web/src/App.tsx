import { t, useLang } from "./i18n";
import { LangSwitch } from "./LangSwitch";
import { Empty } from "./components";
import { useEffect, useRef, useState } from "react";
import { api, localAnalyses } from "./api";
import { href, navigate, useRoute } from "./router";
import { AnalysisProvider, useAnalysis } from "./store";
import type { Analysis } from "./types";
import { downloadJson } from "./util";
import Home from "./pages/Home";
import Overview from "./pages/Overview";
import MapView from "./pages/MapView";
import Decisions from "./pages/Decisions";
import Characters from "./pages/Characters";
import Script from "./pages/Script";
import Variables from "./pages/Variables";
import Assets from "./pages/Assets";
import Warnings from "./pages/Warnings";
import Routes from "./pages/Routes";
import Player from "./pages/Player";
import World from "./pages/World";
import RenpyWorld from "./pages/RenpyWorld";
import GmWorld from "./pages/GmWorld";
import GmCodePage from "./pages/GmCode";
import CfWorld from "./pages/CfWorld";
import CfEventsPage from "./pages/CfEvents";
import Translate from "./pages/Translate";
import { STATIC_MODE } from "./browser/backend";
import { download, toHtml, toMarkdown } from "./export";
import { APP_NAME, applyEngine, engineName } from "./engine";

/** GameMaker: el código se traduce al modelo del visor (flujo entre rooms, guion, personajes, variables). */
const GM_TABS = new Set(["resumen", "mundo", "mapa", "decisiones", "rutas", "jugar", "personajes", "guion", "variables", "codigo", "assets", "avisos"]);

/** Clickteam Fusion (por ahora): los eventos se traducen al modelo del visor (flujo entre frames, textos, opciones, contadores). */
const CF_TABS = new Set(["resumen", "mundo", "eventos", "mapa", "decisiones", "rutas", "guion", "variables", "assets", "avisos"]);

const TABS: { id: string; name: string; icon: string }[] = [
  { id: "resumen", name: "Resumen", icon: "◧" },
  { id: "mundo", name: "Mundo", icon: "🗺" },
  { id: "eventos", name: "Eventos", icon: "⚡" },
  { id: "mapa", name: "Mapa", icon: "⌘" },
  { id: "decisiones", name: "Decisiones", icon: "◆" },
  { id: "rutas", name: "Rutas", icon: "🏁" },
  { id: "jugar", name: "Jugar", icon: "▶" },
  { id: "personajes", name: "Personajes", icon: "☺" },
  { id: "guion", name: "Guion", icon: "¶" },
  { id: "variables", name: "Variables", icon: "𝑥" },
  { id: "codigo", name: "Código", icon: "{}" },
  { id: "assets", name: "Assets", icon: "▣" },
  { id: "avisos", name: "Avisos", icon: "!" },
]; // los nombres se traducen al mostrarlos

export default function App() {
  const route = useRoute();
  useLang();
  if (!route.aid) return <Home />;
  // key: al cambiar de análisis se arranca de cero (si no, un render mezcla los datos viejos con el id nuevo)
  return <Loader key={route.aid} aid={route.aid} tab={route.tab} arg={route.arg} />;
}

function Loader({ aid, tab, arg }: { aid: string; tab: string; arg: string | null }) {
  const [data, setData] = useState<Analysis | null>(() => localAnalyses.get(aid) ?? null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (localAnalyses.has(aid)) {
      setData(localAnalyses.get(aid)!);
      return;
    }
    if (aid.startsWith("local-")) {
      setError(t("Este análisis se abrió desde un archivo y ya no está en memoria. Volvé a abrirlo."));
      return;
    }
    setData(null);
    setError(null);
    api.get(aid).then(setData, (e: Error) => setError(e.message));
  }, [aid]);

  if (error)
    return (
      <div className="center-msg">
        <p className="err">{error}</p>
        <a href="#/">← {t("Volver al inicio")}</a>
      </div>
    );
  if (!data)
    return (
      <div className="center-msg">
        <div className="spinner" />
        <p>{t("Cargando análisis…")}</p>
      </div>
    );
  return (
    <AnalysisProvider data={data} aid={aid}>
      <Layout tab={tab} arg={arg} />
    </AnalysisProvider>
  );
}

function Layout({ tab, arg }: { tab: string; arg: string | null }) {
  const { data, aid } = useAnalysis();
  const errors = data.warnings.filter((w) => w.level !== "info").length;
  // Traducir: solo Ren'Py y RPG Maker, y con el servidor local (lee los archivos del juego)
  const canTranslate = !STATIC_MODE && !aid.startsWith("local-") && (data.game.engine === "renpy" || data.game.engine === "rpgmaker");
  const translating = canTranslate && tab === "traducir";
  const lastTab = useRef("resumen"); // a dónde volver al pasar de Traducir a Revisar
  if (tab !== "traducir") lastTab.current = tab || "resumen";

  useEffect(() => {
    document.title = `${data.game.name} · ${APP_NAME}`;
    applyEngine(data.game.engine);
    return () => {
      document.title = APP_NAME;
      applyEngine(null);
    };
  }, [data.game.name, data.game.engine]);

  let page;
  switch (tab) {
    case "mundo":
      page = data.clickteam ? <CfWorld frame={arg} /> : data.gamemaker ? <GmWorld room={arg} /> : data.game.engine === "renpy" ? <RenpyWorld /> : <World />;
      break;
    case "eventos":
      page = data.clickteam ? <CfEventsPage frame={arg} /> : null;
      break;
    case "codigo":
      page = data.gamemaker ? <GmCodePage name={arg} /> : null;
      break;
    case "mapa":
      page = <MapView focus={arg} />;
      break;
    case "decisiones":
      page = <Decisions />;
      break;
    case "rutas":
      page = <Routes selected={arg} />;
      break;
    case "jugar":
      page = data.clickteam ? (
        <Empty>{t("Los juegos de Clickteam Fusion no se pueden jugar aquí: sus eventos se leen como datos, sin ejecutar nada. Usá Mundo, Eventos y Mapa para explorarlo.")}</Empty>
      ) : (
        <Player start={arg} />
      );
      break;
    case "personajes":
      page = <Characters selected={arg} />;
      break;
    case "guion":
      page = <Script target={arg} />;
      break;
    case "variables":
      page = <Variables selected={arg} />;
      break;
    case "assets":
      page = <Assets />;
      break;
    case "avisos":
      page = <Warnings />;
      break;
    default:
      page = <Overview />;
  }
  if (translating) page = <Translate />;

  return (
    <div className="layout">
      <aside className="sidebar">
        <a className="brand" href="#/">
          <span className="logo">G</span>
          <span>{APP_NAME}</span>
        </a>
        <div className="engine-tag">{engineName(data.game.engine)}</div>
        <div className="game-title" title={data.game.origin}>
          {data.game.name}
          {data.game.version && <span className="muted"> v{data.game.version}</span>}
        </div>
        {canTranslate && (
          <div className="mode-switch" role="group" aria-label={t("Modo")}>
            <button className={translating ? "" : "on"} aria-pressed={!translating} onClick={() => translating && navigate(href(aid, lastTab.current))}>
              {t("Revisar")}
            </button>
            <button className={translating ? "on" : ""} aria-pressed={translating} onClick={() => navigate(href(aid, "traducir"))}>
              {t("Traducir")}
            </button>
          </div>
        )}
        <nav>
          {!translating && TABS.filter((tb) =>
            data.game.engine === "clickteam" ? CF_TABS.has(tb.id) : data.game.engine === "gamemaker" ? GM_TABS.has(tb.id) : tb.id !== "codigo" && tb.id !== "eventos" && (tb.id !== "mundo" || data.game.engine === "rpgmaker" || data.game.engine === "renpy"),
          ).map((tb) => (
            <a key={tb.id} href={href(aid, tb.id)} className={tab === tb.id || (!tab && tb.id === "resumen") ? "active" : ""}>
              <span className="icon">{tb.icon}</span>
              {t(tb.name)}
              {tb.id === "avisos" && errors > 0 && <span className="badge">{errors}</span>}
            </a>
          ))}
        </nav>
        <div className="sidebar-foot">
          <LangSwitch />
          <button className="ghost" onClick={() => download(`${data.game.name} - ${t("guion")}.md`, toMarkdown(data), "text/markdown")}>
            ⤓ {t("Guion")} (Markdown)
          </button>
          <button className="ghost" onClick={() => download(`${data.game.name} - ${t("guion")}.html`, toHtml(data), "text/html")}>
            ⤓ {t("Guion")} (HTML / PDF)
          </button>
          <button className="ghost" onClick={() => downloadJson(`${data.game.name}.analysis.json`, data)}>
            ⤓ {t("Análisis")} (JSON)
          </button>
          <button className="ghost" onClick={() => navigate("#/")}>
            ← {t("Otro juego")}
          </button>
        </div>
      </aside>
      <main className={`content tab-${tab || "resumen"}`}>{page}</main>
    </div>
  );
}
