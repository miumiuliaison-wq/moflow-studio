import * as Dialog from "@radix-ui/react-dialog";
import { AlertCircle, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

export const nbsp = "\u00a0";
export type PageProps = { navigate: (path: string) => void; notify: (message: string) => void };

export function useAction(notify: PageProps["notify"]) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run<T>(operation: () => Promise<T>, paths: string[] = [], success?: string) {
    setBusy(true);
    setError("");
    try {
      const result = await operation();
      for (const path of paths) {
        void client.invalidateQueries({ predicate: item => typeof item.queryKey[0] === "string" && item.queryKey[0].startsWith(path) });
      }
      if (success) notify(success);
      return result;
    } catch (caught) {
      const detail = caught instanceof Error ? caught.message : String(caught);
      setError(detail);
      notify(detail);
    } finally {
      setBusy(false);
    }
  }
  return { run, busy, error };
}

export function Panel({ title, children, action, className = "" }: {
  title?: string; children: ReactNode; action?: ReactNode; className?: string;
}) {
  return <section className={"ab-panel " + className}>
    {(title || action) && <header className="ab-panel-head"><h2>{title}</h2>{action}</header>}
    {children}
  </section>;
}

export function Empty({ title, action }: { title: string; action?: ReactNode }) {
  return <div className="ab-empty"><span aria-hidden="true" /> <p>{title}</p>{action}</div>;
}

export function Load({ pending, error, retry }: { pending: boolean; error: Error | null; retry?: () => void }) {
  if (error) return <div className="ab-error" role="alert"><AlertCircle size={16} /><span>{error.message}</span>
    {retry && <button onClick={retry}>重试</button>}</div>;
  if (!pending) return null;
  return <div className="ab-skeleton" role="status" aria-label="正在加载"><span /><span /><span /></div>;
}

export function Badge({ children, tone = "" }: { children: ReactNode; tone?: "ok" | "warn" | "danger" | "" }) {
  return <span className={"ab-badge " + tone}>{children}</span>;
}

export function Overlay({ title, onClose, children, drawer = false }: {
  title: string; onClose: () => void; children: ReactNode; drawer?: boolean;
}) {
  return <Dialog.Root open onOpenChange={open => { if (!open) onClose(); }}>
    <Dialog.Portal>
      <Dialog.Overlay className="ab-backdrop" />
      <Dialog.Content className={"atelier-ui ab-dialog" + (drawer ? " ab-drawer" : "")} aria-describedby={undefined}>
        <header><Dialog.Title>{title}</Dialog.Title>
          <Dialog.Close asChild><button className="ab-icon" aria-label="关闭"><X size={18} /></button></Dialog.Close>
        </header>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}

export function Tabs<T extends string>({ values, current, select }: {
  values: ReadonlyArray<readonly [T, string]>; current: T; select: (value: T) => void;
}) {
  return <div className="ab-tabs" aria-label="切换视图">
    {values.map(([id, label]) => <button key={id} aria-pressed={current === id} onClick={() => select(id)}>{label}</button>)}
  </div>;
}

