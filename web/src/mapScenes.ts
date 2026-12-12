// Jugar: lo específico de cada motor para el escenario interactivo (MapStage): cómo se dibuja la room o el mapa,
// y dónde está cada cosa activable. No ejecuta nada del juego.
import { useEffect, useMemo, useState } from "react";
import { renderGmRoom } from "./gmroomdraw";
import type { Env } from "./pyeval";
import { drawMap, loadMap, loadMapImages, type Imgs, type RMMap } from "./rmmap";
import type { BodyChoice, GmRoom, GmSprite } from "./types";

export type Opt = { c: BodyChoice; ok: boolean | null };
export type Box = [number, number, number, number];
export type Scene = {
  key: string;
  width: number;
  height: number;
  /** dibuja la escena; devuelve las cajas de las instancias que se ven */
  draw: (cv: HTMLCanvasElement, isCancelled: () => boolean) => Promise<Map<number, Box> | null>;
  boxOf: (i: { x: number; y: number }) => Box;
  /** distancia en pantalla (px) por debajo de la cual dos marcas se juntan */
  merge: (scale: number) => number;
};

export function useGmScene(
  aid: string, roomName: string | null, sprites: Map<string, GmSprite>,
  assetUrl: (p: string) => string | null,
): { scene: Scene | null; error: string | null } {
  const [room, setRoom] = useState<GmRoom | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setRoom(null);
    setError(null);
    if (roomName === null) return;
    fetch(`/api/analyses/${aid}/gmroom?name=${encodeURIComponent(roomName)}`)
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        return body as GmRoom;
      })
      .then((r) => alive && setRoom(r), (e: Error) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [aid, roomName]);

  const scene = useMemo((): Scene | null => {
    if (!room) return null;
    return {
      key: `gm:${room.name}`,
      width: room.width,
      height: room.height,
      draw: async (cv, isCancelled) => {
        const hidden = new Set(room.layers.filter((l) => !l.visible).map((l) => l.name));
        const hits = await renderGmRoom(cv, room, sprites, assetUrl,
          { hidden, showInvisible: false, showViews: false, isCancelled });
        return hits && new Map(hits.map((h) => [h.inst.id, h.box]));
      },
      boxOf: ({ x, y }) => [x - 8, y - 8, 16, 16],
      merge: () => 32,
    };
  }, [room, sprites, assetUrl]);
  return { scene, error };
}

export function useRmScene(
  aid: string, mapId: number | null, env: Env, assetUrl: (p: string) => string | null,
): { scene: Scene | null; error: string | null } {
  const [loaded, setLoaded] = useState<{ map: RMMap; im: Imgs } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLoaded(null);
    setError(null);
    if (mapId === null) return;
    loadMap(aid, mapId).then(async (map) => {
      if (!map) return void (alive && setError(`Map${mapId}`));
      const im = await loadMapImages(map, assetUrl);
      if (alive) setLoaded({ map, im });
    });
    return () => {
      alive = false;
    };
  }, [aid, mapId, assetUrl]);

  const scene = useMemo((): Scene | null => {
    if (!loaded) return null;
    const { map, im } = loaded;
    const T = map.tile;
    const width = map.width * T, height = map.height * T;
    return {
      key: `rm:${map.id}`,
      width,
      height,
      draw: async (cv, isCancelled) => {
        if (isCancelled()) return null;
        cv.width = width;
        cv.height = height;
        drawMap(cv.getContext("2d")!, map, im, env, null, width, height, { x: 0, y: 0 });
        return new Map();
      },
      boxOf: ({ x, y }) => [x * T, y * T, T, T],
      merge: (scale) => Math.min(24, T * scale * 0.6), // dos eventos en tiles vecinos no se juntan
    };
  }, [loaded, env]);
  return { scene, error };
}
