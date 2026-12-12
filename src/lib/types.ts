export const platforms = { douyin: "抖音", kuaishou: "快手", xiaohongshu: "小红书" } as const;
export type Platform = keyof typeof platforms;
export const intents = { praise: "夸赞", outfit: "问穿搭同款", question: "互动提问", negative: "负面过滤", other: "其他" } as const;
export type Intent = keyof typeof intents;
export type Theme = "jour" | "nuit";
export type Account = {
  id: string; name: string; platform: Platform; state: string; updated: string;
  persona_id: string | null; avatar_url: string | null; followers: number | null; works: number | null; replies_today: number;
};
export type PersonaInput = {
  persona_name: string; age_style: string; tone: string; catchphrases: string[];
  banned_words: string[]; disclosure_mode: "off" | "aigc"; reply_boundaries: string;
};
export type Persona = PersonaInput & { id: string };
export type CommentState = "pending" | "drafted" | "replied" | "ignored" | "review";
export type Draft = { intent: Intent; risk_flag: boolean; candidates: string[] };
export type Comment = Draft & {
  id: string; account_id: string; platform: Platform; work_id: string; work_title: string;
  author: string; text: string; likes: number; created: string; status: CommentState;
};
export type Policy = {
  enabled: boolean; intents: Array<"praise" | "outfit">; hourly_limit: number; daily_limit: number; blocked_words: string[];
};
export type PostInput = {
  account_ids: string[]; asset_id: string; title: string; caption: string; tags: string[];
  cover_seconds: number | null; aigc: boolean; publish_at: string; dry_run: boolean; confirm?: true;
};
export type DeliveryState = "queued" | "running" | "published" | "simulated" | "failed" | "review";
export type Delivery = {
  account_id: string; platform: Platform; state: DeliveryState; message: string;
  receipt: string | null; screenshot: boolean; updated: string;
};
export type Post = PostInput & { id: string; deliveries: Delivery[] };
export type CatalogCategory = "characters" | "outfits" | "scenes" | "dances";
export type CatalogItem = {
  id: string; category: CatalogCategory; title: string; tag: string; added_at: string; headless: boolean; prompt_hint: string;
};
export type Candidate = { id: string; title: string; source: string; cover: string; duration: number | null };
export type VideoPlatform = "douyin" | "bilibili" | "kuaishou";
export type Region = "all" | "domestic" | "intl";
export type Job = { id: string; state: string; message: string; progress: number };
export type Prompt = { id?: string; title: string; prompt: string; source: string; tags: string[]; model: string; url?: string };
export type Audit = {
  passed: boolean; verdict: string; realism_score?: number; ai_probability?: number | null;
  face_similarity_avg?: number | null; plastic_skin_risk?: number; temporal_flicker?: number;
  failure_reasons?: string[]; retry_hints?: string[];
};
export type Asset = {
  id: string; kind: "image" | "video"; path: string; available?: boolean; created: string;
  payload: { media?: { title?: string; author?: string }; probe?: { duration?: number } };
};
export type StudioState = {
  drafts: Array<{ id: string; title?: string }>;
  projects: Array<{ id: string; state: string; payload: { items?: Array<{ output?: string }> } }>;
};
export type EventRow = { seq: number; at: string; kind: string; ref: string; message: string };
export type State = {
  accounts: Array<{ id: string; name: string; state: string }>;
  assets: Asset[]; events: EventRow[]; paused: boolean; jobs: Job[];
};
export type Overview = {
  pending_comments: number; qc_total: number; qc_passed: number;
  deepseek_configured: boolean; deepseek_tokens: number;
};
export const modelNames = ["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"] as const;
export type DSSettings = { model: typeof modelNames[number]; base_url: string; monthly_token_budget: number };
export type DSInfo = { settings: DSSettings; configured: boolean; usage: { input: number; output: number } };
export type RuleBase = { name: string; enabled: boolean; cron: string };
export type Rule = RuleBase & (
  { kind: "comments"; account_id: string } |
  { kind: "images"; images: { prompt: string; region: Region; count: number; exclude_words: string[] } } |
  { kind: "publish" } |
  { kind: "realism"; asset_id: string; anchor_id: string; prompt: string; allow_runninghub_retry?: true }
);
export type RuleRow = { id: string; rule: Rule; next_at: string; last_at: string | null };
export type PluginDraft = { id: string; name: string; version: string; description: string; source: string };

export const dateTime = (value: string) => {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "时间未知" : date.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" });
};
export const assetTitle = (asset: Asset) => asset.payload.media?.title || asset.path.split(/[\\/]/).at(-1) || "未命名素材";
export const splitWords = (value: string) => [...new Set(value.split(/[，,\n]+/).map(item => item.trim()).filter(Boolean))];

