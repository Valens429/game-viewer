import { setLang, t, useLang } from "./i18n";

export function LangSwitch() {
  const lang = useLang();
  return (
    <div className="lang-switch" title={t("Idioma")}>
      <button className={lang === "es" ? "on" : ""} onClick={() => setLang("es")}>
        ES
      </button>
      <button className={lang === "en" ? "on" : ""} onClick={() => setLang("en")}>
        EN
      </button>
    </div>
  );
}
