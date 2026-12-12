// GameMaker: Mundo. Lista de rooms y la room elegida dibujada con sus capas (fondos, tiles, assets, instancias).
// Clic en una instancia para ver su objeto. No se ejecuta nada del juego: es lo que muestra el editor de rooms.
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n";
import { Empty } from "../components";
import { useAnalysis } from "../store";
import type { GmLayer, GmRoom } from "../types";
import { renderGmRoom, type Hit } from "../gmroomdraw";
import { fmt } from "../util";

export default function GmWorld({ room }: { room: string | null }) {
  const { data, aid, link, assetUrl } = useAnalysis();
  const g = data.gamemaker!;
  const [q, setQ] = useState("");
  const order = useMemo(() => {
    const inOrder = new Set(g.room_order);
    return [...g.room_order, ...g.rooms.map((r) => r.name).filter((n) => !inOrder.has(n))];
  }, [g]);
  const sizes = useMemo(() => new Map(g.rooms.map((r) => [r.name, r])), [g]);
  const current = room ?? g.start_room ?? order[0] ?? null;
  const list = order.filter((n) => !q || n.toLowerCase().includes(q.trim().toLowerCase()));
  const canPreview = assetUrl("x") !== null;

  return (
    <div className="gm-world">
      <aside className="gm-world-list">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("Buscar room…")} />
        <ol>
          {list.map((n) => (
            <li key={n}>
              <a className={n === current ? "active" : ""} href={link("mundo", n)}>
                <code>{n}</code>
                {n === g.start_room && <span className="pill start">{t("inicio")}</span>}
                <span className="muted small"> {sizes.get(n)?.width}×{sizes.get(n)?.height}</span>
              </a>
            </li>
          ))}
        </ol>
      </aside>
      <section className="gm-world-main">
        {!canPreview ? (
          <Empty>{t("Las vistas previas solo funcionan con juegos abiertos por ruta (carpeta o .zip en tu PC), no con archivos subidos o JSON.")}</Empty>
        ) : current ? (
          <RoomView key={`${aid}/${current}`} name={current} />
        ) : (
          <Empty>{t("El juego no tiene rooms.")}</Empty>
        )}
      </section>
    </div>
  );
}

function RoomView({ name }: { name: string }) {
  const { data, aid, assetUrl } = useAnalysis();
  const g = data.gamemaker!;
  const [room, setRoom] = useState<GmRoom | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number | "fit">("fit");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [showInvisible, setShowInvisible] = useState(true);
  const [showViews, setShowViews] = useState(true);
  const [sel, setSel] = useState<Hit | null>(null);
  const [loading, setLoading] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const hits = useRef<Hit[]>([]);
  const [wrapWidth, setWrapWidth] = useState(0);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWrapWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, [room]);
  const sprites = useMemo(() => new Map(g.sprites.map((s) => [s.name, s])), [g]);

  useEffect(() => {
    setRoom(null);
    setError(null);
    setSel(null);
    fetch(`/api/analyses/${aid}/gmroom?name=${encodeURIComponent(name)}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as GmRoom;
      })
      .then((r) => {
        setRoom(r);
        setHidden(new Set(r.layers.filter((l) => !l.visible).map((l) => l.name)));
      }, (e: Error) => setError(e.message));
  }, [aid, name]);

  // dibujar
  useEffect(() => {
    if (!room || !canvas.current) return;
    let cancelled = false;
    setLoading(true);
    renderGmRoom(canvas.current, room, sprites, assetUrl, { hidden, showInvisible, showViews, isCancelled: () => cancelled }).then((h) => {
      if (!h) return;
      hits.current = h;
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [room, hidden, showInvisible, showViews, sprites, assetUrl]);

  if (error) return <div className="banner err">{error}</div>;
  if (!room)
    return (
      <div className="center-msg">
        <div className="spinner" />
      </div>
    );

  // "Ajustar": que entre a lo ancho, agrandando las rooms chicas hasta 3× (pixel art)
  const fit = wrapWidth > 0 ? Math.min(3, (wrapWidth - 4) / room.width) : 1;
  const scale = zoom === "fit" ? Math.max(0.05, fit) : zoom;

  const onClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * room.width;
    const y = ((e.clientY - r.top) / r.height) * room.height;
    // la de arriba es la última que se dibujó
    const hit = [...hits.current].reverse().find((h) => x >= h.box[0] && x <= h.box[0] + h.box[2] && y >= h.box[1] && y <= h.box[1] + h.box[3]);
    setSel(hit ?? null);
  };

  const counts = room.layers.reduce((acc, l) => acc + (l.instances?.length ?? 0), 0);

  return (
    <div className="gm-room">
      <div className="toolbar">
        <h2 style={{ margin: 0 }}>
          {room.name} {room.caption && <span className="muted small">· {room.caption}</span>}
        </h2>
        <span className="muted small">
          {room.width}×{room.height} · {t("{n} instancias", { n: fmt(counts) })}
          {room.persistent && ` · ${t("persistente")}`}
          {room.creation_code && ` · ${t("tiene código de creación")}`}
        </span>
        {loading && <span className="muted small">{t("Cargando imágenes…")}</span>}
        <span className="grow" />
        <select value={String(zoom)} onChange={(e) => setZoom(e.target.value === "fit" ? "fit" : Number(e.target.value))}>
          <option value="fit">{t("Ajustar")}</option>
          {[0.25, 0.5, 1, 2, 3, 4].map((z) => (
            <option key={z} value={z}>
              {z * 100}%
            </option>
          ))}
        </select>
      </div>
      <div className="toolbar gm-layers">
        <span className="muted small">{t("Capas")}:</span>
        {room.layers.map((l) => (
          <label key={`${l.id}-${l.name}`} className="check" title={`${l.type} · depth ${l.depth}`}>
            <input type="checkbox" checked={!hidden.has(l.name)}
              onChange={() => {
                const n = new Set(hidden);
                if (n.has(l.name)) n.delete(l.name);
                else n.add(l.name);
                setHidden(n);
              }} />
            {layerIcon(l)} {l.name}
          </label>
        ))}
        <label className="check">
          <input type="checkbox" checked={showInvisible} onChange={(e) => setShowInvisible(e.target.checked)} />
          {t("Objetos invisibles")}
        </label>
        {room.views.length > 0 && (
          <label className="check">
            <input type="checkbox" checked={showViews} onChange={(e) => setShowViews(e.target.checked)} />
            {t("Vistas (cámara)")}
          </label>
        )}
      </div>
      <div className="gm-room-body">
        <div className="gm-canvas-wrap" ref={wrap}>
          <canvas ref={canvas} onClick={onClick} style={{ width: room.width * scale, height: room.height * scale }} />
          {sel && (
            <div className="gm-sel" style={{
              left: sel.box[0] * scale, top: sel.box[1] * scale, width: Math.max(4, sel.box[2] * scale), height: Math.max(4, sel.box[3] * scale),
            }} />
          )}
        </div>
        <aside className="gm-inspector">
          {sel ? <InstanceInfo hit={sel} /> : <p className="muted small">{t("Hacé clic en una instancia para ver qué objeto es.")}</p>}
          {room.warnings.length > 0 && room.warnings.map((w, i) => <p key={i} className="small warn">{w}</p>)}
        </aside>
      </div>
    </div>
  );
}

function layerIcon(l: GmLayer): string {
  return { background: "🖼", tiles: "▦", instances: "●", assets: "◆" }[l.type] ?? "·";
}

function InstanceInfo({ hit }: { hit: Hit }) {
  const { data, assetUrl, link } = useAnalysis();
  const i = hit.inst;
  const events = data.gamemaker!.objects.find((o) => o.name === i.object)?.events ?? [];
  return (
    <div>
      <h3 style={{ margin: "0 0 6px" }}>
        <code>{i.object ?? "?"}</code>
      </h3>
      {i.sprite && <img className="gm-inspector-img" src={assetUrl(`sprites/${i.sprite}/0.png`)!} alt="" />}
      <table className="table compact">
        <tbody>
          <tr><th>{t("Sprite")}</th><td>{i.sprite ? <code>{i.sprite}</code> : <span className="muted">{t("sin sprite")}</span>}</td></tr>
          <tr><th>{t("Posición")}</th><td>{i.x}, {i.y}</td></tr>
          {(i.sx !== 1 || i.sy !== 1) && <tr><th>{t("Escala")}</th><td>{i.sx} × {i.sy}</td></tr>}
          {i.rot !== 0 && <tr><th>{t("Rotación")}</th><td>{i.rot}°</td></tr>}
          {i.frame !== 0 && <tr><th>{t("Cuadro")}</th><td>{i.frame}</td></tr>}
          <tr><th>{t("Capa")}</th><td>{hit.layer}</td></tr>
          <tr><th>{t("Id")}</th><td>{i.id}</td></tr>
          {!i.visible && <tr><th /><td className="muted">{t("El objeto es invisible: no se ve al jugar.")}</td></tr>}
          {i.creation_code && <tr><th /><td className="muted">{t("Tiene código de creación propio.")}</td></tr>}
        </tbody>
      </table>
      {events.length > 0 ? (
        <p className="small">
          {t("Eventos:")}{" "}
          {events.map((e) => (
            <a key={e} className="gm-event" href={link("codigo", `gml_Object_${i.object}_${e}`)}>
              <code>{e}</code>
            </a>
          ))}
        </p>
      ) : (
        <p className="muted small">{t("El objeto no tiene eventos con código.")}</p>
      )}
    </div>
  );
}
