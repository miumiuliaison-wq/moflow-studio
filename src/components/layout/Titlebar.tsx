import { Command, Minus, Moon, Pause, Play, Search, Sparkles, Square, Sun, X } from "lucide-react";
import { isTauri } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import type { Theme } from "../../lib/types";

type Props = {
  theme: Theme; setTheme: (theme: Theme) => void; search: () => void; copilot: () => void;
  paused: boolean; canPause: boolean; stop: () => void; model: boolean; balance: number | null; home: () => void;
};

export function Titlebar(p: Props) {
  const window = isTauri() ? getCurrentWindow() : null;
  return <header className="ab-titlebar">
    <button className="ab-brand" aria-label="Atelier Bleu 总览" onClick={p.home}>
      <span className="ab-monogram" aria-hidden="true">A</span>
      <span><strong>Atelier Bleu</strong><small>Studio Créatif IA</small></span>
    </button>
    <div className="ab-command-wrap" data-tauri-drag-region>
      <button className="ab-command" onClick={p.search}><Search size={15} />搜索工作区和资源<kbd><Command size={11} /> Ctrl K</kbd></button>
    </div>
    <div className="ab-title-actions">
      <span className="ab-credit" title="RunningHub 余额">RH <b>{p.balance?.toLocaleString("zh-CN") ?? "—"}</b></span>
      <button className="ab-icon ab-model" title={p.model ? "DeepSeek 已配置" : "DeepSeek 未配置"} onClick={p.copilot} aria-label="打开 DeepSeek 副驾驶">
        <Sparkles size={16} /><i className={p.model ? "ready" : ""} />
      </button>
      <button className="ab-icon" title={p.theme === "jour" ? "Atelier Nuit" : "Galerie Jour"} aria-label="切换浅暗主题"
        onClick={() => p.setTheme(p.theme === "jour" ? "nuit" : "jour")}>{p.theme === "jour" ? <Moon size={16} /> : <Sun size={17} />}</button>
      <button className={"ab-stop" + (p.paused ? " paused" : "")} disabled={!p.canPause} onClick={p.stop}>
        {p.paused ? <Play size={14} /> : <Pause size={15} />}<span>{p.paused ? "恢复" : "急停"}</span>
      </button>
      {window && <div className="ab-window">
        <button className="ab-icon" aria-label="最小化" onClick={() => void window.minimize()}><Minus size={14} /></button>
        <button className="ab-icon" aria-label="最大化或还原" onClick={() => void window.toggleMaximize()}><Square size={11} /></button>
        <button className="ab-icon" aria-label="隐藏窗口" onClick={() => void window.close()}><X size={15} /></button>
      </div>}
    </div>
  </header>;
}

