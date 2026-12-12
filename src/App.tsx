import { Component, useEffect, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { ExplorerPage } from "./pages/ExplorerPage";

class ExplorerBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <main className="organizer-failed">
      <p role="alert">资源管理器读取失败</p>
      <button onClick={() => this.setState({ failed: false })}>重新打开</button>
    </main> : this.props.children;
  }
}

type Notice = { message: string; undo?: () => void };

export function App() {
  const [notice, setNotice] = useState<Notice>();
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(undefined), notice.undo ? 9000 : 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);
  return <main className="organizer">
    <ExplorerBoundary><ExplorerPage notify={(message, undo) => setNotice({ message, undo })} /></ExplorerBoundary>
    {notice && <div className="organizer-toast" role="status">
      {notice.message}
      {notice.undo && <button onClick={notice.undo}>撤销</button>}
      <button className="icon-button" aria-label="关闭通知" onClick={() => setNotice(undefined)}><X size={16} /></button>
    </div>}
  </main>;
}
