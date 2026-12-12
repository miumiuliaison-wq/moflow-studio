import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { entries, type Workspace } from "./navigation";

export function Sidebar({ page, navigate, narrow, setNarrow, connected }: {
  page: Workspace; navigate: (value: string) => void; narrow: boolean; setNarrow: (value: boolean) => void; connected: boolean;
}) {
  return <aside className="ab-sidebar">
    <nav aria-label="主导航">
      {entries.map(({ id, title, icon: Icon }, index) =>
        <button key={id} className={index === 3 || index === 6 ? "ab-nav gap" : "ab-nav"} onClick={() => navigate(id)}
          aria-current={id === page ? "page" : undefined} aria-label={title} title={title}>
          <Icon size={17} strokeWidth={1.55} /><span>{title}</span>
        </button>)}
    </nav>
    <footer>
      <span className="ab-service" title={connected ? "本地引擎已连接" : "等待本地引擎"}><i className={connected ? "ready" : ""} /><span>{connected ? "本地引擎已连接" : "等待本地引擎"}</span></span>
      <button className="ab-icon ab-collapse" disabled={false} title={narrow ? "展开导航" : "折叠导航"} aria-label={narrow ? "展开导航" : "折叠导航"}
        onClick={() => setNarrow(!narrow)}>{narrow ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button>
    </footer>
  </aside>;
}

