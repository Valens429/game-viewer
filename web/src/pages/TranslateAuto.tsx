import { useEffect, useState } from "react";
import { api } from "../api";
import { STATIC_MODE } from "../browser/backend";
import { locale, t, tServer } from "../i18n";
import type { TranslationEntry, TranslationJob, Translator } from "../types";

export const LANGS: Record<string, string> = {
  es: "Español", en: "English", pt: "Português", fr: "Français", it: "Italiano", de: "Deutsch", ja: "日本語", ko: "한국어", zh: "中文", ru: "Русский",
};

// precios de lista aproximados: se muestran como orientación, el servicio es el que manda
const COST: Record<string, string> = {
  google_free: "Sin costo. No es oficial: puede limitar o dejar de funcionar.",
  google_cloud: "Google cobra por carácter (alrededor de US$20 por millón; suele haber un cupo gratis mensual).",
  deepl: "Las claves gratuitas de DeepL tienen un cupo mensual; las de pago se cobran por carácter.",
  openai: "El costo depende del servicio; un modelo local (Ollama) no cuesta nada y no envía nada afuera.",
};

// US$ por millón de tokens (entrada, salida), precios de lista
const CLAUDE_PRICES: Record<string, [number, number]> = { "claude-opus-5-5": [4, 20], "claude-sonnet-5-5": [2, 10], "claude-haiku-5-5": [0.1, 0.5] };
const MODEL_NAMES: Record<string, string> = { "claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5", "claude-haiku-5-5": "Claude Haiku 5.5" };

export default function TranslateAuto({ aid, lang, entries, onProgress }: { aid: string; lang: string; entries: TranslationEntry[]; onProgress: () => void }) {
  const [services, setServices] = useState<Translator[]>([]);
  const [provider, setProvider] = useState("google_free");
  const [source, setSource] = useState("auto");
  const [names, setNames] = useState(false);
  const [keyText, setKeyText] = useState("");
  const [claudeModel, setClaudeModel] = useState("claude-opus-5-5");
  const [localModel, setLocalModel] = useState("");
  const [url, setUrl] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [job, setJob] = useState<TranslationJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [glossary, setGlossary] = useState<Record<string, string>>({});

  const fail = (e: Error) => setError(e.message);
  const loadServices = () => api.translators().then(setServices, fail);
  useEffect(() => {
    void loadServices();
    api.autoState(aid).then((s) => s.running && setJob(s), fail);
  }, [aid]);
  useEffect(() => {
    api.glossary(aid, lang).then((g) => setGlossary(g.terms), () => setGlossary({}));
  }, [aid, lang]);

  const running = !!job?.running;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      api.autoState(aid).then((s) => {
        setJob(s);
        onProgress();
      }, fail);
    }, 1000);
    return () => clearInterval(timer);
  }, [running, aid, lang]);

  const service = services.find((s) => s.id === provider);
  // igual que el servidor: lo que está en el glosario se completa solo (también los nombres) y no se envía
  const inGlossary = (e: TranslationEntry) => Object.prototype.hasOwnProperty.call(glossary, e.source);
  const pending = entries.filter((e) => e.status === "pendiente" && (names || e.kind !== "nombre" || inGlossary(e)));
  const sent = pending.filter((e) => !inGlossary(e));
  const chars = sent.reduce((n, e) => n + e.source.length, 0);
  const address = url ?? service?.url ?? "";
  const model = provider === "claude" ? claudeModel : provider === "openai" ? localModel.trim() : undefined;
  const missing = (!!service?.needs_key && !service.key) || (provider === "openai" && !model);

  // muy aproximado: ~3,5 caracteres por token, y la respuesta más las instrucciones pesan más que el texto
  const price = CLAUDE_PRICES[claudeModel];
  const cost = provider === "claude" && price
    ? t("Estimado muy aproximado: US${cost} con {model}. El consumo real puede ser bastante mayor.", {
        cost: Math.max(0.01, ((chars / 3.5) * (price[0] * 2 + price[1] * 2)) / 1e6).toLocaleString(locale(), { maximumFractionDigits: 2 }),
        model: MODEL_NAMES[claudeModel],
      })
    : t(COST[provider] ?? "");

  const start = () => {
    setConfirming(false);
    setError(null);
    api.autoStart(aid, { provider, source, lang, names, model, url: provider === "openai" ? address : undefined }).then((s) => {
      setJob(s);
      if (!s.running) onProgress();
    }, fail);
  };

  return (
    <section className="card">
      <h2>{t("Traducción automática")}</h2>
      <div className="toolbar">
        <label>
          {t("Servicio")}
          <select value={provider} disabled={running} onChange={(e) => { setProvider(e.target.value); setKeyText(""); setConfirming(false); }}>
            {services.map((s) => (
              <option key={s.id} value={s.id}>
                {t(s.name)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Idioma del juego")}
          <select value={source} disabled={running} onChange={(e) => setSource(e.target.value)}>
            <option value="auto">{t("Detectar")}</option>
            {Object.entries(LANGS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input type="checkbox" checked={names} disabled={running} onChange={(e) => setNames(e.target.checked)} />
          {t("Traducir también los nombres")}
        </label>
      </div>
      {provider === "claude" && (
        <div className="toolbar">
          <label>
            {t("Modelo")}
            <select value={claudeModel} disabled={running} onChange={(e) => { setClaudeModel(e.target.value); setConfirming(false); }}>
              {service?.models.map((m) => (
                <option key={m} value={m}>
                  {MODEL_NAMES[m] ?? m} (US${CLAUDE_PRICES[m]?.[0]} / {CLAUDE_PRICES[m]?.[1]} {t("por millón de tokens")})
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {provider === "openai" && (
        <div className="toolbar">
          <label className="grow">
            {t("Dirección")}
            <input className="grow" value={address} disabled={running} onChange={(e) => { setUrl(e.target.value); setConfirming(false); }} />
          </label>
          <label>
            {t("Modelo")}
            <input value={localModel} disabled={running} onChange={(e) => { setLocalModel(e.target.value); setConfirming(false); }} placeholder="llama3.1" />
          </label>
        </div>
      )}
      {service?.takes_key && (
        <form
          className="toolbar"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            api.saveKey(provider, keyText, provider === "openai" ? address : undefined).then(() => {
              setKeyText("");
              void loadServices();
            }, fail);
          }}
        >
          <input className="grow" type="password" autoComplete="off" value={keyText} onChange={(e) => setKeyText(e.target.value)} placeholder={service.key ? t("Clave guardada {key} (escribí otra para cambiarla)", { key: service.key }) : t(service.needs_key ? "Tu clave de API" : "Clave de API (opcional; un modelo local no la necesita)")} />
          <button type="submit" disabled={!keyText.trim()}>
            {t("Guardar clave")}
          </button>
          {service.key && (
            <button type="button" className="ghost" onClick={() => api.deleteKey(provider).then(() => void loadServices(), fail)}>
              {t("Borrar clave")}
            </button>
          )}
        </form>
      )}
      {service?.takes_key && (
        <p className="muted small">
          {t(STATIC_MODE ? "La clave queda solo en la memoria de esta pestaña y se envía únicamente a ese servicio." : "La clave se guarda cifrada en esta PC y no sale en exportaciones.")}
        </p>
      )}
      {STATIC_MODE && provider === "openai" && (
        <p className="muted small">{t("Desde la web, el modelo tiene que aceptar pedidos de esta página (en Ollama: la variable OLLAMA_ORIGINS con la dirección de este sitio).")}</p>
      )}
      {STATIC_MODE && <p className="muted small">{t("DeepL y Claude solo están en la app de escritorio. Las traducciones quedan guardadas en este navegador.")}</p>}

      {running ? (
        <div className="toolbar">
          <progress className="grow" max={job.total} value={job.done} />
          <span>{t("{done} de {total}", { done: job.done, total: job.total })}</span>
          <button className="ghost" onClick={() => api.autoCancel(aid).then(setJob, fail)} disabled={job.cancelled}>
            {t("Cancelar")}
          </button>
          {job.waiting > 0 && (
            <p role="status" className="muted small">
              {t("El servicio pide ir más despacio: espero {s} segundos y sigo solo. Lo traducido ya quedó guardado.", { s: job.waiting })}
            </p>
          )}
        </div>
      ) : confirming ? (
        <div>
          <p>
            {t("Se van a enviar {n} textos ({chars} caracteres) a {service}, hacia {lang}.", { n: sent.length, chars: chars.toLocaleString(locale()), service: t(service?.name ?? ""), lang: LANGS[lang] })}{" "}
            {cost}
          </p>
          <div className="toolbar">
            <button onClick={start}>{t("Enviar y traducir")}</button>
            <button className="ghost" onClick={() => setConfirming(false)}>
              {t("Cancelar")}
            </button>
          </div>
        </div>
      ) : (
        <div className="toolbar">
          <button
            disabled={!service || missing || pending.length === 0}
            onClick={() => {
              // el glosario puede haber cambiado desde que se abrió la página
              api.glossary(aid, lang).then((g) => setGlossary(g.terms), () => setGlossary({})).finally(() => setConfirming(true));
            }}
          >
            {t("Traducir {n} textos pendientes", { n: pending.length })}
          </button>
          {job && !job.error && <span className="muted small">{job.cancelled ? t("Cancelado: lo traducido quedó guardado.") : t("Terminado.")}</span>}
          {!!job?.skipped && <span className="err small">{t("{n} textos quedaron pendientes porque el modelo no los tradujo: escribilos a mano o probá otro servicio.", { n: job.skipped })}</span>}
        </div>
      )}
      {(error || job?.error) && <p className="err">{tServer(error || job!.error!)}</p>}
    </section>
  );
}
