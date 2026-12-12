import { useRef, useState } from "react";
import { RefreshCw, Send, Sparkles } from "lucide-react";
import { Badge, Empty, Load, Overlay, Panel, useAction, type PageProps } from "../components/ui/kit";
import { api, query, useRead } from "../lib/api";
import { dateTime, intents, platforms, splitWords, type Account, type Comment, type CommentState, type Draft, type Intent, type Policy } from "../lib/types";

const statuses: Record<CommentState, string> = { pending: "待起草", drafted: "待审批", replied: "已回复", ignored: "已忽略", review: "回执待核对" };

function PolicyEditor({ policy, save, busy }: { policy: Policy; save: (p: Policy) => void; busy: boolean }) {
  const [data, setData] = useState(policy);
  const [words, setWords] = useState(policy.blocked_words.join("，"));
  return <form className="ab-stack" onSubmit={event => { event.preventDefault(); save({ ...data, blocked_words: splitWords(words) }); }}>
    <label className="ab-check"><input type="checkbox" checked={data.enabled} onChange={e => setData({ ...data, enabled: e.target.checked })} />启用规则自动回复</label>
    <div className="ab-row">{(["praise", "outfit"] as const).map(intent => <label className="ab-check" key={intent}>
      <input type="checkbox" checked={data.intents.includes(intent)} onChange={e => setData({
        ...data, intents: e.target.checked ? [...data.intents, intent] : data.intents.filter(value => value !== intent),
      })} />{intents[intent]}</label>)}</div>
    <div className="ab-row">
      <label>每小时上限<input type="number" min={1} max={15} required value={data.hourly_limit} onChange={e => setData({ ...data, hourly_limit: Number(e.target.value) })} /></label>
      <label>每日上限<input type="number" min={1} max={60} required value={data.daily_limit} onChange={e => setData({ ...data, daily_limit: Number(e.target.value) })} /></label>
    </div>
    <label>额外过滤词<textarea value={words} onChange={e => setWords(e.target.value)} /></label>
    <p className="ab-muted">自动回复延时 20–90 秒。定期同步与起草可在自动化中心创建「评论巡检」。</p>
    <button className="ab-primary" disabled={busy}>保存回复规则</button>
  </form>;
}

function Review({ item, account, notify }: { item: Comment; account: Account; notify: PageProps["notify"] }) {
  const [generated, setGenerated] = useState<Draft>();
  const [tone, setTone] = useState("");
  const [text, setText] = useState(item.candidates[0] ?? "");
  const receiptId = useRef({ text: "", id: "" });
  const action = useAction(notify);
  const candidates = generated?.candidates ?? item.candidates;
  const editable = ["pending", "drafted"].includes(item.status);
  return <Panel title="人设回复" action={<Badge>{statuses[item.status]}</Badge>}>
    <div className="ab-stack">
      <p className="ab-muted">{account.name}{account.persona_id ? " · 已绑定人设" : " · 请先绑定人设"}</p>
      {(generated?.risk_flag ?? item.risk_flag) && <p className="ab-error">触发内容过滤，建议忽略这条评论。</p>}
      {editable && <div className="ab-row">
        <label>语气微调<select value={tone} onChange={e => setTone(e.target.value)}>
          <option value="">沿用账号人设</option><option value="更俏皮">更俏皮</option><option value="更温柔">更温柔</option>
        </select></label>
        <button disabled={action.busy || !account.persona_id} onClick={() => void action.run(async () => {
          const draft = await api<Draft>("/comments/" + item.id + "/draft", { tone });
          setGenerated(draft); setText(draft.candidates[0] ?? "");
        }, ["/comments", "/atelier/overview"])}><Sparkles size={15} />{candidates.length ? "重新生成" : "生成草稿"}</button>
      </div>}
      {candidates.length > 0 && <div className="ab-stack">{candidates.map(line =>
        <button className="ab-comment-item" key={line} aria-pressed={line === text} disabled={!editable}
          onClick={() => setText(line)}>{line}</button>)}</div>}
      {editable && <form className="ab-stack" onSubmit={event => {
        event.preventDefault();
        if (!window.confirm("将以「" + account.name + "」向 " + (item.author || "这位评论者") + " 发送此回复。继续？")) return;
        if (receiptId.current.text !== text) receiptId.current = { text, id: crypto.randomUUID() };
        void action.run(async () => {
          const result = await api<{ state: string }>("/comments/" + item.id + "/reply", {
            text, confirm: true, request_id: receiptId.current.id,
          });
          notify(result.state === "confirmed" ? "平台已确认回复" : result.state === "uncertain" ? "回执待核对，请到平台查看" : "发送状态 " + result.state);
          if (result.state === "failed") receiptId.current = { text: "", id: "" };
        }, ["/comments", "/accounts", "/atelier/overview"]);
      }}>
        <label>审核后的回复<textarea rows={4} required maxLength={300} value={text} onChange={e => setText(e.target.value)} /></label>
        <div className="ab-row">
          <button className="ab-primary" disabled={action.busy || !text.trim() || !account.persona_id || (generated?.risk_flag ?? item.risk_flag)}><Send size={14} />审批并发送</button>
          <button type="button" disabled={action.busy} onClick={() => void action.run(
            () => api("/comments/" + item.id + "/ignore", {}), ["/comments", "/atelier/overview"], "评论已忽略")}>忽略</button>
        </div>
      </form>}
      {item.status === "review" && <p className="ab-muted">请在创作者中心核对该条回复。</p>}
    </div>
  </Panel>;
}

export function CommentsPage({ notify, navigate, route }: PageProps & { route: string }) {
  const initial = route.split("/")[1] ?? "";
  const accounts = useRead<Account[]>("/accounts");
  const choices = accounts.data?.filter(a => a.platform !== "xiaohongshu") ?? [];
  const [accountId, setAccount] = useState(initial);
  const account = choices.find(a => a.id === accountId) ?? choices[0];
  const [status, setStatus] = useState<CommentState | "">("");
  const [intent, setIntent] = useState<Intent | "">("");
  const [selected, setSelected] = useState("");
  const [work, setWork] = useState("");
  const [ids, setIds] = useState("");
  const [autoDraft, setAutoDraft] = useState(false);
  const [offset, setOffset] = useState(0);
  const [edit, setEdit] = useState(false);
  const action = useAction(notify);
  const rows = useRead<Comment[]>("/comments" + query({ account_id: account?.id, status, intent, offset, limit: 30 }),
    { active: Boolean(account), interval: 6500 });
  const policy = useRead<Policy>("/comments/auto-policy/" + (account?.id ?? ""), { active: Boolean(account) });
  const works = [...new Map((rows.data ?? []).map(row => [row.work_id, row.work_title || row.work_id])).entries()];
  const visible = (rows.data ?? []).filter(row => !work || row.work_id === work);
  const active = visible.find(row => row.id === selected) ?? visible[0];
  return <div className="ab-stack">
    <Load pending={accounts.isPending} error={accounts.error} retry={() => void accounts.refetch()} />
    {accounts.data && !account && <Panel><Empty title="添加一个抖音或快手账号，即可同步评论。"
      action={<button onClick={() => navigate("accounts")}>打开账号中心</button>} /></Panel>}
    {account && <>
      <div className="ab-row spread">
        <Badge tone={policy.data?.enabled ? "ok" : ""}>{policy.data?.enabled ? "规则自动回复已开启" : "人工审批模式"}</Badge>
        <button disabled={!policy.data} onClick={() => setEdit(true)}>编辑自动回复规则</button>
      </div>
      <div className="ab-review">
        <Panel title="账号与作品"><div className="ab-stack">
          <label>账号<select value={account.id} onChange={e => { setAccount(e.target.value); setOffset(0); setWork(""); setSelected(""); }}>
            {choices.map(a => <option key={a.id} value={a.id}>{platforms[a.platform]} · {a.name}</option>)}
          </select></label>
          <label>作品<select value={work} onChange={e => { setWork(e.target.value); setSelected(""); }}>
            <option value="">全部作品</option>{works.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
          </select></label>
          <label>指定作品 ID（可选）<input value={ids} onChange={e => setIds(e.target.value)} placeholder="留空同步近期作品" /></label>
          <label className="ab-check"><input type="checkbox" checked={autoDraft} disabled={!account.persona_id}
            onChange={e => setAutoDraft(e.target.checked)} />同步后生成草稿</label>
          <button disabled={action.busy} onClick={() => void action.run(async () => {
            const result = await api<{ received: number; drafted: number }>("/comments/sync", {
              account_id: account.id, platform: account.platform, aweme_ids: splitWords(ids), limit: 50,
              draft_pending: Boolean(account.persona_id) && (autoDraft || !!policy.data?.enabled),
            }); notify("已检查 " + result.received + " 条评论" + (result.drafted ? "，已起草 " + result.drafted + " 条" : ""));
          }, ["/comments", "/atelier/overview"])}><RefreshCw size={15} />同步评论</button>
        </div></Panel>
        <Panel title="评论流"><div className="ab-stack">
          <div className="ab-row">
            <label>状态<select value={status} onChange={e => { setStatus(e.target.value as CommentState | ""); setOffset(0); setWork(""); }}>
              <option value="">全部状态</option>{Object.entries(statuses).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
            </select></label>
            <label>意图<select value={intent} onChange={e => { setIntent(e.target.value as Intent | ""); setOffset(0); setWork(""); }}>
              <option value="">全部意图</option>{Object.entries(intents).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
            </select></label>
          </div>
          <Load pending={rows.isPending} error={rows.error} retry={() => void rows.refetch()} />
          {rows.data && !visible.length && <Empty title="没有符合筛选的评论。" />}
          {visible.map(row => <button className="ab-comment-item" aria-pressed={active?.id === row.id} key={row.id} onClick={() => setSelected(row.id)}>
            <div className="ab-row spread"><b>{row.author || "评论者"}</b><small>{dateTime(row.created)}</small></div>
            <p>{row.text}</p>
            <small>{intents[row.intent]} · {statuses[row.status]} · {row.likes} 赞</small>
          </button>)}
          <div className="ab-row spread"><button disabled={!offset} onClick={() => { setOffset(offset - 30); setWork(""); }}>上一页</button>
            <button disabled={(rows.data?.length ?? 0) < 30} onClick={() => { setOffset(offset + 30); setWork(""); }}>下一页</button></div>
        </div></Panel>
        {active ? <Review key={active.id} item={active} account={account} notify={notify} />
          : <Panel title="人设回复"><Empty title="选择一条评论，生成并审核回复。" /></Panel>}
      </div>
      {edit && policy.data && <Overlay title="自动回复规则" onClose={() => setEdit(false)}>
        <PolicyEditor policy={policy.data} busy={action.busy} save={body => void action.run(async () => {
          await api("/comments/auto-policy/" + account.id, body, "PUT"); setEdit(false);
        }, ["/comments"], "规则已保存")} />
      </Overlay>}
    </>}
  </div>;
}

