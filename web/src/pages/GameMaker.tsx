// GameMaker (Fase 1): resumen y assets del data.win. El código GML todavía no se lee.
import { useEffect, useMemo, useState } from "react";
import { locale, t, tServer } from "../i18n";
import { Empty } from "../components";
import { MoreMarker, useProgressive } from "../progressive";
import { useAnalysis } from "../store";
import type { GmDialogCandidate, GmSprite } from "../types";
import { fmt } from "../util";
import { Lightbox } from "../lightbox";

type Big = { src: string; title: string; filename: string };
const fname = (f: string, fallback: string) => f.split("/").pop() || fallback;

/** El sistema de diálogo que se detectó en el código (§6 del plan): de ahí salen el guion y los personajes. */
function DialogPanel() {
  const { data, link } = useAnalysis();
  const d = data.gamemaker?.dialog;
  if (!d || (!d.chosen.length && !d.candidates.length)) return null;
  const chosen = new Set(d.chosen.map((c) => `${c.kind}:${c.name}`));
  const what = (c: GmDialogCandidate) =>
    c.kind === "function"
      ? t("función {n}", { n: `${c.name}()` }) +
        (c.text_arg !== undefined ? ` · ${t("el texto es el argumento {i}", { i: c.text_arg + 1 })}` : "") +
        (c.speaker_arg != null ? ` · ${t("quien habla, el {i}", { i: c.speaker_arg + 1 })}` : "")
      : t("arreglo {n}", { n: c.name });
  return (
    <section className="card gm-dialog">
      <h2>{t("Sistema de diálogo")}</h2>
      <p className="muted small">
        {d.chosen.length
          ? t("Los textos que reciben estos son las líneas del guion y de ahí salen los personajes. Se detectó mirando qué función o arreglo del juego recibe más textos.")
          : t("No se detectó un sistema de diálogo: ninguna función del juego recibe textos. Si el juego lee la historia de archivos aparte, no se puede seguir.")}
      </p>
      <ul className="mono-list">
        {d.candidates.map((c) => (
          <li key={`${c.kind}:${c.name}`} className={chosen.has(`${c.kind}:${c.name}`) ? "" : "muted"}>
            {chosen.has(`${c.kind}:${c.name}`) ? "✔ " : "· "}
            <code>{c.name}</code> <span className="small">{what(c)} · {t("{n} textos", { n: fmt(c.count) })}</span>
          </li>
        ))}
      </ul>
      {d.chosen.length > 0 && (
        <p className="small">
          <a href={link("guion")}>{t("Ver el guion")}</a> · <a href={link("personajes")}>{t("Ver los personajes")}</a>
        </p>
      )}
    </section>
  );
}

export function GmOverview() {
  const { data, link } = useAnalysis();
  const g = data.gamemaker!;
  const c = g.counts;
  const errors = data.warnings.filter((w) => w.level === "error");
  const cards: [string, string, string?][] = [
    [fmt(c.rooms), t("rooms"), g.start_room ? t("empieza en {r}", { r: g.start_room }) : undefined],
    [fmt(c.objects), t("objetos")],
    [fmt(c.sprites), t("sprites"), t("{n} tilesets y fondos", { n: fmt(c.backgrounds) })],
    [fmt(c.sounds), t("sonidos y música")],
    [fmt(c.fonts), t("fuentes")],
    [fmt(c.scripts), t("scripts")],
    g.yyc ? ["YYC", t("sin código GML"), t("compilado a código nativo")]
      : g.source === "project" ? [fmt(c.code), t("archivos .gml"), t("ver en Código")]
      : g.code_error ? [fmt(c.code), t("bloques de código GML"), t("no se pudieron leer")]
      : [fmt(c.code), t("bloques de código GML"), t("reconstruidos del bytecode")],
  ];
  if (g.source !== "project")
    cards.push([fmt(c.textures), t("texturas"), c.external_textures ? t("{n} en archivos aparte", { n: c.external_textures }) : undefined]);
  return (
    <div className="page">
      <header className="page-head">
        <h1>{data.game.name}</h1>
        <p className="muted">
          {g.version} · <span title={data.game.origin}>{data.game.origin}</span> · {t("analizado el")}{" "}
          {new Date(data.game.analyzed_at).toLocaleString(locale())}
        </p>
      </header>

      {errors.map((w, i) => (
        <div key={i} className="banner err">
          {tServer(w.message)}
        </div>
      ))}

      <div className="stat-grid">
        {cards.map(([v, l, sub]) => (
          <div key={l} className="stat">
            <div className="stat-v">{v}</div>
            <div className="stat-l">{l}</div>
            {sub && <div className="stat-s">{sub}</div>}
          </div>
        ))}
      </div>

      <DialogPanel />

      <div className="two-col">
        <section className="card">
          <h2>{t("Orden de las rooms")}</h2>
          <p className="muted small">{t("El juego empieza en la primera. Hacé clic en una para verla dibujada. Las transiciones entre rooms están en la pestaña Mapa.")}</p>
          <ol className="mono-list gm-rooms">
            {g.room_order.slice(0, 400).map((r) => {
              const info = g.rooms.find((x) => x.name === r);
              return (
                <li key={r}>
                  <a href={link("mundo", r)}>
                    <code>{r}</code>
                  </a>
                  {info?.caption && <span className="muted"> · {info.caption}</span>}
                  {info && (
                    <span className="muted small">
                      {" "}
                      {info.width}×{info.height}
                    </span>
                  )}
                </li>
              );
            })}
            {g.room_order.length > 400 && <li className="muted">{t("… y {n} más", { n: g.room_order.length - 400 })}</li>}
          </ol>
        </section>

        <section className="card">
          <h2>{t("Datos del juego")}</h2>
          <table className="table compact">
            <tbody>
              <Row k={t("Archivo")} v={<code>{g.file}</code>} />
              <Row k={t("Nombre interno")} v={g.internal_name} />
              {g.source === "project" ? (
                <>
                  <Row k={t("Tipo")} v={t("Proyecto fuente (.yyp), sin compilar")} />
                  <Row k={t("Versión del IDE")} v={g.version_guess ?? "?"} />
                </>
              ) : (
                <>
                  <Row k={t("Versión de GameMaker")} v={`${g.version_guess ?? "?"} (${t("estimada por los datos del archivo")})`} />
                  <Row k="Bytecode" v={g.bytecode ?? "?"} />
                  <Row k={t("Compilación")} v={g.yyc ? t("YYC (código nativo, sin GML)") : t("VM (bytecode)")} />
                </>
              )}
              <Row k={t("Ventana")} v={g.window ? `${g.window[0]}×${g.window[1]}` : "?"} />
              {g.steam_app_id && <Row k="Steam App ID" v={g.steam_app_id} />}
              {g.debug && <Row k={t("Depuración")} v={t("activada")} />}
              {g.source !== "project" && <Row k={t("Textos")} v={fmt(c.strings)} />}
              <Row k={t("Grupos de audio")} v={g.audio_groups.join(", ") || "—"} />
            </tbody>
          </table>
          <p className="small">
            <a href={link("assets")}>{t("Ver sprites, fondos y sonidos")} →</a>
          </p>
        </section>
      </div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <tr>
      <th style={{ textAlign: "left", fontWeight: 400 }} className="muted">
        {k}
      </th>
      <td>{v}</td>
    </tr>
  );
}

type Section = "sprites" | "fondos" | "sonidos" | "fuentes" | "texturas" | "objetos";

export function GmAssets() {
  const { data, assetUrl } = useAnalysis();
  const g = data.gamemaker!;
  const canPreview = assetUrl("x") !== null;
  const [sec, setSec] = useState<Section>("sprites");
  const [q, setQ] = useState("");
  const query = q.trim().toLowerCase();
  // listas memorizadas: la galería vuelve a empezar de a tandas solo cuando cambia la búsqueda
  const lists = useMemo(() => {
    const match = (name: string) => !query || name.toLowerCase().includes(query);
    return {
      sprites: g.sprites.filter((s) => match(s.name)),
      fondos: g.backgrounds.filter((b) => b.file && match(b.name)).map((b) => ({
        name: b.name, file: b.file!, sub: b.tile ? t("tiles de {w}×{h}", { w: b.tile[0], h: b.tile[1] }) : undefined,
      })),
      fuentes: g.fonts.filter((f) => f.file && match(f.name)).map((f) => ({
        name: f.name, file: f.file!, sub: [f.display, f.size ? `${f.size} pt` : null].filter(Boolean).join(" · "),
      })),
      texturas: g.textures.map((x) => ({
        name: `${t("Textura")} ${x.index}`, file: x.file,
        sub: [x.width ? `${x.width}×${x.height}` : null, x.external].filter(Boolean).join(" · "),
      })).filter((x) => match(x.name)),
    };
  }, [g, query]);
  const tabs: [Section, string, number][] = [
    ["sprites", t("Sprites"), g.sprites.length],
    ["fondos", t("Tilesets y fondos"), g.backgrounds.length],
    ["sonidos", t("Sonidos"), g.sounds.length],
    ["fuentes", t("Fuentes"), g.fonts.length],
    ...(g.textures.length ? [["texturas", t("Texturas"), g.textures.length] as [Section, string, number]] : []),
    ["objetos", t("Objetos"), g.objects.length],
  ];
  return (
    <div className="page">
      <header className="page-head">
        <h1>Assets</h1>
        <p className="muted">
          {g.source === "project"
            ? t("Todo lo que hay en el proyecto: se lee tal cual, sin modificar nada.")
            : t("Todo lo que trae el data.win: se lee y se descomprime en memoria, sin extraer nada al disco.")}
        </p>
      </header>
      <div className="toolbar">
        {tabs.map(([id, name, n]) => (
          <button key={id} className={sec === id ? "" : "ghost"} onClick={() => setSec(id)}>
            {name} <span className="gm-count">({fmt(n)})</span>
          </button>
        ))}
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar por nombre…")} />
      </div>
      {!canPreview && sec !== "objetos" && (
        <Empty>
          {t("Las vistas previas solo funcionan con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}
        </Empty>
      )}
      {sec === "sprites" && canPreview && <SpriteGallery sprites={lists.sprites} />}
      {sec === "fondos" && canPreview && <Gallery items={lists.fondos} />}
      {sec === "fuentes" && canPreview && <Gallery items={lists.fuentes} />}
      {sec === "texturas" && canPreview && <Gallery items={lists.texturas} />}
      {sec === "sonidos" && <Sounds q={query} />}
      {sec === "objetos" && <Objects q={query} />}
    </div>
  );
}

function SpriteGallery({ sprites }: { sprites: GmSprite[] }) {
  const { assetUrl } = useAnalysis();
  const [big, setBig] = useState<Big | null>(null);
  const pg = useProgressive(sprites.length, 60, sprites);
  if (sprites.length === 0) return <Empty>{t("No hay sprites con ese nombre.")}</Empty>;
  return (
    <section className="card">
      <p className="muted small">{t("Pasá el mouse por encima de un sprite para verlo animado.")}</p>
      <div className="gallery gm-gallery">
        {sprites.slice(0, pg.count).map((s) => (
          <SpriteCard
            key={s.name}
            s={s}
            onOpen={(frame) => {
              const f = `sprites/${s.name}/${frame}.png`;
              const src = assetUrl(f);
              if (src) setBig({ src, title: `${s.name} · ${s.width}×${s.height}`, filename: s.frames > 1 ? `${s.name}_${frame}.png` : `${s.name}.png` });
            }}
          />
        ))}
      </div>
      {big && <Lightbox src={big.src} title={big.title} filename={big.filename} onClose={() => setBig(null)} />}
      {pg.more && <MoreMarker sentinel={pg.sentinel} shown={pg.count} total={sprites.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
    </section>
  );
}

function SpriteCard({ s, onOpen }: { s: GmSprite; onOpen: (frame: number) => void }) {
  const { assetUrl } = useAnalysis();
  const [hover, setHover] = useState(false);
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    if (!hover || s.frames < 2) {
      setFrame(0);
      return;
    }
    // la velocidad del sprite es en cuadros por segundo (o por cuadro del juego): se limita a algo razonable
    const fps = Math.min(15, Math.max(2, s.speed && s.speed > 0 && s.speed <= 60 ? s.speed : 8));
    const id = setInterval(() => setFrame((f) => (f + 1) % s.frames), 1000 / fps);
    return () => clearInterval(id);
  }, [hover, s.frames, s.speed]);
  const file = s.file ? `sprites/${s.name}/${frame}.png` : null;
  return (
    <figure className={file ? "clickable" : undefined} title={`${s.name} · ${s.width}×${s.height}`} onClick={() => file && onOpen(frame)} onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      {file ? <img loading="lazy" src={assetUrl(file)!} alt={s.name} /> : <div className="gm-noimg">{s.kind !== "normal" ? s.kind : t("sin imagen")}</div>}
      <figcaption>
        {s.name}
        <span className="gm-sub">
          {s.width}×{s.height}
          {s.frames > 1 && ` · ${t("{n} cuadros", { n: s.frames })}`}
        </span>
      </figcaption>
    </figure>
  );
}

export function Gallery({ items }: { items: { name: string; file: string; sub?: string }[] }) {
  const { assetUrl } = useAnalysis();
  const [big, setBig] = useState<Big | null>(null);
  const pg = useProgressive(items.length, 30, items);
  if (items.length === 0) return <Empty>{t("No hay nada para mostrar.")}</Empty>;
  return (
    <section className="card">
      <div className="gallery gm-gallery big">
        {items.slice(0, pg.count).map((it) => (
          <figure key={it.file} title={it.file} className="clickable" onClick={() => setBig({ src: assetUrl(it.file)!, title: it.name, filename: fname(it.file, `${it.name}.png`) })}>
            <img loading="lazy" src={assetUrl(it.file)!} alt={it.name} />
            <figcaption>
              {it.name}
              {it.sub && <span className="gm-sub">{it.sub}</span>}
            </figcaption>
          </figure>
        ))}
      </div>
      {big && <Lightbox src={big.src} title={big.title} filename={big.filename} onClose={() => setBig(null)} />}
      {pg.more && <MoreMarker sentinel={pg.sentinel} shown={pg.count} total={items.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
    </section>
  );
}

function Sounds({ q }: { q: string }) {
  const { data, assetUrl } = useAnalysis();
  const list = useMemo(() => data.gamemaker!.sounds.filter((s) => !q || s.name.toLowerCase().includes(q)), [data, q]);
  const pg = useProgressive(list.length, 40, list);
  return (
    <section className="card">
      <table className="table">
        <thead>
          <tr>
            <th>{t("Nombre")}</th>
            <th>{t("Dónde está")}</th>
            <th>{t("Grupo")}</th>
            <th>{t("Escuchar")}</th>
          </tr>
        </thead>
        <tbody>
          {list.slice(0, pg.count).map((s) => (
            <tr key={s.name}>
              <td>
                <code>{s.name}</code>
              </td>
              <td className="small">
                {s.embedded ? t("dentro del juego") : <code>{s.file ?? s.source}</code>}
                {!s.file && <span className="pill warn">{t("no se encontró")}</span>}
              </td>
              <td className="small">{s.group}</td>
              <td>{s.file && assetUrl(s.file) && <audio className="mini-audio" controls preload="none" src={assetUrl(s.file)!} />}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {pg.more && <MoreMarker sentinel={pg.sentinel} shown={pg.count} total={list.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
    </section>
  );
}

function Objects({ q }: { q: string }) {
  const { data, assetUrl, link } = useAnalysis();
  const g = data.gamemaker!;
  const hasEvents = g.objects.some((o) => o.events !== undefined);
  const list = useMemo(() => g.objects.filter((o) => !q || o.name.toLowerCase().includes(q)), [g, q]);
  const pg = useProgressive(list.length, 80, list);
  const sprites = useMemo(() => new Map(g.sprites.map((s) => [s.name, s])), [g]);
  return (
    <section className="card">
      <p className="muted small">
        {hasEvents
          ? t("Qué eventos tiene cada objeto. Hacé clic en uno para ver su código.")
          : t("Los eventos de cada objeto no se pueden ver: el juego no trae su código.")}
      </p>
      <table className="table compact gm-objects">
        <thead>
          <tr>
            <th>{t("Objeto")}</th>
            <th>Sprite</th>
            {hasEvents && <th>{t("Eventos")}</th>}
          </tr>
        </thead>
        <tbody>
          {list.slice(0, pg.count).map((o) => {
            const s = o.sprite ? sprites.get(o.sprite) : undefined;
            return (
              <tr key={o.name}>
                <td>
                  <code>{o.name}</code>
                </td>
                <td>
                  {s?.file && assetUrl(s.file) && <img className="gm-icon" loading="lazy" src={assetUrl(s.file)!} alt="" />}
                  {o.sprite ? <code className="small">{o.sprite}</code> : <span className="muted small">{t("sin sprite")}</span>}
                </td>
                {hasEvents && (
                  <td className="small">
                    {o.parent && <div className="muted">{t("hereda de {p}", { p: o.parent })}</div>}
                    {o.events?.length ? (
                      o.events.map((e) => (
                        <a key={e} className="gm-event" href={link("codigo", `gml_Object_${o.name}_${e}`)}>
                          <code>{e}</code>
                        </a>
                      ))
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {pg.more && <MoreMarker sentinel={pg.sentinel} shown={pg.count} total={list.length} label={t("Mostrando {shown} de {total}… seguí bajando para ver más.")} />}
    </section>
  );
}
