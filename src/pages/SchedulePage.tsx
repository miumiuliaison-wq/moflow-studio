import { useRef, useState, type FormEvent } from "react";
import { ChevronLeft, ChevronRight, Plus, Sparkles } from "lucide-react";
import { Badge, Empty, Load, Overlay, Panel, Tabs, useAction, type PageProps } from "../components/ui/kit";
import { api, query, useRead } from "../lib/api";
import { assetTitle, dateTime, platforms, splitWords, type Account, type Asset, type DeliveryState, type Post, type PostInput, type State, type StudioState } from "../lib/types";

const labels: Record<DeliveryState, string> = {
  queued: "待发布", running: "执行中", published: "已提交平台", simulated: "模拟通过", failed: "失败", review: "待核对",
};
const weekdays = ["一", "二", "三", "四", "五", "六", "日"];
const dateKey = (d: Date) => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
const add = (d: Date, days: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + days);
const monday = (d: Date) => add(d, -((d.getDay() + 6) % 7));
const localTime = (d: Date) => dateKey(d) + "T" + d.toTimeString().slice(0, 5);

function Editor({ post, day, accounts, videos, finished, notify, close, prefillId }: {
  post?: Post; day: Date; accounts: Account[]; videos: Asset[]; finished: Set<string>;
  notify: PageProps["notify"]; close: () => void; prefillId?: string;
}) {
  const [accountIds, setAccounts] = useState(post?.account_ids ?? []);
  const [assetId, setAsset] = useState(post?.asset_id ?? prefillId ?? "");
  const [title, setTitle] = useState(post?.title ?? "");
  const [caption, setCaption] = useState(post?.caption ?? "");
  const [tags, setTags] = useState(post?.tags.join("，") ?? "");
  const [aigc, setAigc] = useState(post?.aigc ?? false);
  const [dry, setDry] = useState(post?.dry_run ?? true);
  const initial = new Date(day);
  initial.setHours(18, 0, 0, 0);
  const [when, setWhen] = useState(post ? localTime(new Date(post.publish_at))
    : localTime(initial > new Date() ? initial : new Date(Date.now() + 15 * 60000)));
  const [mode, setMode] = useState<"later" | "now">("later");
  const [cover, setCover] = useState(post?.cover_seconds?.toString() ?? "");
  const preview = useRef<HTMLVideoElement>(null);
  const action = useAction(notify);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!accountIds.length) return notify("请选择至少一个目标账号");
    const date = mode === "now" ? new Date() : new Date(when);
    if (!Number.isFinite(date.valueOf()) || (mode === "later" && date < new Date())) return notify("请选择将来的时间");
    if (!dry && !window.confirm("确认允许按所设时间在选中的账号真实发布？")) return;
    const body: PostInput = { account_ids: accountIds, asset_id: assetId, title, caption,
      tags: splitWords(tags), cover_seconds: cover === "" ? null : Number(cover), aigc, publish_at: date.toISOString(), dry_run: dry };
    if (!dry) body.confirm = true;
    void action.run(async () => {
      await api("/publish/schedule" + (post ? "/" + post.id : ""), body, post ? "PUT" : "POST");
      close();
    }, ["/publish/schedule"], dry ? "模拟排期已保存" : "发布排期已保存");
  }
  return <form className="ab-stack" onSubmit={submit}>
    <fieldset className="ab-fieldset"><legend>目标账号</legend>
      {accounts.length === 0 && <p className="ab-muted">请先在账号中心添加目标账号。</p>}
      {accounts.map(account => <label className="ab-check" key={account.id}>
        <input type="checkbox" checked={accountIds.includes(account.id)} onChange={e => setAccounts(e.target.checked
          ? [...accountIds, account.id] : accountIds.filter(id => id !== account.id))} />
        {platforms[account.platform]} · {account.name}
      </label>)}
    </fieldset>
    <label>视频<select required value={assetId} onChange={e => setAsset(e.target.value)}>
      <option value="">选择成品或本地视频</option>
      {[...videos].sort((a, b) => Number(finished.has(b.id)) - Number(finished.has(a.id))).map(a =>
        <option value={a.id} key={a.id}>{finished.has(a.id) ? "成品 · " : ""}{assetTitle(a)}</option>)}
    </select></label>
    {assetId && <div className="ab-stack"><video ref={preview} className="ab-preview" key={assetId}
      src={"/api/v1/assets/" + assetId + "/file"} controls preload="metadata" />
      <button type="button" onClick={() => {
        if (preview.current && preview.current.readyState >= 1) setCover(preview.current.currentTime.toFixed(2));
      }}>使用当前画面作为封面</button></div>}
    <div className="ab-row">
      <label>标题<input required maxLength={120} value={title} onChange={e => setTitle(e.target.value)} /></label>
      <label>封面帧（秒，选填）<input type="number" min={0} max={3600} step={.01} value={cover} onChange={e => setCover(e.target.value)} placeholder="使用平台默认封面" /></label>
    </div>
    <label>发布文案<textarea rows={3} maxLength={1000} value={caption} onChange={e => setCaption(e.target.value)} /></label>
    <div className="ab-row">
      <button type="button" disabled={action.busy || !caption.trim()} onClick={() => void action.run(async () => {
        const result = await api<{ text: string }>("/deepseek/polish", { text: caption });
        setCaption(result.text.slice(0, 1000));
      })}><Sparkles size={15} />润色文案</button>
      <label>话题标签<input value={tags} onChange={e => setTags(e.target.value)} placeholder="标签之间使用逗号" /></label>
    </div>
    <div className="ab-row">
      <label>AIGC 标识<select value={String(aigc)} onChange={e => setAigc(e.target.value === "true")}><option value="false">关闭</option><option value="true">开启</option></select></label>
      <label>发布时间<select value={mode} onChange={e => setMode(e.target.value as "later" | "now")}><option value="later">定时发布</option><option value="now">立即执行</option></select></label>
      {mode === "later" && <label>本地日期与时间<input type="datetime-local" value={when} required onChange={e => setWhen(e.target.value)} /></label>}
    </div>
    <label className="ab-check"><input type="checkbox" checked={dry} onChange={e => setDry(e.target.checked)} />模拟运行（校验视频及账号）</label>
    {action.error && <p className="ab-error">{action.error}</p>}
    <button className="ab-primary" disabled={action.busy || !videos.length || !accounts.length}>{mode === "now" ? "提交立即执行" : "保存排期"}</button>
  </form>;
}

export function SchedulePage({ state, notify, navigate, route }: PageProps & { state?: State; route: string }) {
  const [cursor, setCursor] = useState(() => new Date());
  const [selected, setSelected] = useState(() => new Date());
  const [mode, setMode] = useState<"month" | "week">("month");
  const [filter, setFilter] = useState<keyof typeof platforms | "">("");
  const prefillId = route.split("/")[1];
  const [edit, setEdit] = useState<Post | "new" | null>(prefillId ? "new" : null);
  const start = mode === "month" ? monday(new Date(cursor.getFullYear(), cursor.getMonth(), 1)) : monday(cursor);
  const end = add(start, mode === "month" ? 42 : 7);
  const days = Array.from({ length: mode === "month" ? 42 : 7 }, (_, i) => add(start, i));
  const posts = useRead<Post[]>("/publish/schedule" + query({ start: start.toISOString(), end: end.toISOString() }), { interval: 4500 });
  const accounts = useRead<Account[]>("/accounts");
  const studio = useRead<StudioState>("/studio/state");
  const videos = (state?.assets ?? []).filter(a => a.kind === "video" && a.available !== false);
  const finished = new Set(studio.data?.projects.flatMap(p => p.payload.items?.flatMap(i => i.output ? [i.output] : []) ?? []) ?? []);
  const visible = (posts.data ?? []).filter(p => !filter || p.deliveries.some(d => d.platform === filter));
  const forDay = (d: Date) => visible.filter(p => dateKey(new Date(p.publish_at)) === dateKey(d));
  const day = forDay(selected);
  const action = useAction(notify);
  const shift = (amount: number) => {
    const next = mode === "month" ? new Date(cursor.getFullYear(), cursor.getMonth() + amount, 1) : add(cursor, amount * 7);
    setCursor(next); setSelected(next);
  };
  return <div className="ab-stack">
    <div className="ab-row spread">
      <Tabs values={[["month", "月视图"], ["week", "周视图"]]} current={mode} select={setMode} />
      <div className="ab-row"><label>平台<select value={filter} onChange={e => setFilter(e.target.value as typeof filter)}>
        <option value="">全部平台</option>{Object.entries(platforms).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
      </select></label><button className="ab-primary" onClick={() => setEdit("new")}><Plus size={15} />新建排期</button></div>
    </div>
    <Load pending={posts.isPending} error={posts.error} retry={() => void posts.refetch()} />
    <div className="ab-columns wide">
      <Panel title={cursor.toLocaleDateString("zh-CN", { year: "numeric", month: "long" })} action={<div className="ab-row">
        <button className="ab-icon" aria-label="上一周期" onClick={() => shift(-1)}><ChevronLeft size={18} /></button>
        <button onClick={() => { setCursor(new Date()); setSelected(new Date()); }}>今天</button>
        <button className="ab-icon" aria-label="下一周期" onClick={() => shift(1)}><ChevronRight size={18} /></button>
      </div>}>
        <div className="ab-calendar">
          {weekdays.map(d => <span key={d} className="ab-weekday">{d}</span>)}
          {days.map(d => {
            const rows = forDay(d);
            return <div key={dateKey(d)}><button className={"ab-day" + (d.getMonth() !== cursor.getMonth() ? " dim" : "")}
              aria-label={dateKey(d) + " · " + rows.length + " 项排期"} aria-pressed={dateKey(d) === dateKey(selected)}
              onClick={() => setSelected(d)}>
              <strong>{d.getDate()}</strong>
              {rows.slice(0, 2).map(p => <small key={p.id}>{p.title}</small>)}
              {rows.length > 2 && <small>另有 {rows.length - 2} 项</small>}
            </button></div>;
          })}
        </div>
      </Panel>
      <Panel title={dateKey(selected) + " · 回执"}>
        {day.length === 0 && <Empty title="当天暂无排期。" action={<button onClick={() => setEdit("new")}>添加当天排期</button>} />}
        {day.map(p => <div className="ab-list-item ab-stack" key={p.id}>
          <div><b>{p.title}</b><p className="ab-muted">{dateTime(p.publish_at)}</p></div>
          {p.deliveries.map(d => <div key={d.account_id} className="ab-stack">
            <div className="ab-row"><span>{platforms[d.platform]} · {accounts.data?.find(a => a.id === d.account_id)?.name ?? "原账号"}</span>
              <Badge tone={d.state === "failed" ? "danger" : d.state === "review" ? "warn" : d.state === "published" ? "ok" : ""}>{labels[d.state]}</Badge></div>
            {d.message && <small>{d.message}</small>}
            {d.screenshot && <a href={"/api/v1/publish/schedule/" + p.id + "/receipt/" + d.account_id} target="_blank" rel="noreferrer">打开截图回执</a>}
          </div>)}
          <div className="ab-row">
            {p.deliveries.every(d => d.state === "queued") && <><button onClick={() => setEdit(p)}>编辑</button>
              <button disabled={action.busy} onClick={() => {
                if (window.confirm("取消并移除这条尚未执行的排期？")) void action.run(
                  () => api("/publish/schedule/" + p.id, undefined, "DELETE"), ["/publish/schedule"], "排期已取消");
              }}>取消排期</button></>}
            {p.deliveries.some(d => d.state === "failed" || d.state === "queued") && <button disabled={action.busy || state?.paused}
              onClick={() => {
                if (p.dry_run || window.confirm("现在执行此排期中待发布或失败的目标？")) void action.run(
                  () => api("/publish/schedule/" + p.id + "/run-now", {}), ["/publish/schedule"], "已加入执行队列");
              }}>{p.deliveries.some(d => d.state === "failed") ? "重试失败项" : "立即执行"}</button>}
          </div>
        </div>)}
      </Panel>
    </div>
    {edit && <Overlay title={edit === "new" ? "创建发布排期" : "编辑发布排期"} onClose={() => { setEdit(null); if (prefillId) navigate("schedule"); }}>
      <Editor post={edit === "new" ? undefined : edit} day={selected} accounts={accounts.data ?? []} videos={videos}
        finished={finished} notify={notify} prefillId={prefillId} close={() => { setEdit(null); if (prefillId) navigate("schedule"); }} />
    </Overlay>}
  </div>;
}

