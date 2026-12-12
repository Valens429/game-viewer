import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { t, tServer } from "../i18n";
import type { FontData } from "../types";

/** La letra con la que se arma el parche: si la del juego no tiene tildes, las letras desaparecen. */
export default function TranslateFont({ aid, lang, done }: { aid: string; lang: string; done: number }) {
  const [data, setData] = useState<FontData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement | null>(null);
  const fail = (e: Error) => setError(e.message);
  const show = (d: FontData) => {
    setData(d);
    setError(null);
  };

  useEffect(() => {
    api.fonts(aid, lang).then(show, fail);
  }, [aid, lang, done]);

  if (!data) return error ? <p className="err">{tServer(error)}</p> : null;
  const chosen = data.selected;
  const short = data.game.filter((f) => f.missing.length);
  const list = (chars: string[]) => chars.slice(0, 20).join(" ") + (chars.length > 20 ? " …" : "");

  return (
    <section className="card">
      <h2>{t("Letra del parche")}</h2>
      {!chosen &&
        short.map((f) => (
          <p key={f.file} className="err small">
            {t("La letra {file} del juego no tiene: {chars}. Elegí otra para que no desaparezcan.", { file: f.file, chars: list(f.missing) })}
          </p>
        ))}
      <div className="toolbar">
        <select aria-label={t("Letra del parche")} value={chosen?.id ?? ""} onChange={(e) => api.chooseFont(aid, lang, e.target.value).then(show, fail)}>
          <option value="">{t("La del juego (sin cambios)")}</option>
          {data.builtin && <option value="dejavu">{t("DejaVu Sans (viene con Ren'Py)")}</option>}
          {chosen?.id === "file" && <option value="file">{chosen.name}</option>}
          {data.system.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
        <button className="ghost" onClick={() => file.current?.click()}>
          {t("Usar un archivo .ttf / .otf")}
        </button>
        <input
          ref={file}
          type="file"
          accept=".ttf,.otf"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) api.uploadFont(aid, lang, f).then(show, fail);
          }}
        />
      </div>
      {!!chosen?.missing.length && <p className="err small">{t("A esta letra también le faltan: {chars}", { chars: list(chosen.missing) })}</p>}
      {chosen?.id.startsWith("system:") && <p className="muted small">{t("Las letras de Windows tienen licencia: si vas a compartir el parche, usá una libre.")}</p>}
      {error && <p className="err">{tServer(error)}</p>}
    </section>
  );
}
