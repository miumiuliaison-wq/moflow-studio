import { useState, type DragEvent, type FormEvent } from "react";
import { Download, ImageOff, Search, ShieldCheck, Sparkles, Upload } from "lucide-react";
import { RealismReport } from "../components/charts/RealismReport";
import { Badge, Empty, Load, Panel, Tabs, useAction, type PageProps } from "../components/ui/kit";
import { api, query, useRead } from "../lib/api";
import { assetTitle, splitWords, type Account, type Asset, type Audit, type Candidate, type CatalogCategory, type CatalogItem, type Job, type Prompt, type Region, type State, type VideoPlatform } from "../lib/types";

const tabs = [
  ["characters", "人物母版"], ["outfits", "服装"], ["scenes", "场景"], ["dances", "舞蹈参考"],
  ["images", "采集图片"], ["videos", "采集视频"], ["prompts", "提示词库"], ["realism", "真实度检测"], ["local", "本地素材"],
] as const;
type Tab = typeof tabs[number][0];

function Gallery({ category }: { category: CatalogCategory }) {
  const catalog = useRead<{ items: CatalogItem[] }>("/catalog/" + category);
  const [crop, setCrop] = useState(false);
  const rows = (catalog.data?.items ?? []).filter(item => !crop || item.headless);
  return <Panel title={tabs.find(([key]) => key === category)?.[1]} action={category === "outfits" &&
    <Tabs values={[["raw", "原图"], ["crop", "无头裁切"]]} current={crop ? "crop" : "raw"} select={key => setCrop(key === "crop")} />}>
    <Load pending={catalog.isPending} error={catalog.error} retry={() => void catalog.refetch()} />
    {catalog.data && !rows.length && <Empty title={crop ? "暂无通过骨骼审核的裁切图。" : "这个分类暂无素材。"} />}
    <div className="ab-gallery">{rows.map(item => {
      const src = "/api/v1/catalog/" + category + "/" + item.id + "/file" + (crop ? "?variant=headless" : "");
      return <figure key={item.id}>
        {category === "dances"
          ? <video src={src} preload="metadata" muted loop playsInline controls
            onMouseEnter={e => void e.currentTarget.play().catch(() => {})} onMouseLeave={e => e.currentTarget.pause()} />
          : <a href={src} target="_blank" rel="noreferrer"><img src={src} loading="lazy" alt={item.title} /></a>}
        <figcaption><b>{item.title}</b><small>{item.tag}</small></figcaption>
      </figure>;
    })}</div>
  </Panel>;
}

function Progress({ jobId }: { jobId: string }) {
  const job = useRead<Job>("/atelier/jobs/" + jobId, { active: Boolean(jobId), interval: 3000 });
  if (!jobId) return null;
  return <div className="ab-drop ab-stack" aria-live="polite">
    <Load pending={job.isPending} error={job.error} retry={() => void job.refetch()} />
    {job.data && <><div className="ab-row spread"><strong>{job.data.message}</strong><Badge>{job.data.state}</Badge></div>
      <progress value={job.data.progress} max={1} aria-label="任务进度" /></>}
  </div>;
}

function ImageCrawl({ notify }: Pick<PageProps, "notify">) {
  const [prompt, setPrompt] = useState("");
  const [region, setRegion] = useState<Region>("all");
  const [count, setCount] = useState(8);
  const [excluded, setExcluded] = useState("");
  const [jobId, setJob] = useState("");
  const act = useAction(notify);
  return <Panel title="按提示词采集穿搭图"><form className="ab-stack" onSubmit={e => {
    e.preventDefault();
    void act.run(async () => {
      const result = await api<{ job_id: string }>("/crawl/images", { prompt, region, count, exclude_words: splitWords(excluded) });
      setJob(result.job_id);
    }, [], "图片采集已排队");
  }}>
    <label>穿搭描述<textarea required maxLength={300} value={prompt} onChange={e => setPrompt(e.target.value)}
      placeholder="学院风针织开衫，竖屏全身，浅色百褶裙" /></label>
    <div className="ab-row">
      <label>来源<select value={region} onChange={e => setRegion(e.target.value as Region)}>
        <option value="all">全部公开来源</option><option value="domestic">国内电商与花瓣</option><option value="intl">海外 Shopify</option>
      </select></label>
      <label>目标数量<input type="number" min={1} max={30} required value={count} onChange={e => setCount(Number(e.target.value))} /></label>
    </div>
    <label>排除词<input value={excluded} onChange={e => setExcluded(e.target.value)} placeholder="例如拼图、商品平铺" /></label>
    <div className="ab-steps">搜索公开图源 <span>→</span> 骨骼审核 <span>→</span> 无头裁切 <span>→</span> 服装库</div>
    <div><button className="ab-primary" disabled={act.busy}><Search size={15} />启动图片采集</button></div>
    <Progress jobId={jobId} />
  </form></Panel>;
}

function VideoCrawl({ notify }: Pick<PageProps, "notify">) {
  const [keyword, setKeyword] = useState("");
  const [platform, setPlatform] = useState<VideoPlatform>("douyin");
  const [accountId, setAccount] = useState("");
  const [length, setLength] = useState(20);
  const [items, setItems] = useState<Candidate[]>();
  const [jobId, setJob] = useState("");
  const [submitted, setSubmitted] = useState<{ keyword: string; platform: VideoPlatform; account_id: string; max_duration: number }>();
  const accounts = useRead<Account[]>("/accounts");
  const act = useAction(notify);
  const options = (accounts.data ?? []).filter(a => a.platform === platform);
  return <Panel title="按提示词采集舞蹈视频"><div className="ab-stack">
    <form className="ab-stack" onSubmit={e => {
      e.preventDefault();
      const body = { keyword, platform, account_id: options.some(a => a.id === accountId) ? accountId : "default", max_duration: length };
      setItems(undefined);
      void act.run(async () => {
        const result = await api<{ items: Candidate[] }>("/crawl/videos", body);
        setItems(result.items); setSubmitted(body);
      });
    }}>
      <label>关键词<input required maxLength={200} value={keyword} onChange={e => setKeyword(e.target.value)} placeholder="甜妹手势舞 竖屏" /></label>
      <div className="ab-row">
        <label>平台<select value={platform} onChange={e => { setPlatform(e.target.value as VideoPlatform); setAccount(""); }}>
          <option value="douyin">抖音</option><option value="bilibili">B站</option><option value="kuaishou">快手</option>
        </select></label>
        <label>时长上限（秒）<input type="number" min={5} max={120} required value={length} onChange={e => setLength(Number(e.target.value))} /></label>
        {options.length > 0 && <label>搜索账号<select value={accountId} onChange={e => setAccount(e.target.value)}>
          <option value="">默认</option>{options.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select></label>}
      </div>
      <div><button className="ab-primary" disabled={act.busy}><Search size={15} />搜索候选视频</button></div>
    </form>
    <Progress jobId={jobId} />
    {items?.length === 0 && <Empty title="没有符合条件的候选。可调整关键词或时长上限。" />}
    <div className="ab-gallery">{items?.map(item => <figure key={item.id}>
      {item.cover ? <img src={item.cover} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="ab-media-placeholder"><ImageOff size={24} /></div>}
      <figcaption><b>{item.title}</b><small>{item.duration ? item.duration + " 秒" : "时长待检测"}</small>
        <a href={item.source} target="_blank" rel="noreferrer">平台预览</a>
        <button disabled={act.busy || !submitted} onClick={() => void act.run(async () => {
          const result = await api<{ job_id: string }>("/crawl/videos", { ...submitted, candidate_id: item.id });
          setJob(result.job_id);
        }, [], "视频下载与质检已排队")}><Download size={14} />下载并质检</button>
      </figcaption>
    </figure>)}</div>
  </div></Panel>;
}

function Prompts({ notify, initial }: Pick<PageProps, "notify"> & { initial: string }) {
  const [search, setSearch] = useState(initial);
  const [model, setModel] = useState("");
  const [scene, setScene] = useState("park_walk");
  const [outfit, setOutfit] = useState("");
  const [extra, setExtra] = useState("");
  const [compiled, setCompiled] = useState<{ prompt: string; removed_slop_words: string[] }>();
  const results = useRead<{ items: Prompt[] }>("/prompts/search" + query({ query: search, model, limit: 30 }));
  const act = useAction(notify);
  return <div className="ab-columns">
    <Panel title="开源提示词" action={<button disabled={act.busy} onClick={() => void act.run(() => api("/prompts/sync", {}), ["/prompts/search"], "提示词库已同步")}>同步索引</button>}>
      <div className="ab-stack">
        <label>搜索提示词<input value={search} onChange={e => setSearch(e.target.value)} /></label>
        <label>目标模型<select value={model} onChange={e => setModel(e.target.value)}>
          <option value="">全部模型</option><option value="hailuo_i2v">海螺图生视频</option><option value="hailuo_video_edit">海螺视频编辑</option>
          <option value="flux_kontext">FLUX Kontext</option><option value="qwen_image_edit">Qwen Image Edit</option>
        </select></label>
        <Load pending={results.isPending} error={results.error} retry={() => void results.refetch()} />
        {results.data?.items.length === 0 && <Empty title="没有匹配的提示词。" />}
        {results.data?.items.map((item, i) => <details className="ab-list-item" key={item.id ?? i}><summary>{item.title}</summary>
          <p className="ab-answer">{item.prompt}</p>
          <div className="ab-row"><small>{item.source}</small><button onClick={() => setExtra(item.prompt.slice(0, 2000))}>送入编译器</button></div>
        </details>)}
      </div>
    </Panel>
    <Panel title="六维写实编译器"><form className="ab-stack" onSubmit={e => {
      e.preventDefault();
      void act.run(async () => setCompiled(await api("/prompts/compile", {
        model: model || "hailuo_i2v", scene, ...(outfit.trim() ? { outfit_desc: outfit } : {}), extra_notes: extra,
      })));
    }}>
      <label>场景标识<input required value={scene} onChange={e => setScene(e.target.value)} /></label>
      <label>服装描述<textarea rows={2} maxLength={1000} value={outfit} onChange={e => setOutfit(e.target.value)} /></label>
      <label>补充提示词<textarea rows={3} maxLength={2000} value={extra} onChange={e => setExtra(e.target.value)} /></label>
      <button className="ab-primary" disabled={act.busy}><Sparkles size={15} />编译提示词</button>
      {compiled && <><p className="ab-answer">{compiled.prompt}</p>
        {!!compiled.removed_slop_words.length && <small>已移除 {compiled.removed_slop_words.join("、")}</small>}
        <button type="button" onClick={() => void act.run(() => navigator.clipboard.writeText(compiled.prompt), [], "已复制提示词")}>复制</button></>}
    </form></Panel>
  </div>;
}

function AuditPanel({ assets, initial, notify }: Pick<PageProps, "notify"> & { assets: Asset[]; initial: string }) {
  const [report, setReport] = useState<Audit>();
  const [asset, setAsset] = useState(initial);
  const [anchor, setAnchor] = useState("");
  const [file, setFile] = useState<File>();
  const act = useAction(notify);
  function drop(e: DragEvent) { e.preventDefault(); setFile(e.dataTransfer.files[0]); }
  function submit(e: FormEvent) {
    e.preventDefault();
    setReport(undefined);
    void act.run(async () => {
      if (file) {
        const payload = new FormData();
        payload.append("file", file);
        setReport(await api("/realism/audit" + query({ anchor_id: anchor }), payload));
      } else {
        setReport(await api("/realism/audit/asset", { asset_id: asset, anchor_id: anchor || null }));
      }
    }, ["/atelier/overview", "/realism/reports"]);
  }
  return <Panel title="四层真实度检测"><form className="ab-stack" onSubmit={submit}>
    <div className="ab-drop" onDragOver={e => e.preventDefault()} onDrop={drop}>
      <label><span className="ab-row"><Upload size={15} />拖放或选择图片／视频</span>
        <input type="file" accept="image/png,image/jpeg,image/webp,video/*" onChange={e => setFile(e.target.files?.[0])} /></label>
      {file && <div className="ab-row"><small>{file.name}</small><button type="button" onClick={() => setFile(undefined)}>使用本地素材</button></div>}
    </div>
    {!file && <label>本地素材<select value={asset} required onChange={e => setAsset(e.target.value)}>
      <option value="">选择待检素材</option>{assets.map(a => <option key={a.id} value={a.id}>{assetTitle(a)}</option>)}
    </select></label>}
    <label>锁脸对比参照（可选）<select value={anchor} onChange={e => setAnchor(e.target.value)}>
      <option value="">使用后端默认母版</option>{assets.filter(a => a.kind === "image").map(a => <option key={a.id} value={a.id}>{assetTitle(a)}</option>)}
    </select></label>
    <button className="ab-primary" disabled={act.busy || (!file && !asset)}><ShieldCheck size={15} />{act.busy ? "质检中…" : "开始检测"}</button>
    {report && <RealismReport report={report} />}
  </form></Panel>;
}

export function AssetsCrawlerPage({ route, state, navigate, notify }: PageProps & { route: string; state?: State }) {
  const [, segment, selection = ""] = route.split("/");
  const tab: Tab = tabs.find(([id]) => id === segment)?.[0] ?? "characters";
  const assets = (state?.assets ?? []).filter(asset => asset.available !== false);
  const [filter, setFilter] = useState("");
  const [localLimit, setLocalLimit] = useState(30);
  const local = assets.filter(a => (selection ? a.id === selection : true) && assetTitle(a).toLowerCase().includes(filter.toLowerCase()));
  let initialPrompt = "";
  try { initialPrompt = decodeURIComponent(selection); } catch { initialPrompt = ""; }
  return <div className="ab-stack">
    <Tabs values={tabs} current={tab} select={id => navigate("assets/" + id)} />
    {["characters", "outfits", "scenes", "dances"].includes(tab) && <Gallery key={tab} category={tab as CatalogCategory} />}
    {tab === "images" && <ImageCrawl notify={notify} />}
    {tab === "videos" && <VideoCrawl notify={notify} />}
    {tab === "prompts" && <Prompts key={selection} initial={initialPrompt} notify={notify} />}
    {tab === "realism" && <AuditPanel key={selection} assets={assets} initial={selection} notify={notify} />}
    {tab === "local" && <Panel title="本地素材" action={selection && <button onClick={() => navigate("assets/local")}>全部素材</button>}>
      <div className="ab-stack">
        <label>筛选素材名称<input value={filter} onChange={e => { setFilter(e.target.value); setLocalLimit(30); }} /></label>
        {!local.length && <Empty title="没有可用的本地素材。" action={<button onClick={() => navigate("legacy/library")}>导入素材</button>} />}
        <div className="ab-gallery">{local.slice(0, localLimit).map(a => <figure key={a.id}>
          {a.kind === "video" ? <video src={"/api/v1/assets/" + a.id + "/file"} controls preload="metadata" />
            : <img src={"/api/v1/assets/" + a.id + "/file"} alt={assetTitle(a)} loading="lazy" />}
          <figcaption><b>{assetTitle(a)}</b><button onClick={() => navigate("assets/realism/" + a.id)}>检测真实度</button>
            {a.kind === "video" && <button onClick={() => navigate("schedule/" + a.id)}>用于发布</button>}</figcaption>
        </figure>)}</div>
        {local.length > localLimit && <button onClick={() => setLocalLimit(localLimit + 30)}>再加载 30 项</button>}
      </div>
    </Panel>}
  </div>;
}

