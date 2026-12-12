import { useState } from "react";
import { Pause, Play, ShieldCheck } from "lucide-react";
import { Badge, Empty, Panel, type PageProps } from "../components/ui/kit";
import { dateTime, type EventRow, type Theme } from "../lib/types";

const labels: Record<string, string> = { publish: "发布", crawl: "资源采集", crawl_qc: "采集质检", realism: "真实度",
  comment_reply: "回复回执", comments: "评论同步", account: "账号", automation: "自动化", error: "错误" };

export function SettingsLogsPage({ theme, setTheme, paused, connection, events, stop, canPause, navigate }: PageProps & {
  theme: Theme; setTheme: (theme: Theme) => void; paused: boolean; connection: boolean; events: EventRow[];
  stop: () => void; canPause: boolean;
}) {
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const visible = events.filter(e => e.kind !== "chat" && e.kind !== "chat_step" &&
    (!filter || e.kind === filter) && (!search || (e.message + e.ref).includes(search))).slice(0, 100);
  return <div className="ab-stack">
    <div className="ab-columns">
      <Panel title="桌面与主题"><div className="ab-stack">
        <label>界面主题<select value={theme} onChange={e => setTheme(e.target.value as Theme)}>
          <option value="jour">Galerie Jour · 浅色</option><option value="nuit">Atelier Nuit · 暗色</option>
        </select></label>
        <div><button onClick={() => navigate("legacy/settings")}>打开兼容设置</button></div>
      </div></Panel>
      <Panel title="本地安全与急停" action={<ShieldCheck size={17} />}><div className="ab-stack">
        <p className="ab-muted">本地服务位于 127.0.0.1:7861。创作者会话与 API 密钥由 Windows 凭据加密机制保护。</p>
        <div className="ab-row">
          <Badge tone={paused ? "danger" : "ok"}>{paused ? "自动化已急停" : "自动化运行许可开启"}</Badge>
          <button className="ab-stop" disabled={!canPause} onClick={stop}>{paused ? <Play size={15} /> : <Pause size={15} />}
            {paused ? "恢复自动化" : "急停全部自动化"}</button>
        </div>
      </div></Panel>
    </div>
    <Panel title="本地事件日志" action={<Badge tone={connection ? "ok" : "warn"}>{connection ? "实时连接" : "等待事件流"}</Badge>}>
      <div className="ab-stack">
        <div className="ab-row">
          <label>事件类型<select value={filter} onChange={e => setFilter(e.target.value)}>
            <option value="">全部类型</option>{Object.entries(labels).map(([key, desc]) => <option value={key} key={key}>{desc}</option>)}
          </select></label>
          <label>搜索日志<input value={search} onChange={e => setSearch(e.target.value)} /></label>
        </div>
        {!visible.length && <Empty title="暂无符合条件的事件。" />}
        <div className="ab-logs">{visible.map(e => <div className="ab-log" key={e.seq}>
          <time dateTime={e.at} className="ab-muted">{dateTime(e.at)}</time><small>{labels[e.kind] ?? e.kind}</small><span title={e.ref}>{e.message}</span>
        </div>)}</div>
      </div>
    </Panel>
  </div>;
}

