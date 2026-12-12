import { useState } from "react";
import { ArrowUp } from "lucide-react";
import { copilot } from "../../lib/api";
import { Overlay, useAction, type PageProps } from "../ui/kit";

export function DeepSeekCopilotDrawer({ context, seed, close, notify }: {
  context: string; seed: string; close: () => void; notify: PageProps["notify"];
}) {
  const [text, setText] = useState(seed);
  const [output, setOutput] = useState("");
  const action = useAction(notify);
  return <Overlay title="DeepSeek 副驾驶" onClose={close} drawer>
    <div className="ab-stack">
      <p className="ab-muted">当前上下文 · {context}</p>
      <form className="ab-stack" onSubmit={e => {
        e.preventDefault();
        setOutput("");
        void action.run(() => copilot(text, context, part => setOutput(old => old + part)));
      }}>
        <label>创作请求<textarea required maxLength={6000} rows={5} value={text} onChange={e => setText(e.target.value)}
          placeholder="润色文案、调整提示词或拟一条回复" /></label>
        <button className="ab-primary" disabled={action.busy}><ArrowUp size={15} />{action.busy ? "生成中…" : "发送给 DeepSeek"}</button>
      </form>
      {action.error && <p className="ab-error" role="alert">{action.error}</p>}
      {output && <div className="ab-answer" aria-live="polite">{output}</div>}
      {output && <button onClick={() => void action.run(() => navigator.clipboard.writeText(output), [], "已复制")}>复制结果</button>}
    </div>
  </Overlay>;
}

