import { keepPreviousData, useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, DragEvent, MouseEvent, PointerEvent, ReactNode } from "react";
import { Check, ChevronDown, ChevronRight, CircleHelp, Columns3, Folder, FolderOpen, FolderPlus,
  Grid2X2, Image as ImageIcon, Maximize2, PanelLeft, PanelRight, RefreshCw, Search, Star, Tag, Trash2, Upload, X } from "lucide-react";
import { api, useRead } from "../lib/api";
import { dragBadge, droppedFiles } from "../lib/explorerDrop";
import { ExplorerLightbox } from "./ExplorerLightbox";

export interface ExplorerAsset {
  id: string;
  rel_path: string;
  abs_path: string;
  filename: string;
  source: "crawled" | "generated";
  category: string;
  category_zh: string;
  subfolder: string;
  media_type: "image" | "video";
  size_bytes: number;
  mtime: number;
  width: number;
  height: number;
  duration: number;
  framing_label: string;
  framing_subtag: string;
  framing_confidence: number;
  starred: boolean;
  tags: string[];
  meta: Record<string, unknown>;
  thumb_url: string;
  media_url: string;
}

interface FolderNode { path: string; name: string; count: number }
interface FolderTree { folders: FolderNode[]; tags: { name: string; count: number }[]; total: number; starred: number }
interface Page { items: ExplorerAsset[]; page: number; total: number; page_size: number }
interface Mutation { count: number; assets?: ExplorerAsset[]; removed_ids?: string[]; undo_token?: string; skipped?: string[] }
type Filter = { folder?: string; quick: string; tag: string };
type View = "masonry" | "contain" | "cover";
type Command = { kind: "asset-name" | "folder-name" | "new-folder" | "move-assets" | "move-folder"; id: string; value: string; ids?: string[] };
type Menu = { x: number; y: number; asset?: ExplorerAsset; folder?: string };
type Drag = { ids: string[] } | { folder: string };
type Box = { x: number; y: number; candidates: { id: string; rect: DOMRect }[]; previous: Set<string>; moved: boolean };
type FolderShift = { old: string; next: string };

const PAGE_SIZE = 84;
const EMPTY: ExplorerAsset[] = [];
const FOLDER_DEFAULT: FolderNode = { path: "", name: "素材库", count: 0 };
const FRAMING: Record<string, string> = { full_body: "全身", three_quarter: "七分", half_body: "半身" };
const VIEWS = [["masonry", "原比例瀑布流", Columns3], ["contain", "完整适应", Maximize2], ["cover", "紧凑方格", Grid2X2]] as const;
const QUICK = [["", "全部"], ["image", "图片"], ["video", "视频"], ["full_body", "全身"], ["three_quarter", "七分"], ["half_body", "半身"], ["starred", "星标"]];
const inside = (value: string, root: string) => !root || value === root || value.startsWith(root + "/");
const parent = (value: string) => value.slice(0, Math.max(0, value.lastIndexOf("/")));
function savedWidth(side: string, fallback: number) {
  const value = Number(localStorage.getItem("moflow.explorer." + side));
  return value >= 172 && value <= 460 ? value : fallback;
}
function timecode(seconds: number) {
  const n = Math.round(seconds);
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
}
function MediaCard({ item, current, selected, choose, open, star, check, remove, drag, menu }: {
  item: ExplorerAsset; current: boolean; selected: boolean;
  choose: (event: MouseEvent) => void; open: () => void; star: () => void; check: () => void; remove: () => void;
  drag: (event: DragEvent) => void; menu: (event: MouseEvent) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [ready, setReady] = useState(false);
  const video = item.media_type === "video";
  return <article className={`asset-card${current || selected ? " selected" : ""}`} data-asset={item.id}
    style={{ "--asset-ratio": item.width && item.height ? item.width / item.height : .8 } as CSSProperties}
    onPointerEnter={e => { if (video && e.pointerType === "mouse" && !matchMedia("(prefers-reduced-motion: reduce)").matches) setPlaying(true); }}
    onPointerLeave={() => setPlaying(false)} onContextMenu={menu}>
    <button className="asset-hit" aria-label={item.filename} aria-pressed={current || selected} draggable
      onDragStart={drag} onClick={choose} onDoubleClick={open}>
      <img src={item.thumb_url} alt="" loading="lazy" decoding="async" draggable={false} className={ready ? "ready" : ""}
        onLoad={() => setReady(true)} onError={event => { event.currentTarget.hidden = true; }} />
      {playing && <video src={item.media_url} poster={item.thumb_url} autoPlay muted loop playsInline
        onError={() => setPlaying(false)} aria-hidden="true" />}
    </button>
    {selected && <span className="asset-selected"><Check size={12} /></span>}
    <div className="asset-actions">
      <span title={item.filename}>{video && item.duration > 0 ? timecode(item.duration) : item.filename}</span>
      <button aria-label={item.starred ? "取消标星" : "标星"} onClick={star}><Star size={15} fill={item.starred ? "currentColor" : "none"} /></button>
      <button aria-label={selected ? "取消选中" : "选中素材"} onClick={check}><Check size={16} /></button>
      <button aria-label="移入回收站" onClick={remove}><Trash2 size={14} /></button>
    </div>
  </article>;
}
function Divider({ side, width, resize }: { side: "left" | "right"; width: number; resize: (value: number) => void }) {
  const start = useRef<{ x: number; width: number } | undefined>(undefined);
  const direction = side === "left" ? 1 : -1;
  return <div className={`organizer-divider ${side}`} role="separator" tabIndex={0} aria-orientation="vertical"
    aria-label={side === "left" ? "调整目录宽度" : "调整详情宽度"} aria-valuemin={172} aria-valuemax={460} aria-valuenow={width}
    onPointerDown={event => { start.current = { x: event.clientX, width }; event.currentTarget.setPointerCapture(event.pointerId); }}
    onPointerMove={event => { if (start.current) resize(start.current.width + direction * (event.clientX - start.current.x)); }}
    onLostPointerCapture={() => { start.current = undefined; }}
    onKeyDown={event => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault(); event.stopPropagation(); resize(width + direction * (event.key === "ArrowRight" ? 10 : -10));
    }} />;
}
function Metadata({ item }: { item: ExplorerAsset }) {
  const fields = [["分辨率", item.width && item.height ? `${item.width} × ${item.height}` : "—"],
    [item.media_type === "video" ? "时长" : "构图", item.media_type === "video" ? timecode(item.duration) : FRAMING[item.framing_label] || "未分类"],
    ["文件大小", `${(item.size_bytes / 1048576).toFixed(2)} MB`], ["所在位置", item.rel_path],
    ["标签", item.tags.join(" · ") || "—"]];
  return <dl className="asset-meta">{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function ExplorerPage({ notify }: { notify: (message: string, undo?: () => void) => void }) {
  const client = useQueryClient();
  const [left, setLeft] = useState(() => matchMedia("(min-width: 760px)").matches);
  const [inspector, setInspector] = useState(false);
  const [leftWidth, setLeftWidth] = useState(() => savedWidth("left", 214));
  const [rightWidth, setRightWidth] = useState(() => savedWidth("right", 312));
  const [canvasWidth, setCanvasWidth] = useState(900);
  const [view, setView] = useState<View>("masonry");
  const [density, setDensity] = useState(5);
  const [filter, setFilter] = useState<Filter>({ quick: "", tag: "" });
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("mtime_desc");
  const [activeId, setActiveId] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expanded, setExpanded] = useState(new Set([""]));
  const [lightbox, setLightbox] = useState(false);
  const [help, setHelp] = useState(false);
  const [menu, setMenu] = useState<Menu>();
  const [command, setCommand] = useState<Command>();
  const [draftTags, setDraftTags] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const working = useRef(false), anchor = useRef(""), nextSelection = useRef(false);
  const undo = useRef<{ token: string; shift?: FolderShift } | undefined>(undefined);
  const currentDrag = useRef<Drag | undefined>(undefined), hover = useRef<HTMLElement | undefined>(undefined);
  const canvas = useRef<HTMLDivElement>(null), sentinel = useRef<HTMLDivElement>(null), input = useRef<HTMLInputElement>(null);
  const marquee = useRef<HTMLDivElement>(null), box = useRef<Box | undefined>(undefined);
  const tree = useRead<FolderTree>("/explorer/folders");
  const folders = tree.data?.folders ?? [FOLDER_DEFAULT];

  useEffect(() => {
    if (!canvas.current) return;
    const observer = new ResizeObserver(([entry]) => setCanvasWidth(entry.contentRect.width));
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(q.trim()), 160);
    return () => window.clearTimeout(timer);
  }, [q]);
  useEffect(() => {
    if (!menu) return;
    const close = (event: globalThis.PointerEvent) => {
      if (!(event.target instanceof Element && event.target.closest(".organizer-menu"))) setMenu(undefined);
    };
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [menu]);

  const query = new URLSearchParams({ sort, page_size: String(PAGE_SIZE), compact: "true" });
  if (filter.folder !== undefined) query.set("folder", filter.folder);
  if (filter.tag) query.set("tag", filter.tag);
  if (search) query.set("q", search);
  if (filter.quick === "image" || filter.quick === "video") query.set("media_type", filter.quick);
  else if (filter.quick === "starred") query.set("starred", "true");
  else if (filter.quick) query.set("framing", filter.quick);
  const base = "/explorer/items?" + query;
  const list = useInfiniteQuery({
    queryKey: ["explorer-assets", base], initialPageParam: 1, placeholderData: keepPreviousData,
    queryFn: ({ pageParam }) => api<Page>(base + "&page=" + pageParam),
    getNextPageParam: (last: Page) => last.page * last.page_size < last.total ? last.page + 1 : undefined,
  });
  const items = useMemo(() => list.data?.pages.flatMap(page => page.items) ?? EMPTY, [list.data]);
  const total = list.data?.pages[0]?.total ?? 0;
  const active = items.find(item => item.id === activeId);
  const columns = Math.max(1, Math.min(density, Math.floor(canvasWidth / 102)));
  const lanes = useMemo(() => {
    const result: ExplorerAsset[][] = Array.from({ length: columns }, () => []);
    const heights = Array(columns).fill(0) as number[];
    for (const item of items) {
      const lane = heights.indexOf(Math.min(...heights));
      result[lane].push(item);
      heights[lane] += (item.width && item.height ? item.height / item.width : 1.25) + .045;
    }
    return result;
  }, [items, columns]);
  useEffect(() => {
    if (!sentinel.current || !list.hasNextPage || list.isFetchingNextPage || list.isPlaceholderData) return;
    const observer = new IntersectionObserver(([entry]) => { if (entry.isIntersecting) void list.fetchNextPage(); },
      { root: canvas.current, rootMargin: "350px" });
    observer.observe(sentinel.current);
    return () => observer.disconnect();
  }, [list.hasNextPage, list.isFetchingNextPage, list.isPlaceholderData, list.fetchNextPage]);

  function changeFilter(next: Filter) {
    setFilter(next); setSelected(new Set()); setActiveId(""); anchor.current = ""; nextSelection.current = false;
    if (canvas.current) canvas.current.scrollTop = 0;
  }
  function shiftFolder(shift: FolderShift) {
    setFilter(value => value.folder !== undefined && inside(value.folder, shift.old)
      ? { ...value, folder: shift.next + value.folder.slice(shift.old.length) } : value);
    setExpanded(previous => new Set([...previous, parent(shift.next)].map(value => inside(value, shift.old)
      ? shift.next + value.slice(shift.old.length) : value)));
  }
  async function perform(task: () => Promise<Mutation>, label: (n: number) => string, shift?: FolderShift, undoing = false) {
    if (working.current) return false;
    working.current = true; setBusy(true); setMenu(undefined);
    try {
      const result = await task();
      if (shift) shiftFolder(shift);
      if (result.undo_token) undo.current = { token: result.undo_token, shift };
      else if (undoing) undo.current = undefined;
      if (result.removed_ids?.length || result.assets?.length) {
        const removed = new Set(result.removed_ids);
        const changed = new Map(result.assets?.map(item => [item.id, item]));
        client.setQueryData<typeof list.data>(["explorer-assets", base], old => old && {
          ...old, pages: old.pages.map(page => ({ ...page, items: page.items.flatMap(item => {
            if (removed.has(item.id)) return [];
            const next = changed.get(item.id);
            if (!next) return [item];
            if (filter.folder !== undefined && !next.rel_path.startsWith("library/" + (filter.folder ? filter.folder + "/" : ""))) return [];
            return [next];
          }) })),
        });
      }
      if (result.removed_ids?.includes(activeId)) { setActiveId(""); setLightbox(false); }
      if (result.removed_ids?.length || result.undo_token) setSelected(new Set());
      void Promise.all([client.invalidateQueries({ queryKey: ["explorer-assets"] }), tree.refetch()]);
      notify(label(result.count) + (result.skipped?.length ? `，跳过 ${result.skipped.length} 项` : ""),
        result.undo_token ? () => void undoLast(result.undo_token ?? undefined) : undefined);
      return true;
    } catch (error) { notify(error instanceof Error ? error.message : "文件操作失败"); return false; }
    finally { working.current = false; setBusy(false); }
  }
  function undoLast(requested?: string) {
    const action = undo.current;
    if (!action || (requested && action.token !== requested)) return;
    const shift = action.shift ? { old: action.shift.next, next: action.shift.old } : undefined;
    return perform(() => api<Mutation>("/explorer/undo", { undo_token: action.token }), () => "已撤销上次整理", shift, true);
  }
  function batch(action: string, ids: string[], tags?: string[]) {
    return perform(() => api<Mutation>("/explorer/batch", { action, asset_ids: ids, tags }), count =>
      action === "tag" ? `已为 ${count} 项添加标签` : action === "star" ? `已标星 ${count} 项` : `已取消 ${count} 项标星`);
  }
  const move = (ids: string[], folder: string) => perform(
    () => api<Mutation>("/explorer/move", { asset_ids: ids, folder }), count => `已移动 ${count} 项`);
  const trash = (ids: string[]) => perform(
    () => api<Mutation>("/explorer/trash", { asset_ids: ids }), count => `已将 ${count} 项移入回收站`);
  const moveFolder = (old: string, next: string) => perform(
    () => api<Mutation>("/explorer/folders", { path: old, destination: next }, "PATCH"),
    () => "文件夹已整理", old === next ? undefined : { old, next });

  async function importFiles(files: { file: File; path: string }[], folder: string) {
    if (!files.length) return;
    await perform(async () => {
      let count = 0;
      const skipped: string[] = [];
      for (let n = 0; n < files.length; n += 80) {
        const form = new FormData();
        const group = files.slice(n, n + 80);
        form.set("folder", folder);
        form.set("paths", JSON.stringify(group.map(entry => entry.path)));
        group.forEach(entry => form.append("files", entry.file, entry.file.name));
        const result = await api<Mutation>("/explorer/import", form);
        count += result.count; skipped.push(...result.skipped ?? []);
      }
      return { count, skipped };
    }, count => `已导入 ${count} 项`);
  }
  function toggle(id: string, withCurrent = true) {
    setSelected(previous => {
      const next = new Set(previous.size ? previous : withCurrent && activeId ? [activeId] : []);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
    anchor.current = id;
  }
  function choose(event: MouseEvent, item: ExplorerAsset) {
    setActiveId(item.id);
    if (event.shiftKey && anchor.current) {
      const from = items.findIndex(value => value.id === anchor.current), to = items.indexOf(item);
      const range = from < 0 ? [item.id] : items.slice(Math.min(from, to), Math.max(from, to) + 1).map(value => value.id);
      setSelected(new Set(event.ctrlKey || event.metaKey ? [...selected, ...range] : range));
    } else if (event.ctrlKey || event.metaKey) toggle(item.id);
    else { setSelected(new Set()); anchor.current = item.id; }
  }
  function open(item: ExplorerAsset) { setActiveId(item.id); setLightbox(true); }
  function step(delta: number) {
    const index = items.findIndex(item => item.id === activeId);
    const next = index < 0 ? items[delta > 0 ? 0 : items.length - 1] : items[index + delta];
    if (next) {
      setActiveId(next.id);
      if (!lightbox) canvas.current?.querySelector(`[data-asset="${next.id}"]`)?.scrollIntoView({ block: "nearest" });
    } else if (delta > 0 && list.hasNextPage && !list.isFetchingNextPage) {
      nextSelection.current = true; void list.fetchNextPage();
    }
  }
  useEffect(() => {
    if (nextSelection.current && !list.isFetchingNextPage) {
      nextSelection.current = false;
      const index = items.findIndex(item => item.id === activeId);
      if (items[index + 1]) setActiveId(items[index + 1].id);
    }
  }, [items, activeId, list.isFetchingNextPage]);
  async function selectAll() {
    try {
      const result = await api<{ ids: string[] }>(base + "&ids_only=true");
      if (result.ids.length > 20000) { notify("请先缩小筛选范围，再全选"); return; }
      setSelected(new Set(result.ids));
      if (!activeId && items[0]) setActiveId(items[0].id);
    } catch (error) { notify(error instanceof Error ? error.message : "全选失败"); }
  }
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      if (target?.closest("input,textarea,select,[contenteditable],video") || event.altKey || event.defaultPrevented) return;
      const key = event.key.toLowerCase();
      if (event.ctrlKey || event.metaKey) {
        if (key === "a") { event.preventDefault(); void selectAll(); }
        if (key === "z") { event.preventDefault(); void undoLast(); }
        return;
      }
      if (command && event.key !== "Escape") return;
      if (event.key === "Escape") {
        if (command) setCommand(undefined);
        else if (menu) setMenu(undefined);
        else if (help) setHelp(false);
        else if (lightbox) setLightbox(false);
        else if (selected.size) setSelected(new Set());
        else if (inspector) setInspector(false);
        else setActiveId("");
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault(); step(event.key === "ArrowLeft" ? -1 : 1);
      } else if (event.code === "Space" && (lightbox || !target?.closest("button") || target.closest(".asset-hit"))) {
        const id = target?.closest<HTMLElement>("[data-asset]")?.dataset.asset;
        const item = items.find(value => value.id === id) || active || items[0];
        if (item) { event.preventDefault(); if (lightbox) setLightbox(false); else open(item); }
      } else if (key === "i") {
        if (!active && items[0]) setActiveId(items[0].id);
        if (items.length) setInspector(value => !value);
      } else if (event.key === "?") setHelp(value => !value);
      else if (key === "s" && active) void batch(active.starred ? "unstar" : "star", [active.id]);
      else if (event.key === "Delete" && (active || selected.size)) {
        event.preventDefault(); void trash(lightbox && active ? [active.id] : selected.size ? [...selected] : [active!.id]);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function clearDrag() {
    currentDrag.current = undefined;
    hover.current?.classList.remove("drop-target"); hover.current = undefined;
  }
  function assetDrag(event: DragEvent, item: ExplorerAsset) {
    const ids = selected.has(item.id) ? [...selected] : [item.id];
    currentDrag.current = { ids };
    event.dataTransfer.effectAllowed = "copyMove";
    event.dataTransfer.setData("application/x-moflow-assets", JSON.stringify(ids));
    const download = new URL(item.media_url + "?download=true", location.href).href;
    event.dataTransfer.setData("DownloadURL", `application/octet-stream:${item.filename}:${download}`);
    event.dataTransfer.setData("text/uri-list", download);
    event.dataTransfer.setData("text/plain", item.abs_path);
    dragBadge(event.dataTransfer, `移动 ${ids.length} 项`);
  }
  function folderDrag(event: DragEvent, folder: string) {
    if (!folder) { event.preventDefault(); return; }
    currentDrag.current = { folder };
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("application/x-moflow-folder", folder);
    dragBadge(event.dataTransfer, `移动 ${folder.split("/").at(-1)}`);
  }
  function dropTarget(event: DragEvent) {
    const hit = (event.target as Element).closest<HTMLElement>("[data-drop]");
    if (!hit) return;
    const kind = hit.dataset.drop, value = hit.dataset.value ?? "", drag = currentDrag.current;
    if (!drag && event.dataTransfer.types.includes("Files") && (kind === "folder" || kind === "canvas")) return hit;
    if (drag && "ids" in drag && kind !== "canvas") return hit;
    if (drag && "folder" in drag && kind === "folder" && !inside(value, drag.folder)) return hit;
  }
  function dragOver(event: DragEvent) {
    const target = dropTarget(event);
    if (target || event.dataTransfer.types.includes("Files")) event.preventDefault();
    if (hover.current !== target) {
      hover.current?.classList.remove("drop-target");
      hover.current = target;
      target?.classList.add("drop-target");
    }
    if (target) event.dataTransfer.dropEffect = currentDrag.current ? "move" : "copy";
  }
  async function dropped(event: DragEvent) {
    event.preventDefault();
    const target = dropTarget(event), drag = currentDrag.current;
    const type = target?.dataset.drop, value = target?.dataset.value ?? "";
    const incoming = target && !drag && event.dataTransfer.types.includes("Files") ? droppedFiles(event.dataTransfer) : undefined;
    clearDrag();
    if (!target || working.current) return;
    if (incoming) {
      try { await importFiles(await incoming, type === "folder" ? value : filter.folder ?? ""); }
      catch (error) { notify(error instanceof Error ? error.message : "无法读取拖入的文件"); }
    } else if (drag && "folder" in drag) {
      const name = drag.folder.split("/").at(-1);
      if (name) void moveFolder(drag.folder, [value, name].filter(Boolean).join("/"));
    } else if (drag && "ids" in drag) {
      if (type === "folder") void move(drag.ids, value);
      else if (type === "star") void batch("star", drag.ids);
      else if (type === "trash") void trash(drag.ids);
      else if (type === "tag") void batch("tag", drag.ids, [value]);
    }
  }

  function beginBox(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || (event.target as Element).closest("[data-asset], button, input") || !canvas.current) return;
    const viewport = canvas.current.getBoundingClientRect();
    if (event.clientX >= viewport.left + canvas.current.clientWidth || event.clientY >= viewport.top + canvas.current.clientHeight) return;
    const candidates = [...canvas.current.querySelectorAll<HTMLElement>("[data-asset]")].flatMap(element => {
      const rect = element.getBoundingClientRect();
      return rect.bottom >= viewport.top && rect.top <= viewport.bottom && element.dataset.asset
        ? [{ id: element.dataset.asset, rect }] : [];
    });
    box.current = { x: event.clientX, y: event.clientY, candidates, moved: false,
      previous: event.ctrlKey || event.metaKey ? new Set(selected) : new Set() };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function moveBox(event: PointerEvent<HTMLDivElement>) {
    const start = box.current;
    if (!start || !marquee.current) return;
    if (!start.moved && Math.hypot(event.clientX - start.x, event.clientY - start.y) < 5) return;
    start.moved = true;
    const l = Math.min(start.x, event.clientX), t = Math.min(start.y, event.clientY);
    const r = Math.max(start.x, event.clientX), b = Math.max(start.y, event.clientY);
    Object.assign(marquee.current.style, { display: "block", left: l + "px", top: t + "px",
      width: (r - l) + "px", height: (b - t) + "px" });
    const next = new Set(start.previous);
    for (const { id, rect } of start.candidates) if (rect.left < r && rect.right > l && rect.top < b && rect.bottom > t) next.add(id);
    setSelected(previous => previous.size === next.size && [...previous].every(id => next.has(id)) ? previous : next);
  }
  function endBox() {
    if (!box.current) return;
    if (!box.current.moved) { setSelected(new Set()); setActiveId(""); }
    box.current = undefined;
    if (marquee.current) marquee.current.style.display = "none";
  }

  function context(event: MouseEvent, value: Pick<Menu, "asset" | "folder">) {
    event.preventDefault();
    setMenu({ ...value, x: Math.max(8, Math.min(event.clientX, window.innerWidth - 198)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - 240)) });
  }
  async function submit() {
    if (!command) return;
    const { kind, id, value, ids } = command;
    const name = value.trim();
    if (!name && !kind.startsWith("move-")) return;
    let success: boolean | undefined;
    if (kind === "asset-name") success = await perform(
      () => api<Mutation>("/explorer/rename", { asset_id: id, name }), () => "已重命名");
    else if (kind === "new-folder") {
      const folder = [id, name].filter(Boolean).join("/");
      success = await perform(async () => { await api("/explorer/folders", { path: folder }); return { count: 1 }; }, () => "文件夹已新建");
      if (success) setExpanded(expand => new Set([...expand, id]));
    } else if (kind === "folder-name") success = await moveFolder(id, [parent(id), name].filter(Boolean).join("/"));
    else if (kind === "move-folder") success = await moveFolder(id, [value, id.split("/").at(-1)].filter(Boolean).join("/"));
    else if (ids) success = await move(ids, value);
    if (success) setCommand(undefined);
  }
  function resize(side: "left" | "right", width: number) {
    const value = Math.max(172, Math.min(side === "left" ? 380 : 460, Math.round(width)));
    (side === "left" ? setLeftWidth : setRightWidth)(value);
    localStorage.setItem("moflow.explorer." + side, String(value));
  }

  const treeChildren = useMemo(() => {
    const result = new Map<string, FolderNode[]>();
    for (const node of folders) {
      if (!node.path) continue;
      const key = parent(node.path);
      const siblings = result.get(key) ?? [];
      siblings.push(node); result.set(key, siblings);
    }
    return result;
  }, [folders]);
  function folderRow(node: FolderNode, depth = 0): ReactNode {
    const children = treeChildren.get(node.path) ?? [], isOpen = expanded.has(node.path);
    return <div key={node.path}>
      <div className="folder-line" style={{ "--folder-depth": depth } as CSSProperties}>
        {!!children.length && <button className="folder-expand" aria-label={(isOpen ? "收起 " : "展开 ") + node.name}
          aria-expanded={isOpen} onClick={() => setExpanded(old => {
            const next = new Set(old);
            if (next.has(node.path)) next.delete(node.path); else next.add(node.path);
            return next;
          })}>{isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>}
        <button className="library-target" data-drop="folder" data-value={node.path} draggable={!!node.path}
          aria-pressed={filter.folder === node.path && !filter.tag} title={node.path || "素材库"}
          onDragStart={event => folderDrag(event, node.path)} onContextMenu={event => context(event, { folder: node.path })}
          onClick={() => changeFilter({ ...filter, folder: node.path, tag: "" })}>
          {isOpen && children.length ? <FolderOpen size={16} /> : <Folder size={16} />}
          <span>{node.name}</span><small>{node.count}</small>
        </button>
      </div>
      {isOpen && children.map(child => folderRow(child, depth + 1))}
    </div>;
  }
  const labels = [...new Set([...(tree.data?.tags.map(tag => tag.name) ?? []), ...draftTags])];
  const heading = filter.tag || folders.find(folder => folder.path === filter.folder)?.name || "全部素材";
  const card = (item: ExplorerAsset) => <MediaCard key={item.id} item={item} current={item.id === activeId}
    selected={selected.has(item.id)} choose={event => choose(event, item)} open={() => open(item)}
    star={() => void batch(item.starred ? "unstar" : "star", [item.id])} check={() => { setActiveId(item.id); toggle(item.id, false); }}
    remove={() => void trash([item.id])} drag={event => assetDrag(event, item)} menu={event => context(event, { asset: item })} />;

  return <div className={`library-shell${left ? " has-folders" : ""}`}
    style={{ "--left-width": `${leftWidth}px`, "--right-width": `${rightWidth}px`, "--columns": columns } as CSSProperties}
    onDragEnd={clearDrag} onDragOver={dragOver} onDragLeave={event => {
      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) {
        hover.current?.classList.remove("drop-target"); hover.current = undefined;
      }
    }} onDrop={event => void dropped(event)}>
    {left && <aside className="library-folders" aria-label="目录">
      <div className="folder-header"><button className="icon-button" aria-label="隐藏目录" title="隐藏目录" onClick={() => setLeft(false)}><PanelLeft size={16} /></button>
        <strong>末流</strong><span>资源管理器</span>
        <button className="icon-button" aria-label="新建文件夹" title="新建文件夹" onClick={() =>
          setCommand({ kind: "new-folder", id: filter.folder ?? "", value: "" })}><FolderPlus size={17} /></button></div>
      <div className="folder-scroll">
        <button className="library-target" aria-pressed={filter.folder === undefined && !filter.tag && filter.quick !== "starred"}
          onClick={() => changeFilter({ quick: "", tag: "" })}><ImageIcon size={16} /><span>全部素材</span><small>{tree.data?.total ?? total}</small></button>
        <button className="library-target" data-drop="star" aria-pressed={filter.quick === "starred"}
          onClick={() => changeFilter({ quick: "starred", tag: "" })}><Star size={16} /><span>星标</span><small>{tree.data?.starred ?? 0}</small></button>
        <div className="folder-section"><h2>文件夹</h2>{folderRow(folders[0])}</div>
        <div className="folder-section">
          <div className="tag-heading"><h2>标签</h2><button className="icon-button" aria-label="新建标签" title="新建标签" onClick={() => {
            const label = window.prompt("标签名称")?.trim();
            if (label) setDraftTags(previous => [...previous, label]);
          }}><Tag size={14} /></button></div>
          {labels.map(label => <button className="library-target" key={label} data-drop="tag" data-value={label}
            title={label} aria-pressed={filter.tag === label} onClick={() => changeFilter({ quick: "", tag: label })}>
            <span className="tag-dot" aria-hidden /><span>{label}</span><small>{tree.data?.tags.find(tag => tag.name === label)?.count ?? 0}</small>
          </button>)}
        </div>
      </div>
      <button className="library-target trash-target" data-drop="trash" title="拖到这里可移入回收站"
        aria-disabled={!selected.size && !active} onClick={() => void trash(selected.size ? [...selected] : active ? [active.id] : [])}>
        <Trash2 size={16} /><span>移入回收站</span>
      </button>
      <Divider side="left" width={leftWidth} resize={value => resize("left", value)} />
    </aside>}
    <section className="library-stage" aria-label="素材画布">
      <div className="library-toolbar">
        <button className="icon-button" aria-label={left ? "收起目录" : "展开目录"} title="切换目录" aria-pressed={left}
          onClick={() => setLeft(!left)}><PanelLeft size={18} /></button>
        <label className="library-search"><Search size={16} /><input aria-label="搜索素材" placeholder="搜索文件名或标签" value={q}
          onChange={event => { setQ(event.target.value); setSelected(new Set()); setActiveId(""); if (canvas.current) canvas.current.scrollTop = 0; }} /></label>
        <select className="toolbar-select" aria-label="快速筛选" value={filter.quick} onChange={event => changeFilter({ ...filter, quick: event.target.value })}>
          {QUICK.map(([id, label]) => <option value={id} key={id}>{label}</option>)}
        </select>
        <select className="toolbar-select" aria-label="排序方式" value={sort} onChange={event => {
          setSort(event.target.value); changeFilter(filter);
        }}><option value="mtime_desc">最新修改</option><option value="size_desc">大小</option>
          <option value="resolution_desc">分辨率</option><option value="name_asc">名称</option></select>
        <div className="view-picker" role="group" aria-label="视图模式">
          {VIEWS.map(([id, label, Icon]) => <button className="icon-button" key={id} aria-label={label} title={label}
            aria-pressed={view === id} onClick={() => setView(id)}><Icon size={16} /></button>)}
        </div>
        <input className="density-slider" type="range" min={3} max={8} value={density} aria-label="每行列数" title={`每行 ${columns} 列`}
          onChange={event => setDensity(Number(event.target.value))} />
        <button className="icon-button" aria-label="导入素材" title="导入素材" onClick={() => input.current?.click()}><Upload size={17} /></button>
        <input ref={input} hidden multiple type="file" accept="image/*,video/*" onChange={event => {
          void importFiles([...event.target.files ?? []].map(file => ({ file, path: file.name })), filter.folder ?? "");
          event.target.value = "";
        }} />
        <button className="icon-button" aria-label="增量刷新" title="增量刷新" disabled={busy} onClick={() =>
          void perform(() => api<{ total: number }>("/explorer/rescan", {}).then(scan => ({ count: scan.total })), count => `索引已刷新，共 ${count} 项`)}>
          <RefreshCw size={16} /></button>
        <button className="icon-button" aria-label="详情" title="详情 (I)" aria-pressed={inspector} disabled={!items.length}
          onClick={() => { if (!active && items[0]) setActiveId(items[0].id); setInspector(!inspector); }}><PanelRight size={18} /></button>
      </div>
      <div className="library-location"><strong>{heading}</strong><span>{total.toLocaleString()} 项</span>
        {selected.size > 0 && <><button className="subtle-button" onClick={() =>
          setCommand({ kind: "move-assets", id: "", value: filter.folder ?? "", ids: [...selected] })}>移动 {selected.size} 项</button>
          <button className="subtle-button" onClick={() => setSelected(new Set())}>取消选中</button></>}
        <button className="icon-button help-button" aria-label="快捷键" title="快捷键" aria-expanded={help} onClick={() => setHelp(!help)}><CircleHelp size={17} /></button>
      </div>
      <div className="library-canvas" data-drop="canvas" ref={canvas} onPointerDown={beginBox}
        onPointerMove={moveBox} onLostPointerCapture={endBox}>
        {list.isError ? <div className="library-empty"><strong>无法读取素材</strong>
          <button className="plain-button" onClick={() => void list.refetch()}>重试</button></div> :
          !items.length ? <div className="library-empty"><ImageIcon size={29} />
            <strong>{list.isPending ? "正在载入素材" : "这里还没有素材"}</strong>
            {!list.isPending && <button className="plain-button" onClick={() => input.current?.click()}>导入图片或视频</button>}
          </div> : <div className={`media-grid ${view}`} aria-busy={list.isPlaceholderData}>
            {view === "masonry" ? lanes.map((lane, i) => <div key={i} className="media-lane">{lane.map(card)}</div>) : items.map(card)}
          </div>}
        <div ref={sentinel} className="library-sentinel" aria-live="polite">{list.isFetchingNextPage ? "正在加载更多…" : ""}</div>
      </div>
      {help && !lightbox && <aside className="library-help" aria-label="键盘快捷键">
        <strong>快捷键</strong>
        <span>← / → 切换素材</span><span>Space 打开或关闭灯箱</span><span>I 详情 · S 标星</span>
        <span>Delete 移入回收站</span><span>Ctrl+A 全选 · Ctrl+Z 撤销</span><span>Esc 关闭或取消选中</span>
      </aside>}
      {inspector && active && <aside className="library-inspector" aria-label="素材详情">
        <Divider side="right" width={rightWidth} resize={value => resize("right", value)} />
        <div className="inspector-header"><strong>详情</strong>
          <button className="icon-button" aria-label="关闭详情" onClick={() => setInspector(false)}><X size={18} /></button></div>
        <button className="inspector-preview" aria-label="打开灯箱" onClick={() => open(active)}>
          <img src={active.thumb_url} alt="" loading="lazy" decoding="async" /></button>
        <strong className="inspector-filename">{active.filename}</strong><Metadata item={active} />
      </aside>}
    </section>
    <div className="marquee" ref={marquee} />
    {menu && <div className="organizer-menu" style={{ left: menu.x, top: menu.y }} aria-label="素材操作">
      {menu.asset ? <>
        <button onClick={() => void perform(async () => {
          await api("/explorer/reveal", { asset_id: menu.asset!.id }); return { count: 0 };
        }, () => "已在资源管理器中定位")}>在资源管理器中显示</button>
        <button onClick={() => {
          const path = menu.asset!.abs_path; setMenu(undefined);
          void navigator.clipboard.writeText(path).then(() => notify("已复制本地路径"), () => notify("无法访问剪贴板"));
        }}>复制本地路径</button>
        <button onClick={() => { setCommand({ kind: "asset-name", id: menu.asset!.id, value: menu.asset!.filename }); setMenu(undefined); }}>重命名</button>
        <button onClick={() => {
          const asset = menu.asset!;
          setCommand({ kind: "move-assets", id: "", value: filter.folder ?? "", ids: selected.has(asset.id) ? [...selected] : [asset.id] });
          setMenu(undefined);
        }}>移动到文件夹</button>
        <button className="danger" onClick={() => {
          const id = menu.asset!.id;
          void trash(selected.has(id) ? [...selected] : [id]);
        }}>移入回收站</button>
      </> : menu.folder !== undefined && <>
        <button onClick={() => { setCommand({ kind: "new-folder", id: menu.folder!, value: "" }); setMenu(undefined); }}>新建子文件夹</button>
        {!!menu.folder && <>
          <button onClick={() => {
            setCommand({ kind: "folder-name", id: menu.folder!, value: menu.folder!.split("/").at(-1) ?? "" }); setMenu(undefined);
          }}>重命名文件夹</button>
          <button onClick={() => { setCommand({ kind: "move-folder", id: menu.folder!, value: "" }); setMenu(undefined); }}>移动文件夹</button>
          <button className="danger" onClick={() => {
            const path = menu.folder!;
            void perform(async () => {
              await api("/explorer/folders", { path }, "DELETE");
              if (filter.folder === path) setFilter(current => ({ ...current, folder: parent(path) }));
              return { count: 1 };
            }, () => "已移除空文件夹");
          }}>移除空文件夹</button>
        </>}
      </>}
    </div>}
    {command && <div className="organizer-shade" onPointerDown={event => {
      if (event.target === event.currentTarget && !busy) setCommand(undefined);
    }}>
      <form className="organizer-dialog" role="dialog" aria-modal="true" aria-label="整理素材"
        onKeyDown={event => { if (event.key === "Escape" && !busy) { event.stopPropagation(); setCommand(undefined); } }}
        onSubmit={event => { event.preventDefault(); void submit(); }}>
        <h2>{{ "asset-name": "重命名素材", "folder-name": "重命名文件夹", "new-folder": "新建文件夹",
          "move-folder": "移动文件夹", "move-assets": "移动素材" }[command.kind]}</h2>
        {command.kind.startsWith("move-") ? <select autoFocus aria-label="目标文件夹" value={command.value}
          onChange={event => setCommand({ ...command, value: event.target.value })}>
          {folders.filter(folder => command.kind !== "move-folder" || !inside(folder.path, command.id))
            .map(folder => <option key={folder.path} value={folder.path}>{folder.path || "素材库"}</option>)}
        </select> : <input autoFocus aria-label="名称" maxLength={240} value={command.value}
          onChange={event => setCommand({ ...command, value: event.target.value })} />}
        <div><button type="button" disabled={busy} onClick={() => setCommand(undefined)}>取消</button>
          <button className="primary-button" disabled={busy || (!command.kind.startsWith("move-") && !command.value.trim())}>确认</button></div>
      </form>
    </div>}
    {lightbox && active && <ExplorerLightbox key={active.id} asset={active} close={() => setLightbox(false)}
      previous={() => step(-1)} next={() => step(1)} star={() => void batch(active.starred ? "unstar" : "star", [active.id])}
      remove={() => void trash([active.id])} help={() => setHelp(value => !value)} showHelp={help} metadata={<Metadata item={active} />} />}
  </div>;
}
