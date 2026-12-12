import { ArrowUpRight, Search } from "lucide-react";
import { useState } from "react";
import { query, useRead } from "../../lib/api";
import { assetTitle, type Account, type Prompt, type State } from "../../lib/types";
import { Empty, Load, Overlay } from "../ui/kit";
import { entries } from "./navigation";

export function CommandPalette({ state, close, navigate }: { state?: State; close: () => void; navigate: (path: string) => void }) {
  const [value, setValue] = useState("");
  const q = value.trim().toLowerCase();
  const accounts = useRead<Account[]>("/accounts");
  const prompts = useRead<{ items: Prompt[] }>("/prompts/search" + query({ query: q, limit: 5 }), { active: q.length > 0 });
  const plugins = useRead<{ items: Array<{ id: string; payload: { name: string } }>; builtins: Array<{ id: string; name: string }> }>("/plugins", { active: q.length > 0 });
  const matching = (text: string) => text.toLowerCase().includes(q);
  const matches = [
    ...entries.filter(e => matching(e.title) || matching(e.id)).map(e => ({ name: e.title, type: "工作区", url: e.id })),
    ...(q ? (accounts.data ?? []).filter(a => matching(a.name)).slice(0, 6).map(a => ({ name: a.name, type: "账号", url: "accounts/" + a.id })) : []),
    ...(q ? (state?.assets ?? []).filter(a => matching(assetTitle(a))).slice(0, 6).map(a => ({ name: assetTitle(a), type: "素材", url: "assets/local/" + a.id })) : []),
    ...(prompts.data?.items ?? []).map(p => ({ name: p.title, type: "提示词", url: "assets/prompts/" + encodeURIComponent(q) })),
    ...((plugins.data?.items ?? []).filter(p => matching(p.payload.name) || matching(p.id)).slice(0, 6).map(p =>
      ({ name: p.payload.name, type: "插件", url: "automations/plugins/" + p.id }))),
    ...((plugins.data?.builtins ?? []).filter(p => matching(p.name) || matching(p.id)).slice(0, 6).map(p =>
      ({ name: p.name, type: "内置插件", url: "automations/plugins/" + p.id }))),
  ];
  function open(url: string) { navigate(url); close(); }
  return <Overlay title="搜索工作区和资源" onClose={close}>
    <form className="ab-search-box" onSubmit={event => { event.preventDefault(); if (matches[0]) open(matches[0].url); }}>
      <Search size={18} /><input autoFocus aria-label="搜索" value={value} onChange={e => setValue(e.target.value)} placeholder="素材、提示词、账号、插件…" />
    </form>
    <div className="ab-stack ab-command-results">
      <Load pending={Boolean(q && prompts.isFetching)} error={q ? prompts.error : null} />
      {matches.map((row, index) => <button className="ab-command-result" key={row.url + index} onClick={() => open(row.url)}>
        <b>{row.name}</b><small>{row.type}</small><ArrowUpRight size={14} /></button>)}
      {!matches.length && !prompts.isFetching && <Empty title="没有匹配结果" />}
    </div>
  </Overlay>;
}

