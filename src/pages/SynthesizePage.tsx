import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Copy, Film, Image as ImageIcon, Layers, Sparkles } from "lucide-react";
import { api, useRead } from "../lib/api";
import type { ExplorerAsset } from "./ExplorerPage";

type SynthTray = Partial<Record<"face" | "body" | "scene" | "dance", ExplorerAsset>>;

interface CompatRes {
  compatible: boolean;
  reason: string;
  portrait_framing: string;
  dance_framing: string;
}

interface CopyItem {
  title?: string;
  desc?: string;
  caption?: string;
  hashtags?: string[];
  viral_score?: number;
  platform?: string;
}

export function SynthesizePage({
  navigate,
  notify,
  tray,
  setTray,
}: {
  navigate: (path: string) => void;
  notify: (msg: string) => void;
  tray: SynthTray;
  setTray: (fn: (prev: SynthTray) => SynthTray) => void;
}) {
  const [bgPrompt, setBgPrompt] = useState(
    "Remove the person, all text, watermarks, and UI icons cleanly. Preserve exact architecture, natural lighting, floor texture, and perspective as an empty real photograph.",
  );
  const [composePrompt, setComposePrompt] = useState(
    "Replace the head with Image 1's face and hair, keep natural clothing and body proportion from Image 2, seamlessly blend into Image 3's background with matching lighting and realistic phone-camera sharpness.",
  );
  const [aspectRatio, setAspectRatio] = useState("9:16");
  const [compat, setCompat] = useState<CompatRes | null>(null);
  const [forceMotion, setForceMotion] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copyQ, setCopyQ] = useState("");

  const copyList = useRead<{ items: CopyItem[] }>("/explorer/copywriting?q=" + encodeURIComponent(copyQ), { interval: 30000 });

  useEffect(() => {
    if (!tray.face || !tray.dance) {
      setCompat(null);
      return;
    }
    void api<CompatRes>("/explorer/check-compat", {
      portrait_id: tray.face.id,
      dance_id: tray.dance.id,
    })
      .then(setCompat)
      .catch(() => setCompat(null));
  }, [tray.face?.id, tray.dance?.id]);

  const clearSlot = (slot: keyof SynthTray) => setTray(prev => ({ ...prev, [slot]: undefined }));

  const runEmptyBg = async () => {
    const src = tray.scene || tray.dance || tray.body;
    if (!src) {
      notify("请先在资源库点选一张含背景的图或舞蹈视频设为「场景背景」");
      return;
    }
    if (!window.confirm("确认提交 RunningHub QwenImage2.1 空镜去人抠图？（预计消耗约 13–18 会员积分）")) return;
    setBusy(true);
    try {
      await api("/explorer/synthesize/empty-bg", { asset_id: src.id, prompt: bgPrompt });
      notify("已提交空镜提取任务，完成后自动入库 scenes/explorer_empty_bg");
    } catch (err) {
      notify(err instanceof Error ? err.message : "提交失败");
    } finally {
      setBusy(false);
    }
  };

  const runCompose = async () => {
    if (!tray.face) {
      notify("请先在资源库选一张「人物图」");
      return;
    }
    if (!window.confirm("确认提交 RunningHub 2102758266219864065 换头/场景融图？（预计消耗约 18–21 会员积分）")) return;
    setBusy(true);
    try {
      await api("/explorer/synthesize/compose", {
        face_asset_id: tray.face.id,
        body_asset_id: tray.body?.id ?? "",
        scene_asset_id: tray.scene?.id ?? "",
        prompt: composePrompt,
        aspect_ratio: aspectRatio,
      });
      notify("已提交融图任务，完成后请在资源库「AI 合成成品」预览确认");
    } catch (err) {
      notify(err instanceof Error ? err.message : "提交失败");
    } finally {
      setBusy(false);
    }
  };

  const runMotion = async () => {
    if (!tray.face || !tray.dance) {
      notify("请先在资源库选择「人物图」和「驱动舞蹈视频」");
      return;
    }
    if (!window.confirm("确认提交 RunningHub SCAIL2-V3 高清 30fps 动作迁移？（预计消耗约 120–160 会员积分）")) return;
    setBusy(true);
    try {
      await api("/explorer/synthesize/motion", {
        portrait_asset_id: tray.face.id,
        dance_asset_id: tray.dance.id,
        width: 720,
        height: 1280,
        fps: 30,
        force: forceMotion,
      });
      notify("已提交动作迁移任务，成品视频完成后自动入库 outputs/explorer_synth");
    } catch (err) {
      notify(err instanceof Error ? err.message : "提交失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Current Synthesis Tray */}
      <div className="mf-card-box">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontWeight: 600, fontSize: 14.5, display: "flex", alignItems: "center", gap: 6 }}>
            <Layers size={15} /> 当前合成素材槽（在「资源库」右侧检查器一键选入）
          </span>
          <button className="mf-btn" onClick={() => navigate("explorer")}>返回资源库挑选素材</button>
        </div>

        <div className="mf-slot-grid" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
          {(
            [
              ["face", "① 人物图 / 换头源"],
              ["body", "② 穿搭/身材参考(可选)"],
              ["scene", "③ 空镜场景背景"],
              ["dance", "④ 驱动舞蹈视频"],
            ] as const
          ).map(([key, title]) => {
            const asset = tray[key];
            return (
              <div key={key} className="mf-slot">
                <div style={{ fontSize: 12, fontWeight: 600 }}>{title}</div>
                {asset ? (
                  <>
                    <img src={asset.thumb_url} alt={asset.filename} />
                    <div style={{ fontSize: 11, color: "var(--ink-secondary)", wordBreak: "break-all" }}>
                      {asset.filename}
                    </div>
                    <button className="mf-btn" onClick={() => clearSlot(key)}>清空</button>
                  </>
                ) : (
                  <div style={{ fontSize: 11.5, color: "var(--ink-muted)", padding: "26px 0" }}>
                    未选择
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* 3-Step Pipeline */}
      <div className="mf-panel-grid">
        <div className="mf-card-box">
          <div style={{ fontWeight: 600, fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <Sparkles size={15} /> Step 1 & 2：空镜提取 / 换头融图生图（先出图确认）
          </div>
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            工作流：RunningHub QwenImage2.1 (`2102758266219864065`，约 15–20 会员积分/张)
          </div>

          <label style={{ fontSize: 12, fontWeight: 600 }}>空镜去人提示词（使用槽位 ③ 或 ④）</label>
          <textarea className="mf-textarea" style={{ minHeight: 58 }} value={bgPrompt} onChange={e => setBgPrompt(e.target.value)} />
          <div>
            <button className="mf-btn" disabled={busy} onClick={() => void runEmptyBg()}>
              <ImageIcon size={13} /> 提取空镜背景
            </button>
          </div>

          <label style={{ fontSize: 12, fontWeight: 600, marginTop: 6 }}>换头 / 穿搭 / 场景融合提示词（使用槽位 ① + ② + ③）</label>
          <textarea className="mf-textarea" value={composePrompt} onChange={e => setComposePrompt(e.target.value)} />
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <select className="mf-select" value={aspectRatio} onChange={e => setAspectRatio(e.target.value)}>
              <option value="9:16">9:16 竖屏</option>
              <option value="3:4">3:4 竖版</option>
              <option value="1:1">1:1 方形</option>
            </select>
            <button className="mf-btn primary" disabled={busy || !tray.face} onClick={() => void runCompose()}>
              <Sparkles size={13} /> 生成融合人像图（预览确认）
            </button>
          </div>
        </div>

        <div className="mf-card-box">
          <div style={{ fontWeight: 600, fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <Film size={15} /> Step 3：SCAIL2-V3 高清动作迁移（自动校验景别）
          </div>
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            工作流：RunningHub SCAIL2-V3 (`2076665141367066626`，720×1280 @ 30fps，约 120–160 积分)
          </div>

          {compat ? (
            <div
              style={{
                padding: "10px 12px",
                borderRadius: 8,
                background: compat.compatible ? "rgba(8, 114, 77, 0.12)" : "rgba(167, 33, 50, 0.12)",
                color: compat.compatible ? "var(--status-pass)" : "var(--status-danger)",
                fontSize: 12.5,
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              {compat.compatible ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
              <span>
                {compat.reason}（人物图: {compat.portrait_framing} / 舞蹈: {compat.dance_framing}）
              </span>
            </div>
          ) : (
            <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              同时选中槽位 ①（人物图）和槽位 ④（驱动舞蹈视频）后，将自动运行 MediaPipe 景别匹配检查。
            </div>
          )}

          {compat && !compat.compatible && (
            <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
              <input type="checkbox" checked={forceMotion} onChange={e => setForceMotion(e.target.checked)} />
              忽略景别不匹配警告，强制生成
            </label>
          )}

          <div>
            <button
              className="mf-btn primary"
              disabled={busy || !tray.face || !tray.dance || (compat !== null && !compat.compatible && !forceMotion)}
              onClick={() => void runMotion()}
            >
              <Film size={13} /> 启动动作迁移生成视频
            </button>
          </div>
        </div>
      </div>

      {/* Copywriting Corpus */}
      <div className="mf-card-box">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <span style={{ fontWeight: 600, fontSize: 14 }}>爆款文案库（copywriting_corpus.jsonl）</span>
          <input
            className="mf-select"
            style={{ width: 240 }}
            value={copyQ}
            onChange={e => setCopyQ(e.target.value)}
            placeholder="筛选文案关键词..."
          />
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 8, maxHeight: 240, overflowY: "auto" }}>
          {(copyList.data?.items ?? []).slice(0, 18).map((c, idx) => {
            const text = [c.title, c.desc || c.caption, (c.hashtags || []).map(h => "#" + h).join(" ")].filter(Boolean).join(" ");
            return (
              <div key={idx} className="mf-job-row">
                <div style={{ fontSize: 12.5, color: "var(--ink-primary)" }}>{text.slice(0, 110)}</div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {c.platform || "corpus"} · 热度 {Math.round(c.viral_score || 0)}
                  </span>
                  <button
                    className="mf-btn"
                    onClick={() => {
                      void navigator.clipboard.writeText(text);
                      notify("已复制文案到剪贴板");
                    }}
                  >
                    <Copy size={11} /> 复制
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
