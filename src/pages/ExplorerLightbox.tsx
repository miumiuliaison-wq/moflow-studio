import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ChevronLeft, ChevronRight, CircleHelp, Minus, Plus, Star, Trash2, X } from "lucide-react";
import type { ExplorerAsset } from "./ExplorerPage";

export function ExplorerLightbox({ asset, close, previous, next, star, remove, help, showHelp, metadata }: {
  asset: ExplorerAsset; close: () => void; previous: () => void; next: () => void;
  star: () => void; remove: () => void; help: () => void; showHelp: boolean; metadata: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const image = useRef<HTMLImageElement>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const video = asset.media_type === "video";
  function scale(value: number) {
    setZoom(value);
    if (value <= 1) setOffset({ x: 0, y: 0 });
  }
  const nativeScale = () => image.current?.naturalWidth ? image.current.naturalWidth / Math.max(1, image.current.clientWidth) : 1;
  useEffect(() => {
    const box = dialog.current;
    box?.showModal();
    return () => box?.close();
  }, []);
  useEffect(() => {
    const surface = stage.current;
    if (video || !surface) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      scale(Math.min(Math.max(5, nativeScale()), Math.max(1, zoom * Math.exp(-e.deltaY * .002))));
    };
    surface.addEventListener("wheel", onWheel, { passive: false });
    return () => surface.removeEventListener("wheel", onWheel);
  }, [video, zoom]);
  return <dialog ref={dialog} className="mf-lightbox" aria-label="素材灯箱" onCancel={e => {
    e.preventDefault(); if (showHelp) help(); else close();
  }}>
    <header><strong title={asset.filename}>{String(asset.meta?.title || asset.filename)}</strong>
      {!video && <div className="mf-lightbox-zoom">
        <button aria-label="缩小" onClick={() => scale(Math.max(1, zoom / 1.25))}><Minus size={16} /></button>
        <button onClick={() => { setOffset({ x: 0, y: 0 }); scale(nativeScale()); }}>1:1</button>
        <button aria-label="放大" onClick={() => scale(Math.min(12, zoom * 1.25))}><Plus size={16} /></button>
        <button onClick={() => scale(1)}>适应窗口</button>
      </div>}
      <button aria-label="快捷键" onClick={help}><CircleHelp size={18} /></button>
      <button aria-label="关闭灯箱" onClick={close} autoFocus><X size={22} /></button>
    </header>
    <div ref={stage} className={`mf-lightbox-stage${zoom > 1 ? " zoomed" : ""}`}
      onPointerDown={e => {
        if (video || zoom <= 1 || (e.target instanceof Element && e.target.closest("button"))) return;
        drag.current = { x: e.clientX - offset.x, y: e.clientY - offset.y };
        e.currentTarget.setPointerCapture(e.pointerId);
      }} onLostPointerCapture={() => { drag.current = null; }}
      onPointerMove={e => { if (drag.current) setOffset({ x: e.clientX - drag.current.x, y: e.clientY - drag.current.y }); }}>
      {video ? <video src={asset.media_url} controls autoPlay muted playsInline /> : <img ref={image} src={asset.media_url}
        alt={asset.filename} draggable={false} style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${zoom})` }} />}
      <button className="mf-lightbox-prev" aria-label="上一项" onClick={previous}><ChevronLeft size={25} /></button>
      <button className="mf-lightbox-next" aria-label="下一项" onClick={next}><ChevronRight size={25} /></button>
    </div>
    <aside><h2>素材信息</h2>{metadata}
      <div className="mf-lightbox-actions">
        <button onClick={star}><Star size={16} fill={asset.starred ? "currentColor" : "none"} /> {asset.starred ? "取消标星" : "标星"}</button>
        <button onClick={remove}><Trash2 size={16} /> 移入回收站</button>
      </div>
      {showHelp && <p className="mf-lightbox-help">← → 切换 · S 标星 · Delete 移入回收站 · Space 或 Esc 关闭</p>}
    </aside>
  </dialog>;
}
