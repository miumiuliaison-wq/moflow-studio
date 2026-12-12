import { useEffect, useState, type FormEvent } from "react";
import { Plus, QrCode, RefreshCw } from "lucide-react";
import { Badge, Empty, Load, Overlay, Panel, Tabs, useAction, type PageProps } from "../components/ui/kit";
import { api, useRead } from "../lib/api";
import { dateTime, platforms, splitWords, type Account, type Persona, type PersonaInput, type Platform, type Policy } from "../lib/types";

const status: Record<string, string> = {
  connected: "已登录", not_logged_in: "未登录", cookie_expired: "会话过期", waiting_login: "等待扫码", uncertain: "待核对",
};
const blank: PersonaInput = {
  persona_name: "", age_style: "", tone: "", catchphrases: [], banned_words: [], disclosure_mode: "off", reply_boundaries: "",
};

function AccountCard({ item, personas, notify, highlighted, navigate }: PageProps & { item: Account; personas: Persona[]; highlighted: boolean }) {
  const act = useAction(notify);
  const policy = useRead<Policy>("/comments/auto-policy/" + item.id, { active: item.platform !== "xiaohongshu" });
  const cap = policy.data?.daily_limit ?? 20;
  const live = useRead<{ state: string }>("/accounts/" + item.id + "/status", { active: item.state === "waiting_login", interval: 4000 });
  const state = item.state === "waiting_login" ? live.data?.state ?? item.state : item.state;
  useEffect(() => {
    if (item.state === "waiting_login" && live.data && live.data.state !== item.state) {
      void act.run(async () => live.data, ["/accounts"]);
    }
  }, [item.state, live.data?.state]);
  return <Panel className={"ab-account ab-stack" + (highlighted ? " ab-highlight" : "")}>
    <div className="ab-row nowrap">
      <span className="ab-avatar">{item.avatar_url ? <img src={item.avatar_url} referrerPolicy="no-referrer" alt="" /> : item.name.slice(0, 1)}</span>
      <div><h3>{item.name}</h3><small>{platforms[item.platform]}</small></div>
      <Badge tone={state === "connected" ? "ok" : state === "cookie_expired" ? "warn" : ""}>{status[state] ?? state}</Badge>
    </div>
    <div className="ab-row spread ab-muted"><span>粉丝 {item.followers?.toLocaleString() ?? "—"}</span><span>作品 {item.works?.toLocaleString() ?? "—"}</span></div>
    {item.platform !== "xiaohongshu" && <div><small>今日回复 {item.replies_today} / {cap}</small><progress value={Math.min(item.replies_today, cap)} max={cap} /></div>}
    <label>绑定人设卡<select value={item.persona_id ?? ""} disabled={act.busy} onChange={e => {
      void act.run(() => api("/accounts/" + item.id + "/persona", { persona_id: e.target.value || null }, "PUT"), ["/accounts"], "已更新人设绑定");
    }}>
      <option value="">未绑定</option>{personas.map(persona => <option key={persona.id} value={persona.id}>{persona.persona_name}</option>)}
    </select></label>
    <div className="ab-row">
      <button className="ab-primary" disabled={act.busy || state === "waiting_login"} onClick={() => void act.run(
        () => api("/accounts/" + item.id + "/login", {}), ["/accounts"], "请在打开的创作者窗口扫码")}>
        <QrCode size={15} />{state === "connected" ? "重新扫码" : "扫码登录"}</button>
      <button disabled={act.busy} aria-label="检查登录状态" title="检查登录状态" onClick={() => void act.run(
        () => api("/accounts/" + item.id + "/status"), ["/accounts"], "已检查登录状态")}><RefreshCw size={15} /></button>
      {state === "connected" && <button disabled={act.busy} onClick={() => {
        if (window.confirm("退出会清除本账号的创作者会话。确定退出？"))
          void act.run(() => api("/accounts/" + item.id + "/logout", {}), ["/accounts"], "已退出登录");
      }}>退出</button>}
      {item.platform !== "xiaohongshu" && <button onClick={() => navigate("comments/" + item.id)}>查看评论</button>}
    </div>
    {live.error && <p className="ab-error">{live.error.message}</p>}
    <small>更新于 {dateTime(item.updated)}</small>
  </Panel>;
}

function PersonaEditor({ initial, save, busy }: { initial: PersonaInput; save: (body: PersonaInput) => void; busy: boolean }) {
  const [body, setBody] = useState(initial);
  const [catchphrases, setCatchphrases] = useState(initial.catchphrases.join("\n"));
  const [banned, setBanned] = useState(initial.banned_words.join("\n"));
  function submit(e: FormEvent) {
    e.preventDefault();
    save({ ...body, catchphrases: splitWords(catchphrases), banned_words: splitWords(banned) });
  }
  return <form className="ab-stack" onSubmit={submit}>
    <div className="ab-row">
      <label>人设名称<input required maxLength={120} value={body.persona_name} onChange={e => setBody({ ...body, persona_name: e.target.value })} /></label>
      <label>年龄感与风格<input maxLength={120} value={body.age_style} onChange={e => setBody({ ...body, age_style: e.target.value })} /></label>
    </div>
    <label>语气<input maxLength={300} value={body.tone} onChange={e => setBody({ ...body, tone: e.target.value })} placeholder="温柔克制，短句，偶尔使用语气词" /></label>
    <div className="ab-row">
      <label>口头禅<textarea rows={3} value={catchphrases} onChange={e => setCatchphrases(e.target.value)} /></label>
      <label>禁用词<textarea rows={3} value={banned} onChange={e => setBanned(e.target.value)} /></label>
    </div>
    <label>回复边界<textarea rows={3} maxLength={1000} value={body.reply_boundaries}
      onChange={e => setBody({ ...body, reply_boundaries: e.target.value })} placeholder="例如不接私下交易，略过引战和恶评" /></label>
    <label className="ab-check"><input type="checkbox" checked={body.disclosure_mode === "aigc"}
      onChange={e => setBody({ ...body, disclosure_mode: e.target.checked ? "aigc" : "off" })} />在回复中声明 AI 虚拟创作</label>
    <button className="ab-primary" disabled={busy}>保存人设卡</button>
  </form>;
}

export function AccountsPage({ route, navigate, notify }: PageProps & { route: string }) {
  const [, selected] = route.split("/");
  const accounts = useRead<Account[]>("/accounts", { interval: 6000 });
  const personas = useRead<Persona[]>("/personas");
  const [filter, setFilter] = useState<"all" | Platform>("all");
  const [add, setAdd] = useState(false);
  const [name, setName] = useState("");
  const [platform, setPlatform] = useState<Platform>("douyin");
  const [edit, setEdit] = useState<Persona | "new" | null>(null);
  const act = useAction(notify);
  const rows = accounts.data?.filter(a => filter === "all" || a.platform === filter);
  return <div className="ab-stack">
    <div className="ab-row spread">
      <Tabs values={[["all", "全部账号"], ...Object.entries(platforms) as [Platform, string][]]} current={filter} select={setFilter} />
      <button className="ab-primary" onClick={() => setAdd(true)}><Plus size={16} />添加账号</button>
    </div>
    <Load pending={accounts.isPending} error={accounts.error} retry={() => void accounts.refetch()} />
    {rows?.length === 0 && <Panel><Empty title="添加账号后，在可见的创作者窗口手动扫码。" /></Panel>}
    <div className="ab-grid">{rows?.map(item => <AccountCard key={item.id} item={item} personas={personas.data ?? []}
      notify={notify} navigate={navigate} highlighted={selected === item.id} />)}</div>
    <Panel title="人设卡" action={<button onClick={() => setEdit("new")}><Plus size={15} />新建人设</button>}>
      <Load pending={personas.isPending} error={personas.error} retry={() => void personas.refetch()} />
      {personas.data?.length === 0 && <Empty title="创建一张人设卡，为账号设定语气、用词与回复边界。" />}
      {personas.data?.map(item => <div className="ab-list-item ab-row spread" key={item.id}>
        <div><b>{item.persona_name}</b><p className="ab-muted">{item.tone || item.age_style || "已保存人设"}</p></div>
        <div className="ab-row"><button onClick={() => setEdit(item)}>编辑</button>
          <button disabled={act.busy} onClick={() => {
            if (window.confirm("删除此人设卡？")) void act.run(
              () => api("/personas/" + item.id, undefined, "DELETE"), ["/personas"], "人设已删除");
          }}>删除</button></div>
      </div>)}
    </Panel>
    {add && <Overlay title="添加创作者账号" onClose={() => setAdd(false)}>
      <form className="ab-stack" onSubmit={e => {
        e.preventDefault();
        void act.run(async () => {
          const item = await api<Account>("/accounts", { name, platform });
          setName(""); setAdd(false); setFilter("all"); navigate("accounts/" + item.id);
        }, ["/accounts"], "账号已添加");
      }}>
        <label>平台<select value={platform} onChange={e => setPlatform(e.target.value as Platform)}>
          {Object.entries(platforms).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        <label>本地显示名称<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label>
        <button className="ab-primary" disabled={act.busy}>保存账号</button>
      </form>
    </Overlay>}
    {edit && <Overlay title={edit === "new" ? "新建人设卡" : "编辑人设卡"} onClose={() => setEdit(null)}>
      <PersonaEditor initial={edit === "new" ? blank : Object.fromEntries(Object.entries(edit).filter(([key]) => key !== "id")) as PersonaInput} busy={act.busy} save={body => void act.run(async () => {
        await api(edit === "new" ? "/personas" : "/personas/" + edit.id, body, edit === "new" ? "POST" : "PUT");
        setEdit(null);
      }, ["/personas", "/accounts"], "人设卡已保存")} />
    </Overlay>}
  </div>;
}

