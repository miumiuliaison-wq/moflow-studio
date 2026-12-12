import { useState } from "react";
import { Globe, KeyRound, Play, Sparkles } from "lucide-react";
import { api, useRead } from "../lib/api";

interface CrawlJob {
  id: string;
  kind: string;
  title: string;
  state: "running" | "done" | "failed" | "login_required";
  progress: number;
  total: number;
  message: string;
  login_platform?: string;
  result?: Record<string, unknown>;
  created_at: string;
}

interface LoginPlatform {
  id: string;
  label: string;
  has_profile: boolean;
}

const PLATFORMS = [
  { id: "taobao", label: "淘宝/天猫" },
  { id: "pdd", label: "拼多多" },
  { id: "douyin_mall", label: "抖音商城" },
  { id: "jd", label: "京东" },
  { id: "1688", label: "1688" },
  { id: "xhs", label: "小红书" },
  { id: "booth", label: "BOOTH" },
  { id: "x", label: "X / Twitter" },
  { id: "bilibili", label: "B站" },
];

const FRAMING_OPTS = [
  { id: "full_body", label: "全身" },
  { id: "three_quarter", label: "7分(小腿上)" },
  { id: "half_body", label: "半身(盆骨上)" },
];

const PRESETS = [
  "去拼多多和淘宝爬 20 张辣妹连衣裙全身和7分模特图",
  "去小红书爬 15 张日常穿搭女生 7分图片",
  "去 BOOTH 爬 10 张 VRChat 衣装全身预览图",
  "去 B站 爬 10 条客厅单人舞蹈视频",
];

export function PromptCrawlerPage({
  navigate,
  notify,
}: {
  navigate: (path: string) => void;
  notify: (msg: string) => void;
}) {
  const [prompt, setPrompt] = useState("");
  const [platforms, setPlatforms] = useState<string[]>(["booth"]);
  const [query, setQuery] = useState("");
  const [urlsText, setUrlsText] = useState("");
  const [media, setMedia] = useState<"all" | "image" | "video">("all");
  const [limit, setLimit] = useState(15);
  const [framing, setFraming] = useState<string[]>([]);
  const [modelOnly, setModelOnly] = useState(false);
  const [headed, setHeaded] = useState(false);
  const [busy, setBusy] = useState(false);

  const jobs = useRead<{ jobs: CrawlJob[] }>("/explorer/jobs", { interval: 3000 });
  const logins = useRead<{ platforms: LoginPlatform[] }>("/explorer/login/status", { interval: 10000 });

  const toggleItem = (arr: string[], val: string, setArr: (v: string[]) => void) => {
    setArr(arr.includes(val) ? arr.filter(x => x !== val) : [...arr, val]);
  };

  const handleParse = async (textOverride?: string) => {
    const raw = (textOverride ?? prompt).trim();
    if (!raw) return;
    try {
      const parsed = await api<{
        urls: string[];
        platforms: string[];
        query: string;
        media: "all" | "image" | "video";
        limit: number;
        framing: string[];
        model_only: boolean;
      }>("/explorer/crawl/parse-prompt", { prompt: raw });
      if (parsed.platforms.length) setPlatforms(parsed.platforms);
      setQuery(parsed.query || "");
      if (parsed.urls.length) setUrlsText(parsed.urls.join("\n"));
      setMedia(parsed.media || "all");
      setLimit(parsed.limit || 15);
      setFraming(parsed.framing || []);
      setModelOnly(Boolean(parsed.model_only));
      notify("已解析提示词参数，可直接启动自动爬取");
    } catch (err) {
      notify(err instanceof Error ? err.message : "解析失败");
    }
  };

  const handleStart = async () => {
    const urls = urlsText
      .split(/\r?\n/)
      .map(s => s.trim())
      .filter(Boolean);
    if (!urls.length && (!query.trim() || !platforms.length) && !prompt.trim()) {
      notify("请输入自然语言提示词、搜索词或直接粘贴链接");
      return;
    }
    setBusy(true);
    try {
      await api("/explorer/crawl/start", {
        prompt: prompt.trim(),
        urls,
        platforms,
        query: query.trim(),
        media,
        limit,
        framing,
        model_only: modelOnly,
        classify: true,
        organize: "none",
        headed,
      });
      notify("已启动后台爬取与自动景别分类任务");
      await jobs.refetch();
    } catch (err) {
      notify(err instanceof Error ? err.message : "启动失败");
    } finally {
      setBusy(false);
    }
  };

  const handleLogin = async (plat: string) => {
    try {
      await api(`/explorer/login/${plat}`, {});
      notify(`正在弹出 ${plat} 扫码登录窗口，请登录完成后关闭浏览器`);
      await jobs.refetch();
    } catch (err) {
      notify(err instanceof Error ? err.message : "打开登录窗口失败");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Login Status Bar */}
      <div className="mf-card-box">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          <div style={{ fontWeight: 600, fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <KeyRound size={15} /> 平台本地登录会话（电商/社媒遇登录墙时点此一键扫码）
          </div>
          <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>持久化保存在 data/profiles/，绝不绕过验证码</span>
        </div>
        <div className="mf-chip-row">
          {(logins.data?.platforms ?? []).map(p => (
            <button
              key={p.id}
              className={"mf-btn" + (p.has_profile ? "" : "")}
              onClick={() => void handleLogin(p.id)}
              title="点击弹出浏览器扫码登录"
            >
              <span
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: 99,
                  background: p.has_profile ? "var(--status-pass)" : "var(--ink-muted)",
                  display: "inline-block",
                }}
              />
              {p.label} {p.has_profile ? "已存会话" : "去登录"}
            </button>
          ))}
        </div>
      </div>

      <div className="mf-panel-grid">
        {/* Left: Prompt + Parameter Builder */}
        <div className="mf-card-box">
          <div style={{ fontWeight: 600, fontSize: 14.5, display: "flex", alignItems: "center", gap: 6 }}>
            <Sparkles size={15} /> 输入提示词，自动解析并爬取归类
          </div>

          <div className="mf-chip-row">
            {PRESETS.map(p => (
              <button
                key={p}
                className="mf-chip"
                onClick={() => {
                  setPrompt(p);
                  void handleParse(p);
                }}
              >
                {p}
              </button>
            ))}
          </div>

          <textarea
            className="mf-textarea"
            value={prompt}
            onChange={e => setPrompt(e.target.value)}
            placeholder="例如：去拼多多和淘宝爬 20 张辣妹连衣裙全身和7分模特图；或直接粘贴 X / 小红书 / BOOTH / 淘宝 / 任意网页链接..."
          />

          <div style={{ display: "flex", gap: 8 }}>
            <button className="mf-btn" onClick={() => void handleParse()}>
              解析提示词参数
            </button>
            <button className="mf-btn primary" disabled={busy} onClick={() => void handleStart()}>
              <Play size={13} /> 立即开始自动爬取 + 景别分类
            </button>
          </div>

          <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 10, display: "flex", flexDirection: "column", gap: 10 }}>
            <div>
              <div className="mf-exp-group-title" style={{ paddingLeft: 0 }}>目标平台（支持多选）</div>
              <div className="mf-chip-row">
                {PLATFORMS.map(p => (
                  <button
                    key={p.id}
                    className={"mf-chip" + (platforms.includes(p.id) ? " active" : "")}
                    onClick={() => toggleItem(platforms, p.id, setPlatforms)}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 120px 100px", gap: 8 }}>
              <input
                className="mf-select"
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="搜索关键词（如：辣妹连衣裙 模特）"
              />
              <select className="mf-select" value={media} onChange={e => setMedia(e.target.value as "all" | "image" | "video")}>
                <option value="all">图 + 视频</option>
                <option value="image">仅图片</option>
                <option value="video">仅视频</option>
              </select>
              <input
                className="mf-select"
                type="number"
                min={1}
                max={80}
                value={limit}
                onChange={e => setLimit(Number(e.target.value) || 15)}
                title="目标数量"
              />
            </div>

            <div>
              <div className="mf-exp-group-title" style={{ paddingLeft: 0 }}>自动景别过滤（不选则全部保留并打标）</div>
              <div className="mf-chip-row">
                {FRAMING_OPTS.map(f => (
                  <button
                    key={f.id}
                    className={"mf-chip" + (framing.includes(f.id) ? " active" : "")}
                    onClick={() => toggleItem(framing, f.id, setFraming)}
                  >
                    只要 {f.label}
                  </button>
                ))}
                <button
                  className={"mf-chip" + (modelOnly ? " active" : "")}
                  onClick={() => setModelOnly(v => !v)}
                >
                  仅留人物模特图（滤掉平铺/尺码表）
                </button>
                <button
                  className={"mf-chip" + (headed ? " active" : "")}
                  onClick={() => setHeaded(v => !v)}
                >
                  可视浏览器窗口
                </button>
              </div>
            </div>

            <div>
              <div className="mf-exp-group-title" style={{ paddingLeft: 0 }}>
                <Globe size={11} style={{ display: "inline", marginRight: 4 }} />
                或直接粘贴任意网址（每行一个，支持 X / 小红书 / BOOTH / 淘宝 / 拼多多 / Pixiv / 任意站点）
              </div>
              <textarea
                className="mf-textarea"
                style={{ minHeight: 64 }}
                value={urlsText}
                onChange={e => setUrlsText(e.target.value)}
                placeholder="https://booth.pm/en/items/...\nhttps://item.taobao.com/item.htm?id=..."
              />
            </div>
          </div>
        </div>

        {/* Right: Live Jobs Queue */}
        <div className="mf-card-box">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontWeight: 600, fontSize: 14.5 }}>后台任务与自动入库进度</span>
            <button className="mf-btn" onClick={() => navigate("explorer")}>去资源库查看</button>
          </div>
          {(jobs.data?.jobs ?? []).length === 0 ? (
            <div style={{ padding: 28, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
              暂无运行中任务。输入提示词后点击「立即开始自动爬取」即可看到实时进度。
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 520, overflowY: "auto" }}>
              {(jobs.data?.jobs ?? []).map(j => (
                <div key={j.id} className="mf-job-row">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <span style={{ fontWeight: 600, fontSize: 13 }}>{j.title}</span>
                    <span className={"mf-status-pill " + j.state}>
                      {{ running: "执行中", done: "已完成", failed: "失败", login_required: "需登录" }[j.state]}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>{j.message}</div>
                  {j.state === "login_required" && j.login_platform && (
                    <div>
                      <button className="mf-btn primary" onClick={() => void handleLogin(j.login_platform!)}>
                        <KeyRound size={12} /> 立即弹出 {j.login_platform} 扫码登录
                      </button>
                    </div>
                  )}
                  {j.state === "done" && j.kind === "crawl" && (
                    <div>
                      <button className="mf-btn" onClick={() => navigate("explorer")}>
                        在资源管理器中查看新入库素材
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
