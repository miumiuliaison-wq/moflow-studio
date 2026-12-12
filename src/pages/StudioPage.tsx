import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { Aperture, ArrowRight } from "lucide-react";
import { ProductionPanel, ProductionSettingsPanel } from "../Production";
import { RunningHubPage } from "../RunningHubPage";
import { Studio } from "../Studio";
import { StudioTabs, studioTabs } from "../Workspace";
import { Badge, Empty, Load, Panel, Tabs, type PageProps } from "../components/ui/kit";
import { legacyApi, useRead } from "../lib/api";
import { assetTitle, type Account, type Audit, type State, type StudioState } from "../lib/types";

const tabs = [["studio", "创作项目"], ["batch", "批量生产"], ["hub", "RunningHub"], ["preferences", "产线配置"]] as const;
const recipes = [
  { name: "1 号 · 素人真实风", stages: ["2073016097397362689", "2013556064565858306", "2002895355370958850"] },
  { name: "2 号 · 极速产线", stages: ["2065651452301078528", "2076665141367066626"] },
];

export function StudioPage({ navigate, notify, route, state, refreshState, suspended, openCopilot }: PageProps & {
  route: string; state?: State; refreshState: () => Promise<unknown>; suspended: boolean;
  openCopilot: (seed: string) => void;
}) {
  const copilotSeed = useRef("");
  const [selectedAccount, setSelectedAccount] = useState("");
  const [, sub, id = ""] = route.split("/");
  const selected = tabs.find(([key]) => key === sub)?.[0] ?? "studio";
  const studio = useRead<StudioState>("/studio/state", { active: selected === "studio", interval: 4500 });
  const accounts = useRead<Account[]>("/accounts");
  const originals = (accounts.data ?? []).filter(a => a.platform === "douyin");
  const account = originals.find(a => a.id === selectedAccount)?.id ??
    originals.find(a => a.state === "connected")?.id ?? originals[0]?.id ?? "default";
  const assets = state?.assets ?? [];
  const openFile = (path: string) => void invoke("open_path", { path }).catch(error => notify(String(error)));
  const tab = studioTabs.some(([key]) => key === sub) ? sub : "create";
  const showReports = selected === "studio" && (tab === "projects" || tab === "videos");
  const reports = useRead<Record<string, Audit>>("/realism/reports", { active: showReports, interval: 12000 });
  const outputs = new Set(studio.data?.projects.flatMap(project =>
    project.payload.items?.flatMap(item => item.output ? [item.output] : []) ?? []) ?? []);
  const finished = assets.filter(asset => outputs.has(asset.id)).slice(0, 12);
  const refresh = async () => { const [, next] = await Promise.all([refreshState(), studio.refetch()]); return next.data; };
  const displayRoute = (next: string) => navigate(next === "library" ? "assets" : next);
  return <div className="ab-stack">
    <Tabs values={tabs} current={selected} select={value => navigate(value === "studio" ? "studio" : "studio/" + value)} />
    {(selected === "studio" || selected === "batch") && originals.length > 1 && <div className="ab-row">
      <label>创作资料关联的抖音账号<select value={account} onChange={e => setSelectedAccount(e.target.value)}>
        {originals.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
    </div>}
    {selected === "studio" && <>
      {tab === "create" && <div className="ab-columns">{recipes.map(recipe => <Panel key={recipe.name} title={recipe.name} action={<Aperture size={18} />}>
        <div className="ab-steps ab-mono">{recipe.stages.map((stage, index) => <span className="ab-row" key={stage}>{index > 0 && <ArrowRight size={13} />}{stage}</span>)}</div>
      </Panel>)}</div>}
      <Load pending={studio.isPending} error={studio.error} retry={() => void studio.refetch()} />
      {studio.data && <div className="ab-legacy">
        <StudioTabs tab={tab} data={studio.data} navigate={displayRoute} />
        <Studio api={legacyApi} account={account} assets={assets} data={{ ...studio.data, accounts: originals, loaded: true }}
          tab={tab} id={id} notify={notify} navigate={displayRoute} refresh={refresh}
          openPath={openFile} onContext={context => { copilotSeed.current = context ? "请帮我完善这个创作项目的文案。" : ""; }}
          openAssistant={() => openCopilot(copilotSeed.current)} />
      </div>}
      {showReports && finished.length > 0 && <Panel title="成品质检与发布">
        <Load pending={reports.isPending} error={reports.error} retry={() => void reports.refetch()} />
        {finished.map(asset => {
          const report = reports.data?.[asset.id];
          return <div key={asset.id} className="ab-list-item ab-row spread">
            <div><b>{assetTitle(asset)}</b><div className="ab-row">
              <Badge tone={report?.passed ? "ok" : report ? "warn" : ""}>{report ? (report.passed ? "质检通过" : "质检需复核") : "待检测"}</Badge>
              {report?.ai_probability != null && <Badge>AI 率 {(report.ai_probability * 100).toFixed(1)}%</Badge>}
              {report?.face_similarity_avg != null && <Badge>锁脸 {report.face_similarity_avg.toFixed(2)}</Badge>}
            </div></div>
            <div className="ab-row"><button onClick={() => navigate("assets/realism/" + asset.id)}>打开检测</button>
              <button onClick={() => navigate("schedule/" + asset.id)}>创建排期</button></div>
          </div>;
        })}
      </Panel>}
    </>}
    {selected === "batch" && <Panel title="批量生产" className="ab-legacy">
      {state ? <ProductionPanel account={account} assets={assets} notify={notify} openPath={openFile} />
        : <Empty title="请连接本地引擎以读取产线和素材。" />}
    </Panel>}
    {selected === "preferences" && <Panel title="生产配置" className="ab-legacy"><ProductionSettingsPanel notify={notify} onModelsChanged={() => void refreshState()} /></Panel>}
    {selected === "hub" && <div className="ab-legacy"><RunningHubPage api={legacyApi} notify={notify} suspended={suspended} /></div>}
  </div>;
}

