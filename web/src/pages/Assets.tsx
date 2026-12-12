import { t } from "../i18n";
import { useState } from "react";
import { Empty, LabelLink } from "../components";
import { useAnalysis } from "../store";
import { fmt } from "../util";
import { MoreMarker, useProgressive } from "../progressive";
import AssetCharacters from "./AssetCharacters";
import { Lightbox } from "../lightbox";
import { GmAssets } from "./GameMaker";
import { CfAssets } from "./Clickteam";

export default function Assets() {
  const { data } = useAnalysis();
  return data.clickteam ? <CfAssets /> : data.gamemaker ? <GmAssets /> : <StoryAssets />;
}

function StoryAssets() {
  const { data, assetUrl, imageFile, audioFile } = useAnalysis();
  const a = data.assets;
  const canPreview = assetUrl("x") !== null;
  // Galería: cada variante usada que tenga archivo, y si no, los archivos de imagen sueltos.
  const gallery: { name: string; file: string }[] = [];
  const seen = new Set<string>();
  for (const img of a.images_used)
    for (const v of img.variants) {
      const name = v.name === "(base)" ? img.tag : `${img.tag} ${v.name}`;
      const f = imageFile(name) ?? imageFile(v.name);
      if (f && !seen.has(f)) {
        seen.add(f);
        gallery.push({ name, file: f });
      }
    }
  const [big, setBig] = useState<{ src: string; title: string; filename: string } | null>(null);
  const [all, setAll] = useState(false);
  if (all)
    for (const f of a.files.image)
      if (!seen.has(f)) {
        seen.add(f);
        gallery.push({ name: f.split("/").pop()!.replace(/\.[^.]+$/, ""), file: f });
      }
  const pg = useProgressive(gallery.length, 48, all);
  const pgImg = useProgressive(a.images_used.length, 40);
  const pgAud = useProgressive(a.audio_used.length, 40);
  return (
    <div className="page">
      <header className="page-head">
        <h1>Assets</h1>
        <p className="muted">{t("Imágenes y audio que usa el guion, y los archivos que trae el juego.")}</p>
      </header>

      <AssetCharacters />

      <section className="card">
        <h2>{t("Galería")}</h2>
        {!canPreview ? (
          <Empty>
            {t("Las vistas previas solo funcionan con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}
          </Empty>
        ) : gallery.length === 0 && a.files.image.length === 0 ? (
          <Empty>{t("El juego no trae imágenes.")}</Empty>
        ) : (
          <>
            <div className="gallery">
              {gallery.slice(0, pg.count).map((g) => (
                <figure key={g.file} title={g.file} className="clickable" onClick={() => setBig({ src: assetUrl(g.file)!, title: g.name, filename: g.file.split("/").pop()! })}>
                  <img loading="lazy" src={assetUrl(g.file)!} alt={g.name} />
                  <figcaption>{g.name}</figcaption>
                </figure>
              ))}
            </div>
            {big && <Lightbox src={big.src} title={big.title} filename={big.filename} onClose={() => setBig(null)} />}
            {pg.more && <MoreMarker sentinel={pg.sentinel} shown={pg.count} total={gallery.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
            {a.files.image.length > 0 && (
              <button className="link" onClick={() => setAll(!all)}>
                {all ? t("Solo las que usa el guion") : t("Ver todas las imágenes del juego ({n})", { n: fmt(a.files.image.length) })}
              </button>
            )}
          </>
        )}
      </section>

      <section className="card">
        <h2>{t("Imágenes usadas")} ({a.images_used.length})</h2>
        {a.images_used.length === 0 ? (
          <Empty>{t("El guion no muestra imágenes.")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Tag</th>
                <th className="num">{t("Veces")}</th>
                <th>{t("Variantes")}</th>
                <th>{t("Escenas")}</th>
              </tr>
            </thead>
            <tbody>
              {a.images_used.slice(0, pgImg.count).map((img) => (
                <tr key={img.tag}>
                  <td>
                    <code>{img.tag}</code>
                    {img.scene > 0 && <span className="pill">{t("fondo")}</span>}
                  </td>
                  <td className="num">{fmt(img.count)}</td>
                  <td>
                    <div className="chips">
                      {img.variants.slice(0, 24).map((v) => (
                        <span key={v.name} className="chip">
                          {v.name} <span className="muted">{v.count}</span>
                        </span>
                      ))}
                      {img.variants.length > 24 && <span className="muted small">+{img.variants.length - 24}</span>}
                    </div>
                  </td>
                  <td className="small">
                    {img.labels.slice(0, 6).map((l, i) => (
                      <span key={l}>
                        {i > 0 && ", "}
                        <LabelLink name={l} />
                      </span>
                    ))}
                    {img.labels.length > 6 && " …"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {pgImg.more && <MoreMarker sentinel={pgImg.sentinel} shown={pgImg.count} total={a.images_used.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
      </section>

      <section className="card">
        <h2>{t("Música y sonidos")} ({a.audio_used.length})</h2>
        {a.audio_used.length === 0 ? (
          <Empty>{t("El guion no reproduce audio.")}</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("Archivo")}</th>
                <th>{t("Canal")}</th>
                <th className="num">{t("Veces")}</th>
                <th>{t("Escenas")}</th>
              </tr>
            </thead>
            <tbody>
              {a.audio_used.slice(0, pgAud.count).map((s) => (
                <tr key={s.file}>
                  <td>
                    <code>{s.file}</code>
                    {canPreview && audioFile(s.file) && (
                      <audio className="mini-audio" controls preload="none" src={assetUrl(audioFile(s.file)!)!} />
                    )}
                  </td>
                  <td>{s.channel}</td>
                  <td className="num">{s.count}</td>
                  <td className="small">
                    {s.labels.slice(0, 6).map((l, i) => (
                      <span key={l}>
                        {i > 0 && ", "}
                        <LabelLink name={l} />
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {pgAud.more && <MoreMarker sentinel={pgAud.sentinel} shown={pgAud.count} total={a.audio_used.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
      </section>

      <section className="card">
        <h2>{t("Archivos del juego")}</h2>
        <FileList title={t("Imágenes")} items={a.files.image} />
        <FileList title={t("Audio")} items={a.files.audio} />
        <FileList title={t("Video")} items={a.files.video} />
        <FileList title={t("Fuentes")} items={a.files.font} />
        <FileList title={t("Imágenes declaradas con `image`")} items={a.images_declared.map((d) => `${d.name}  (${d.file}:${d.line})`)} />
      </section>
    </div>
  );
}

function FileList({ title, items }: { title: string; items: string[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="file-list">
      <button className="link" onClick={() => setOpen(!open)} disabled={items.length === 0}>
        {open ? "▾" : "▸"} {title} ({fmt(items.length)})
      </button>
      {open && (
        <ul className="mono-list">
          {items.slice(0, 2000).map((f) => (
            <li key={f}>{f}</li>
          ))}
          {items.length > 2000 && <li className="muted">{t("… y {n} más", { n: items.length - 2000 })}</li>}
        </ul>
      )}
    </div>
  );
}
