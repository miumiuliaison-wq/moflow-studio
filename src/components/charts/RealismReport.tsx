import { Badge } from "../ui/kit";
import type { Audit } from "../../lib/types";

const verdicts: Record<string, string> = { PASS: "通过", RETRY_WORKFLOW: "建议检查工作流", RETRY_PROMPT: "建议改写提示词", REJECT: "未通过" };
const tips: Record<string, string> = {
  keep_face_frontal_and_unobstructed: "保持正脸可见，减少遮挡。",
  lock_face_identity_and_reduce_head_turn: "加强身份一致性，减少转头幅度。",
  inject_natural_skin_pores_and_candid_grain: "补充自然皮肤纹理和轻微颗粒。",
  remove_glossy_lighting_and_add_skin_texture: "减弱高光，保留皮肤纹理。",
  stabilize_background_and_soften_motion: "稳定背景，降低动作幅度。",
};

export function RealismReport({ report }: { report: Audit }) {
  const items = [
    { label: "综合真实度", value: report.realism_score, max: 100, unit: "" },
    { label: "AI 率", value: report.ai_probability, max: 1, unit: "%" },
    { label: "人脸余弦相似度", value: report.face_similarity_avg, max: 1, unit: "" },
    { label: "塑料肤质风险", value: report.plastic_skin_risk, max: 1, unit: "%" },
    { label: "二阶画面闪烁", value: report.temporal_flicker, max: 1, unit: "%" },
  ];
  return <div className="ab-stack">
    <Badge tone={report.passed ? "ok" : "warn"}>{verdicts[report.verdict] ?? report.verdict}</Badge>
    <div className="ab-result-grid">{items.map(({ label, value, max, unit }) => <div className="ab-meter" key={label}>
      <small>{label}</small>
      <b>{value == null ? "无结果" : unit === "%" ? (value * 100).toFixed(1) + "%" : Number(value.toFixed(3))}</b>
      {value != null && <progress value={Math.max(0, Math.min(value, max))} max={max} aria-label={label} />}
    </div>)}</div>
    {!!report.retry_hints?.length && <ul>{report.retry_hints.map(hint => <li key={hint}>{tips[hint] ?? hint}</li>)}</ul>}
    {!!report.failure_reasons?.length && <details><summary>检测细节</summary><ul>{report.failure_reasons.map(reason => <li key={reason}>{reason}</li>)}</ul></details>}
  </div>;
}

