import { useQuery } from "@tanstack/react-query";

const prefix = "/api/v1";
let session: Promise<void> | undefined;

const sessionReady = () => session ??= fetch(import.meta.env.DEV ? "/atelier-session" : "/", {
  credentials: "include", cache: "no-store",
}).then(response => {
  if (!response.ok) throw Error("本地服务尚未建立会话");
  void response.body?.cancel();
}).catch(error => {
  session = undefined;
  throw error;
});

function message(data: unknown, status: number): string {
  if (data && typeof data === "object" && "detail" in data) {
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      const fields = data.detail.map(issue => Array.isArray(issue?.loc) ? issue.loc.slice(1).join(".") : "").filter(Boolean);
      return fields.length ? "请检查表单字段 " + [...new Set(fields)].join("、") : "输入内容格式有误";
    }
  }
  return status === 403 ? "本地安全策略拒绝了请求" : "本地服务请求失败（" + status + "）";
}

async function request(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<Response> {
  const write = !["GET", "HEAD", "OPTIONS"].includes(method);
  const send = () => fetch(prefix + path, {
    method, credentials: "include",
    headers: body === undefined || body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
  });
  try {
    if (write && import.meta.env.DEV) await sessionReady();
    let response = await send();
    if (write && response.status === 401) {
      session = undefined;
      await sessionReady();
      response = await send();
    }
    if (!response.ok) throw Error(message(await response.json().catch(() => null), response.status));
    return response;
  } catch (error) {
    if (error instanceof TypeError) throw Error("本地引擎尚未连接，请检查 7861 端口");
    throw error;
  }
}

export async function api<T = unknown>(path: string, body?: unknown, method?: string): Promise<T> {
  const response = await request(path, body, method);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const legacyApi = (path: string, body?: unknown, method?: string) => api(path, body, method);

export function useRead<T>(path: string, opts: { active?: boolean; interval?: number } = {}) {
  return useQuery({
    queryKey: [path], queryFn: () => api<T>(path), enabled: opts.active ?? true,
    refetchInterval: opts.interval, retry: false,
  });
}

export function query(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== "") params.set(key, String(value));
  return params.size ? "?" + params : "";
}

export async function copilot(text: string, context: string, write: (text: string) => void) {
  const response = await request("/deepseek/copilot", { text, context });
  if (!response.body) throw Error("副驾驶没有返回内容");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const entries = buffer.split("\n\n");
      buffer = entries.pop() ?? "";
      for (const line of entries) {
        if (!line.startsWith("data: ")) continue;
        const update = JSON.parse(line.slice(6)) as { text?: string; error?: string };
        if (update.error) throw Error(update.error);
        if (update.text) write(update.text);
      }
    }
  } finally {
    await reader.cancel();
  }
}

