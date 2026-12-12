import { ArrowRight, CalendarDays, MessagesSquare } from "lucide-react";
import { Empty, Load, Panel, Badge, type PageProps } from "../components/ui/kit";
import { query, useRead } from "../lib/api";
import { dateTime, platforms, type Overview, type Post, type State } from "../lib/types";

export function DashboardPage({ navigate, state, overview, balance }: PageProps & {
  state?: State; overview?: Overview; balance: number | null;
}) {
  const today = new Date();
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const end = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  const schedule = useRead<Post[]>("/publish/schedule" + query({ start: start.toISOString(), end: end.toISOString() }), { interval: 7000 });
  const events = state?.events.filter(e => !["chat", "chat_step"].includes(e.kind)).slice(0, 5) ?? [];
  const values = [
    ["今日排期", schedule.data?.length ?? "—"],
    ["待处理评论", overview?.pending_comments ?? "—"],
    ["RunningHub 余额", balance?.toLocaleString("zh-CN") ?? "—"],
    ["真实度质检通过率", overview?.qc_total ? Math.round(overview.qc_passed / overview.qc_total * 100) + "%" : "—"],
  ];
  return <div className="ab-stack">
    <section className="ab-hero">
      <div><h2>Atelier Bleu</h2><p>Studio Créatif IA</p>
        <button className="ab-button" onClick={() => navigate("studio")}>打开创作工坊 <ArrowRight size={15} /></button>
      </div>
      <div className="ab-agenda">
        <time dateTime={start.toISOString()}>{today.toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" })}</time>
        {schedule.data?.[0] && <p>{schedule.data[0].title}</p>}
      </div>
    </section>
    <Panel className="ab-metrics">{values.map(([label, value]) => <div className="ab-metric" key={label}><small>{label}</small><b>{value}</b></div>)}</Panel>
    <div className="ab-columns">
      <Panel title="今日发布" action={<button onClick={() => navigate("schedule")}><CalendarDays size={15} />打开排期</button>}>
        <Load pending={schedule.isPending} error={schedule.error} retry={() => void schedule.refetch()} />
        {schedule.data?.length === 0 && <Empty title="今天没有排期。可从成品选择视频并添加发布时间。" />}
        <div className="ab-list">{schedule.data?.slice(0, 6).map(item => <div className="ab-list-item ab-row spread" key={item.id}>
          <div><b>{item.title}</b><p className="ab-muted">{dateTime(item.publish_at)}</p></div>
          <Badge>{[...new Set(item.deliveries.map(d => platforms[d.platform]))].join(" / ")}</Badge>
        </div>)}</div>
      </Panel>
      <Panel title="最近活动" action={<button onClick={() => navigate("comments")}><MessagesSquare size={15} />处理评论</button>}>
        {!events.length && <Empty title="连接本地引擎后，采集、质检和发布事件会显示在这里。" />}
        {events.map(e => <div key={e.seq} className="ab-list-item ab-row spread"><span>{e.message}</span><small>{dateTime(e.at)}</small></div>)}
      </Panel>
    </div>
  </div>;
}

