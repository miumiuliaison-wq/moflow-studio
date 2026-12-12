import { useState, type FormEvent } from "react";
import { ArrowRight, Code2, Plug, Plus, Sparkles } from "lucide-react";
import { RealismReport } from "../components/charts/RealismReport";
import { Badge, Empty, Load, Overlay, Panel, Tabs, useAction, type PageProps } from "../components/ui/kit";
import { api, useRead } from "../lib/api";
import { assetTitle, dateTime, modelNames, platforms, splitWords, type Account, type Asset, type Audit, type DSInfo,
  type DSSettings, type PluginDraft, type Region, type Rule, type RuleRow, type State } from "../lib/types";

const views = [["deepseek", "DeepSeek API"], ["plugins", "插件市场与编辑器"], ["rules", "自动化规则"]] as const;
type View = typeof views[number][0];

function DeepSeekForm({ details, notify }: { details: DSInfo; notify: PageProps["notify"] }) {
  const [settings, setSettings] = useState(details.settings);
  const [key, setKey] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [available, setAvailable] = useState<boolean>();
  const act = useAction(notify);
  const custom = !/^https:\/\/api\.deepseek\.com\/?$/.test(settings.base_url);
  return <div className="ab-columns">
    <Panel title="连接与模型" action={<Badge tone={details.configured ? "ok" : ""}>{details.configured ? "密钥已配置" : "未配置"}</Badge>}>
      <form className="ab-stack" onSubmit={e => {
        e.preventDefault();
        void act.run(async () => {
          if (key.trim()) {
            await api("/production/credentials", { deepseek_key: key.trim(), use_deepseek: true }, "PUT");
            setKey("");
          }
          await api("/deepseek/settings", { ...settings, ...(custom && confirmed ? { confirm_custom_endpoint: true } : {}) }, "PUT");
          setAvailable(undefined);
        }, ["/deepseek/settings", "/atelier/overview"], "DeepSeek 设置已保存");
      }}>
        <label>API 密钥<input name="deepseek_key" type="password" autoComplete="off" value={key} onChange={e => setKey(e.target.value)}
          placeholder={details.configured ? "留空沿用现有密钥" : "输入 DeepSeek API 密钥"} maxLength={500} /></label>
        <label>模型<select value={settings.model} onChange={e => setSettings({ ...settings, model: e.target.value as DSSettings["model"] })}>
          {modelNames.map(model => <option key={model} value={model}>{model}</option>)}
        </select></label>
        <label>Base URL<input type="url" required value={settings.base_url} onChange={e => { setSettings({ ...settings, base_url: e.target.value }); setConfirmed(false); }} /></label>
        {custom && <label className="ab-check"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} required />
          允许将密钥发送到此 HTTPS 服务</label>}
        <label>月度 Token 上限（0 为不限）<input type="number" min={0} max={1_000_000_000} required value={settings.monthly_token_budget}
          onChange={e => setSettings({ ...settings, monthly_token_budget: Number(e.target.value) })} /></label>
        <div className="ab-row">
          <button className="ab-primary" disabled={act.busy}>保存配置</button>
          <button type="button" disabled={act.busy || !details.configured} onClick={() => void act.run(async () => {
            const result = await api<{ connected: boolean; selected_available: boolean }>("/deepseek/check", {});
            setAvailable(result.connected && result.selected_available);
          })}>测试所选模型</button>
          <button type="button" disabled={act.busy || !details.configured} onClick={() => void act.run(async () => {
            const result = await api<{ connected: boolean; selected_available: boolean }>("/production/check/deepseek", {});
            setAvailable(result.connected && result.selected_available);
          })}>测试生产连接</button>
          <button type="button" disabled={act.busy || !details.configured} onClick={() => {
            if (window.confirm("移除保存在本机的 DeepSeek 密钥？")) void act.run(
              () => api("/production/credentials", { deepseek_key: "", use_deepseek: false }, "PUT"), ["/deepseek/settings", "/atelier/overview"], "密钥已移除");
          }}>移除密钥</button>
        </div>
        {available !== undefined && <Badge tone={available ? "ok" : "warn"}>{available ? "连接可用" : "模型当前不可用"}</Badge>}
      </form>
    </Panel>
    <Panel title="本月 Token 用量"><div className="ab-result-grid">
      <div className="ab-meter"><small>输入</small><b>{details.usage.input.toLocaleString()}</b></div>
      <div className="ab-meter"><small>输出</small><b>{details.usage.output.toLocaleString()}</b></div>
      <div className="ab-meter"><small>配置上限</small><b>{details.settings.monthly_token_budget.toLocaleString()}</b></div>
    </div></Panel>
  </div>;
}

function DeepSeekPanel({ notify }: Pick<PageProps, "notify">) {
  const query = useRead<DSInfo>("/deepseek/settings", { interval: 12000 });
  return <><Load pending={query.isPending} error={query.error} retry={() => void query.refetch()} />
    {query.data && <DeepSeekForm details={query.data} notify={notify} />}</>;
}

type ToolSpec = { name: string; description?: string };
type Plugin = { id: string; enabled: number; payload: { name: string; description?: string; kind: "builtin" | "mcp";
  version: string; tools?: ToolSpec[]; auto_tools?: string[] } };
type Market = { id: string; name: string; description: string; version: string; tools?: ToolSpec[] };
type Plugins = { items: Plugin[]; builtins: Market[] };

const templateManifest = JSON.stringify({ format: "moflow-plugin/v1", id: "local.my-plugin", name: "自定义 MCP 插件",
  version: "1.0.0", description: "", kind: "mcp", command: "python", args: ["server.py"], cwd: "" }, null, 2);

function PluginCard({ item, highlighted, notify }: { item: Plugin; highlighted: boolean; notify: PageProps["notify"] }) {
  const [tools, setTools] = useState(item.payload.auto_tools ?? []);
  const act = useAction(notify);
  function change(enabled: boolean, grants: string[]) {
    if (enabled && grants.length && !window.confirm("授权所选工具自动运行？")) return;
    void act.run(() => api("/plugins/" + item.id, { enabled, auto_tools: grants }, "PUT"), ["/plugins"], enabled ? "插件设置已保存" : "插件已停用");
  }
  return <Panel title={item.payload.name} className={highlighted ? "ab-highlight" : ""} action={<Badge tone={item.enabled ? "ok" : ""}>{item.enabled ? "已启用" : "未启用"}</Badge>}>
    <div className="ab-stack">
      <small className="ab-mono">{item.id} · {item.payload.version}</small>
      {!!item.payload.description && <p>{item.payload.description}</p>}
      {item.payload.kind === "mcp" && <div className="ab-stack">
        <button disabled={act.busy} onClick={() => {
          if (window.confirm("连接测试会以当前 Windows 用户权限启动这个程序。请确认你已检查它的命令与源码。")) void act.run(async () => {
            await api("/plugins/" + item.id + "/connect", {}); setTools([]);
          }, ["/plugins"], "已读取工具清单，请设置授权");
        }}><Plug size={15} />连接并读取工具</button>
        {item.payload.tools?.map(tool => <label className="ab-check" key={tool.name} title={tool.description}>
          <input type="checkbox" checked={tools.includes(tool.name)} onChange={e =>
            setTools(e.target.checked ? [...tools, tool.name] : tools.filter(value => value !== tool.name))} />{tool.name}</label>)}
      </div>}
      <div className="ab-row">
        <button disabled={act.busy || (item.payload.kind === "mcp" && !item.payload.tools?.length)} onClick={() => change(true, tools)}>
          {item.enabled ? "保存工具授权" : "启用"}</button>
        {!!item.enabled && <button disabled={act.busy} onClick={() => change(false, [])}>停用</button>}
        <button disabled={act.busy} onClick={() => {
          if (window.confirm("卸载此插件并清除它的自动调用授权？")) void act.run(
            () => api("/plugins/" + item.id, undefined, "DELETE"), ["/plugins"], "插件已卸载");
        }}>卸载</button>
      </div>
    </div>
  </Panel>;
}

function PluginEditor({ notify, close }: { notify: PageProps["notify"]; close: () => void }) {
  const [manifest, setManifest] = useState(templateManifest);
  const [description, setDescription] = useState("");
  const [draft, setDraft] = useState<PluginDraft>();
  const act = useAction(notify);
  function install() {
    void act.run(async () => {
      try { const value: unknown = JSON.parse(manifest); if (!value || typeof value !== "object" || Array.isArray(value)) throw Error(); }
      catch { throw Error("插件清单必须是有效 JSON 对象"); }
      const form = new FormData();
      form.set("file", new Blob([manifest], { type: "application/json" }), "plugin.json");
      await api("/plugins/install", form);
      close();
    }, ["/plugins"], "插件已安装，等待连接授权");
  }
  return <div className="ab-stack">
    <label>导入 JSON 清单<input type="file" accept=".json,application/json" onChange={e => {
      const file = e.target.files?.[0];
      if (file) void act.run(async () => {
        if (file.size > 262144) throw Error("插件清单最多 256 KB");
        setManifest((await file.text()).replace(/^\uFEFF/, ""));
      });
    }} /></label>
    <label>moflow-plugin/v1 Manifest<textarea className="ab-mono" rows={8} value={manifest} onChange={e => setManifest(e.target.value)} /></label>
    <button disabled={act.busy} onClick={install}>校验并安装清单</button>
    <hr />
    <label>描述要生成的 MCP 工具<textarea maxLength={3000} rows={3} value={description} onChange={e => setDescription(e.target.value)} /></label>
    <button disabled={act.busy || !description.trim()} onClick={() => void act.run(async () => {
      setDraft(await api("/plugins/draft", { description }));
    })}><Sparkles size={15} />用 DeepSeek 生成草案</button>
    {draft && <>
      <div className="ab-row"><label>ID<input value={draft.id} onChange={e => setDraft({ ...draft, id: e.target.value })} /></label>
        <label>名称<input value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
        <label>版本<input value={draft.version} onChange={e => setDraft({ ...draft, version: e.target.value })} /></label></div>
      <label>Python 源码<textarea className="ab-mono" rows={10} value={draft.source} onChange={e => setDraft({ ...draft, source: e.target.value })} /></label>
      <button className="ab-primary" disabled={act.busy || !draft.source.trim()} onClick={() => {
        if (window.confirm("保存已审核的代码和 Manifest 到本地插件目录？")) void act.run(async () => {
          await api("/plugins/save-draft", { ...draft, confirm: true }); close();
        }, ["/plugins"], "草案已保存，连接仍需手动授权");
      }}>保存已审核的插件</button>
    </>}
  </div>;
}

function PluginPanel({ notify, selected }: { notify: PageProps["notify"]; selected: string }) {
  const plugins = useRead<Plugins>("/plugins");
  const [edit, setEdit] = useState(false);
  const act = useAction(notify);
  const installed = plugins.data?.items ?? [];
  const market = plugins.data?.builtins.filter(p => !installed.some(item => item.id === p.id)) ?? [];
  return <div className="ab-stack">
    <Panel title="插件市场" action={<button className="ab-primary" onClick={() => setEdit(true)}><Code2 size={15} />打开插件编辑器</button>}>
      <Load pending={plugins.isPending} error={plugins.error} retry={() => void plugins.refetch()} />
      {plugins.data && !market.length && <Empty title="所有内置插件都已安装。可导入自定义 MCP 清单。" />}
      {market.map(item => <div className={"ab-list-item ab-row spread" + (item.id === selected ? " ab-highlight" : "")} key={item.id}>
        <div><b>{item.name}</b><p className="ab-muted">{item.description}</p></div>
        <button disabled={act.busy} onClick={() => void act.run(() => api("/plugins/builtin/" + item.id, {}), ["/plugins"], "内置插件已安装")}>安装</button>
      </div>)}
    </Panel>
    <div className="ab-grid">{installed.map(item => <PluginCard key={item.id} item={item} highlighted={item.id === selected} notify={notify} />)}</div>
    {edit && <Overlay title="插件编辑器" onClose={() => setEdit(false)}>
      <PluginEditor notify={notify} close={() => setEdit(false)} />
    </Overlay>}
  </div>;
}

const templates = {
  comments: { name: "评论巡检", cron: "*/30 * * * *", stages: ["同步作品评论", "生成审批草稿", "按账号规则发送"] },
  publish: { name: "发布日历触发器", cron: "*/5 * * * *", stages: ["检查排期", "执行就绪目标", "保存平台回执"] },
  images: { name: "每日穿搭采集", cron: "0 9 * * *", stages: ["关键词搜索", "CPU 审核", "裁切并入库"] },
  realism: { name: "成品质量复检", cron: "*/15 * * * *", stages: ["等待指定成品", "四层真实度", "改写提示词"] },
};

function newRule(kind: Rule["kind"]): Rule {
  const { name, cron } = templates[kind];
  const base = { name, cron, enabled: false };
  switch (kind) {
    case "comments": return { ...base, kind, account_id: "" };
    case "images": return { ...base, kind, images: { prompt: "", count: 8, region: "all", exclude_words: [] } };
    case "realism": return { ...base, kind, asset_id: "", anchor_id: "", prompt: "" };
    case "publish": return { ...base, kind };
  }
}

function RuleEditor({ initial, accounts, assets, busy, save }: { initial: Rule; accounts: Account[]; assets: Asset[];
  busy: boolean; save: (rule: Rule) => void }) {
  const [rule, setRule] = useState(initial);
  const [excluded, setExcluded] = useState(initial.kind === "images" ? initial.images.exclude_words.join("，") : "");
  function submit(e: FormEvent) {
    e.preventDefault();
    if (rule.kind === "realism" && rule.enabled && rule.allow_runninghub_retry &&
      !window.confirm("允许该规则对选定成品发起一次可能消耗 RunningHub 积分的重做？")) return;
    save(rule.kind === "images" ? { ...rule, images: { ...rule.images, exclude_words: splitWords(excluded) } } : rule);
  }
  return <form className="ab-stack" onSubmit={submit}>
    <label>模板<select value={rule.kind} onChange={e => { setRule(newRule(e.target.value as Rule["kind"])); setExcluded(""); }}>
      {Object.entries(templates).map(([id, value]) => <option key={id} value={id}>{value.name}</option>)}
    </select></label>
    <div className="ab-row"><label>规则名称<input required maxLength={120} value={rule.name} onChange={e => setRule({ ...rule, name: e.target.value })} /></label>
      <label>Cron（北京时间）<input className="ab-mono" required value={rule.cron} onChange={e => setRule({ ...rule, cron: e.target.value })} /></label></div>
    {rule.kind === "comments" && <label>账号<select required value={rule.account_id} onChange={e => setRule({ ...rule, account_id: e.target.value })}>
      <option value="">选择平台账号</option>{accounts.filter(a => a.platform !== "xiaohongshu").map(a =>
        <option key={a.id} value={a.id}>{platforms[a.platform]} · {a.name}</option>)}</select></label>}
    {rule.kind === "images" && <>
      <label>采集提示词<input required maxLength={300} value={rule.images.prompt}
        onChange={e => setRule({ ...rule, images: { ...rule.images, prompt: e.target.value } })} /></label>
      <div className="ab-row"><label>来源<select value={rule.images.region} onChange={e => setRule({ ...rule, images: { ...rule.images, region: e.target.value as Region } })}>
        <option value="all">全部</option><option value="domestic">国内</option><option value="intl">海外</option></select></label>
        <label>数量<input type="number" required min={1} max={30} value={rule.images.count}
          onChange={e => setRule({ ...rule, images: { ...rule.images, count: Number(e.target.value) } })} /></label></div>
      <label>排除词<input value={excluded} onChange={e => setExcluded(e.target.value)} /></label>
    </>}
    {rule.kind === "realism" && <>
      <label>成品素材<select required value={rule.asset_id} onChange={e => setRule({ ...rule, asset_id: e.target.value })}>
        <option value="">选择成品</option>{assets.filter(a => a.kind === "video").map(a => <option key={a.id} value={a.id}>{assetTitle(a)}</option>)}
      </select></label>
      <label>人物母版<select required value={rule.anchor_id} onChange={e => setRule({ ...rule, anchor_id: e.target.value })}>
        <option value="">选择图片</option>{assets.filter(a => a.kind === "image").map(a => <option key={a.id} value={a.id}>{assetTitle(a)}</option>)}
      </select></label>
      <label>原始提示词<textarea required maxLength={3000} value={rule.prompt} onChange={e => setRule({ ...rule, prompt: e.target.value })} /></label>
      <label className="ab-check"><input type="checkbox" checked={!!rule.allow_runninghub_retry}
        onChange={e => setRule({ ...rule, allow_runninghub_retry: e.target.checked ? true : undefined })} />允许使用 RunningHub 自动重做一次</label>
    </>}
    <label className="ab-check"><input type="checkbox" checked={rule.enabled} onChange={e => setRule({ ...rule, enabled: e.target.checked })} />启用此规则</label>
    <button className="ab-primary" disabled={busy}>保存规则</button>
  </form>;
}

function Flow({ kind }: { kind: Rule["kind"] }) {
  return <div className="ab-steps">{templates[kind].stages.map((stage, index) =>
    <span key={stage} className="ab-row">{index > 0 && <ArrowRight size={13} />}{stage}</span>)}</div>;
}

function RuleResult({ id }: { id: string }) {
  const result = useRead<{ prompt: string | null; retry: { audit: Audit; points?: number } | null }>("/automation/rules/" + id + "/result");
  return <div className="ab-stack">
    <Load pending={result.isPending} error={result.error} retry={() => void result.refetch()} />
    {result.data && !result.data.prompt && <p className="ab-muted">尚无需要改写的结果。</p>}
    {result.data?.prompt && <p className="ab-answer">{result.data.prompt}</p>}
    {result.data?.retry && <><p>重做积分 {result.data.retry.points ?? "—"}</p><RealismReport report={result.data.retry.audit} /></>}
  </div>;
}

function RulesPanel({ notify, assets }: { notify: PageProps["notify"]; assets: Asset[] }) {
  const rows = useRead<RuleRow[]>("/automation/rules", { interval: 9000 });
  const accounts = useRead<Account[]>("/accounts");
  const [edit, setEdit] = useState<RuleRow | Rule>();
  const [report, setReport] = useState("");
  const act = useAction(notify);
  return <div className="ab-stack">
    <Panel title="自动化模板"><div className="ab-grid">{Object.entries(templates).map(([key, value]) =>
      <button key={key} onClick={() => setEdit(newRule(key as Rule["kind"]))}><Plus size={15} />{value.name}</button>)}</div></Panel>
    <Load pending={rows.isPending} error={rows.error} retry={() => void rows.refetch()} />
    {rows.data?.length === 0 && <Panel><Empty title="选择一个模板，编辑执行条件并启用。" /></Panel>}
    {rows.data?.map(row => <Panel key={row.id} title={row.rule.name} action={<Badge tone={row.rule.enabled ? "ok" : ""}>
      {row.rule.enabled ? "已启用" : "已停用"}</Badge>}>
      <div className="ab-stack">
        <Flow kind={row.rule.kind} />
        <div className="ab-row spread"><span className="ab-mono">{row.rule.cron}</span>
          {row.rule.enabled && <small>下次 {dateTime(row.next_at)}</small>}{row.last_at && <small>最近 {dateTime(row.last_at)}</small>}</div>
        <div className="ab-row"><button onClick={() => setEdit(row)}>编辑</button>
          {row.rule.enabled && <button disabled={act.busy} onClick={() => void act.run(
            () => api("/automation/rules/" + row.id, { ...row.rule, enabled: false }, "PUT"), ["/automation/rules"], "规则已停用")}>停用</button>}
          {row.rule.kind === "realism" && <button onClick={() => setReport(row.id)}>质检与重做结果</button>}
          <button disabled={act.busy} onClick={() => {
            if (window.confirm("删除此自动化规则？")) void act.run(
              () => api("/automation/rules/" + row.id, undefined, "DELETE"), ["/automation/rules"], "规则已删除");
          }}>删除</button></div>
      </div>
    </Panel>)}
    {edit && <Overlay title={"id" in edit ? "编辑自动化规则" : "创建自动化规则"} onClose={() => setEdit(undefined)}>
      <RuleEditor initial={"id" in edit ? edit.rule : edit} accounts={accounts.data ?? []} assets={assets} busy={act.busy} save={rule =>
        void act.run(async () => {
          const id = "id" in edit ? edit.id : "";
          await api("/automation/rules" + (id ? "/" + id : ""), rule, id ? "PUT" : "POST");
          setEdit(undefined);
        }, ["/automation/rules"], "规则已保存")} />
    </Overlay>}
    {report && <Overlay title="质检与重做结果" onClose={() => setReport("")}><RuleResult id={report} /></Overlay>}
  </div>;
}

export function AutomationPluginsPage({ state, route, navigate, notify }: PageProps & { state?: State; route: string }) {
  const [, segment, selection = ""] = route.split("/");
  const tab: View = views.find(([id]) => id === segment)?.[0] ?? "deepseek";
  return <div className="ab-stack">
    <Tabs values={views} current={tab} select={id => navigate("automations/" + id)} />
    {tab === "deepseek" && <DeepSeekPanel notify={notify} />}
    {tab === "plugins" && <PluginPanel selected={selection} notify={notify} />}
    {tab === "rules" && <RulesPanel notify={notify} assets={state?.assets ?? []} />}
  </div>;
}

