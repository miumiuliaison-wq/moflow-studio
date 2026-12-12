window.__ModuleLoader__.load({
  id: "dsh-atelier-bleu",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });

    const react = require("react");
    const h = react.createElement;
    const { useState, useEffect, useCallback } = react;

    const name = "dsh-atelier-bleu";
    const inject = ["slots"];

    const KLEIN = "#002FA7";
    const KLEIN_BRIGHT = "#1F57FF";
    const SIDEBAR_WIDTH = 416;

    async function callApi(op, extra) {
      const res = await fetch("/atelier-bleu/api", {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(Object.assign({ op }, extra || {})),
      });
      const data = await res.json().catch(() => ({ ok: false, error: "响应解析失败" }));
      if (!res.ok || data.ok === false) {
        throw new Error(data.error || ("HTTP " + res.status));
      }
      return data;
    }

    /** Push DSH main layout left when sidebar opens so it NEVER overlaps chat. */
    function useSidebarLayoutPush(open) {
      useEffect(() => {
        const id = "dsh-atelier-bleu-layout-push";
        const existing = document.getElementById(id);
        if (!open) {
          if (existing) existing.remove();
          return;
        }
        const style = existing || document.createElement("style");
        style.id = id;
        style.textContent = `
          html, body { overflow-x: hidden !important; }
          #root, #app, main, [data-dsh-shell], body > div:first-of-type {
            max-width: calc(100vw - ${SIDEBAR_WIDTH}px) !important;
            box-sizing: border-box !important;
          }
        `;
        if (!existing) document.head.appendChild(style);
        return () => {
          const tag = document.getElementById(id);
          if (tag) tag.remove();
        };
      }, [open]);
    }

    /** Insert or append text directly into DSH's chat composer (clipboard fallback). */
    function sendToComposer(text, setToast, mode) {
      const append = mode === "append";
      try {
        const el = document.querySelector('textarea:not([disabled]), [contenteditable="true"][role="textbox"]');
        if (el) {
          el.focus();
          const current = (el.tagName === "TEXTAREA" ? el.value : (el.textContent || "")) || "";
          const next = append && current.trim() ? (current.trimEnd() + "\n" + text) : text;
          if (el.tagName === "TEXTAREA") {
            const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set;
            setter.call(el, next);
            el.dispatchEvent(new Event("input", { bubbles: true }));
          } else {
            el.textContent = next;
            el.dispatchEvent(new Event("input", { bubbles: true }));
          }
          setToast(append ? "已追加路径到对话框" : "已填入指令，回车即可执行");
          return;
        }
      } catch { /* fallback */ }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(
          () => setToast("已复制到剪贴板，粘贴到对话框即可"),
          () => setToast("请手动复制后粘贴到对话框")
        );
      }
    }

    const WORKFLOW_BUTTONS = [
      {
        badge: "01",
        label: "查余额",
        desc: "查 RunningHub 实时会员积分与记忆库剩余未用素材",
        prompt: "请调用 atelier_rh_balance 和 atelier_memory_summary，汇报我的 RunningHub 国际站实时会员积分余额、各账号已生成数量以及本地未用舞蹈数量。",
      },
      {
        badge: "02",
        label: "随机选评论回复",
        desc: "拉取抖音最新评论，随机选几条按人设起草回复并等我确认",
        prompt: "请加载 atelier-bleu-douyin-ops 技能，检查我的抖音账号状态并同步最新作品评论，随机挑选 3-5 条有互动价值的评论，按账号绑定的人设起草自然口语化回复发给我确认，确认后再发送。",
      },
      {
        badge: "03",
        label: "定时发布未发视频",
        desc: "对照抖音已发记录，选 1 条未发布成品创建定时发布任务",
        prompt: "请加载 atelier-bleu-douyin-ops 技能，先查看我的抖音账号作品、已发布库与本地成品库（atelier_catalog_list + atelier_memory_summary），挑出 1 条还没发布过的视频，写好去 AI 味标题与话题标签，先用 dry_run=true 创建定时发布任务校验并给我确认。",
      },
      {
        badge: "04",
        label: "爬10条舞蹈 → 生AI图 → 动作迁移",
        desc: "全新高动态热舞 + 10张不同长相AI穿搭图 + SCAIL2-V3 批量出片",
        prompt: "请加载 atelier-bleu-master、atelier-bleu-crawlers-qc、atelier-bleu-script-authoring 技能：先查记忆库未用舞蹈，必要时调用 atelier_crawl_dances 补爬全新竖屏热舞凑齐 10 条（严格避开已用 BV），编写带 --dry-run 查重的新批产脚本，用 2065651452301078528 生 10 张不同长相 AI 图并用 2076665141367066626（SCAIL2-V3 完整原时长）跑动作迁移。",
      },
      {
        badge: "05",
        label: "人物图 + MiniMax 提示词生视频",
        desc: "选人物母版图 + 6维反AI味提示词编译 + Hailuo/MiniMax 生视频",
        prompt: "请加载 atelier-bleu-prompt-engineering 技能，结合我选的人物图片（若未指定请先列出人物母版库让我挑），检索开源提示词库并用 atelier_prompt_compile 按 6 维反 AI 味公式编译 MiniMax/Hailuo (hailuo_i2v) 提示词，生成高真实感日常微动作视频。",
      },
      {
        badge: "06",
        label: "爬二次元图 → 转真人 → 动作迁移",
        desc: "爬白底角色设计图 → 2097718173339865089 转真人 → SCAIL2 跳舞",
        prompt: "请加载 atelier-bleu-master 与 atelier-bleu-crawlers-qc 技能：问我目标角色名（或从二次元图库选未做过的白底设计图），用 atelier_crawl_anime(mode='design') 爬图，再挑一条未用舞蹈通过 atelier_run_pipeline(pipeline='anime_to_real', skip_bg_swap=true) 直出真人热舞视频。",
      },
    ];

    const PLATFORMS = { douyin: "抖音", kuaishou: "快手", xiaohongshu: "小红书" };
    const STATES = { connected: "已登录", not_logged_in: "未登录", waiting_login: "等待扫码", cookie_expired: "已过期" };

    function AtelierBleuSidebar() {
      const [open, setOpen] = useState(false);
      const [tab, setTab] = useState("work");
      const [outSub, setOutSub] = useState("outputs");
      const [libKind, setLibKind] = useState("anime");
      const [libFolder, setLibFolder] = useState("");
      const [libData, setLibData] = useState({ folders: [], total: 0, items: [] });
      const [pubData, setPubData] = useState({ total: 0, items: [] });
      const [data, setData] = useState(null);
      const [loading, setLoading] = useState(false);
      const [busy, setBusy] = useState(false);
      const [error, setError] = useState("");
      const [toast, setToast] = useState("");
      const [newName, setNewName] = useState("");
      const [newPlat, setNewPlat] = useState("douyin");
      const [preview, setPreview] = useState(null);

      useSidebarLayoutPush(open);

      const refresh = useCallback(async (silent) => {
        if (!silent) setLoading(true);
        setError("");
        try {
          const d = await callApi("bootstrap");
          setData(d);
        } catch (e) {
          setError(e.message || String(e));
        } finally {
          if (!silent) setLoading(false);
        }
      }, []);

      const loadLibrary = useCallback(async (kind, folder) => {
        try {
          const res = await callApi("libraryBrowse", { kind, folder: folder || "", limit: 80 });
          if (kind === "published") setPubData(res.data || { total: 0, items: [] });
          else setLibData(res.data || { folders: [], total: 0, items: [] });
        } catch (e) {
          setError(e.message || String(e));
        }
      }, []);

      useEffect(() => {
        if (!open) return;
        refresh(false);
        const iv = setInterval(() => refresh(true), 15000);
        return () => clearInterval(iv);
      }, [open, refresh]);

      useEffect(() => {
        if (!open) return;
        if (tab === "library") loadLibrary(libKind, libFolder);
        if (tab === "outputs" && outSub === "published") loadLibrary("published", "");
      }, [open, tab, outSub, libKind, libFolder, loadLibrary]);

      useEffect(() => {
        if (!toast) return;
        const t = setTimeout(() => setToast(""), 4200);
        return () => clearTimeout(t);
      }, [toast]);

      const runOp = async (op, body, okMsg) => {
        setBusy(true);
        setError("");
        try {
          await callApi(op, body);
          if (okMsg) setToast(okMsg);
          await refresh(true);
        } catch (e) {
          setError(e.message || String(e));
        } finally {
          setBusy(false);
        }
      };

      const btn = (primary) => ({
        cursor: busy ? "wait" : "pointer",
        border: primary ? "none" : "1px solid rgba(130, 166, 255, 0.28)",
        background: primary ? `linear-gradient(135deg, ${KLEIN}, ${KLEIN_BRIGHT})` : "rgba(255,255,255,0.06)",
        color: "#F2F5FC",
        borderRadius: 7,
        padding: "5px 9px",
        fontSize: 11.5,
        fontWeight: 500,
      });

      if (!open) {
        return h("button", {
          type: "button",
          title: "展开 Atelier Bleu 独立侧边栏（不挡对话）",
          onClick: () => setOpen(true),
          style: {
            position: "fixed",
            right: 0,
            top: "50%",
            transform: "translateY(-50%)",
            zIndex: 9990,
            width: 32,
            padding: "14px 4px",
            borderRadius: "10px 0 0 10px",
            border: "1px solid rgba(131, 166, 255, 0.48)",
            borderRight: "none",
            background: `linear-gradient(180deg, ${KLEIN}, ${KLEIN_BRIGHT})`,
            color: "#FFFFFF",
            fontSize: 12,
            fontWeight: 700,
            writingMode: "vertical-rl",
            letterSpacing: "0.14em",
            boxShadow: "-4px 6px 20px rgba(0, 47, 167, 0.42)",
            cursor: "pointer",
          },
        }, "AB 创作栏");
      }

      const mem = (data && data.memory) || { total_records: 0, by_account: {}, unique_used_bvs: 0, unused_dances_count: 0, recent: [] };
      const accounts = (data && data.accounts) || [];
      const personas = (data && data.personas) || [];
      const outputs = (data && data.outputs) || [];
      const jobs = (data && data.jobs) || [];

      return h("aside", {
        "data-atelier-sidebar": "1",
        style: {
          position: "fixed",
          right: 0,
          top: 0,
          bottom: 0,
          width: SIDEBAR_WIDTH,
          zIndex: 9995,
          background: "#0A101F",
          color: "#F2F5FC",
          borderLeft: "1px solid rgba(94, 139, 255, 0.34)",
          boxShadow: "-8px 0 28px rgba(0, 10, 38, 0.48)",
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          fontFamily: '"Inter", "PingFang SC", "Microsoft YaHei UI", sans-serif',
          fontSize: 12.5,
        },
      },
        // Header
        h("div", {
          style: {
            padding: "11px 14px",
            background: `linear-gradient(135deg, ${KLEIN}, #0F2357)`,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: "1px solid rgba(131,166,255,0.22)",
          },
        },
          h("div", null,
            h("div", { style: { fontWeight: 700, fontSize: 14, letterSpacing: "0.03em" } }, "Atelier Bleu · 侧边栏"),
            h("div", { style: { fontSize: 11, color: "rgba(242,245,252,0.78)" } }, "独立分栏 · 不遮挡对话区")
          ),
          h("div", { style: { display: "flex", gap: 6 } },
            h("button", { type: "button", onClick: () => { refresh(false); if (tab === "library") loadLibrary(libKind, libFolder); }, style: btn(false) }, loading ? "..." : "刷新"),
            h("button", { type: "button", onClick: () => setOpen(false), style: btn(false) }, "收起 ▸")
          )
        ),

        // Main Tabs
        h("div", {
          style: {
            display: "grid",
            gridTemplateColumns: "repeat(4, 1fr)",
            gap: 4,
            padding: "7px 10px",
            background: "#0F172A",
            borderBottom: "1px solid rgba(255,255,255,0.08)",
          },
        },
          [["work", "工作台"], ["accounts", "抖音/账号"], ["outputs", "成品/已发"], ["library", "资源库"]].map(([id, label]) =>
            h("button", {
              key: id,
              type: "button",
              onClick: () => setTab(id),
              style: {
                padding: "6px 4px",
                borderRadius: 7,
                border: "none",
                cursor: "pointer",
                fontSize: 12,
                fontWeight: tab === id ? 600 : 400,
                background: tab === id ? KLEIN_BRIGHT : "transparent",
                color: tab === id ? "#FFFFFF" : "#A1AFCB",
              },
            }, label)
          )
        ),

        error && h("div", { style: { padding: "7px 12px", background: "rgba(167,33,50,0.28)", color: "#FFB3BE", fontSize: 11.5 } }, error),
        toast && h("div", { style: { padding: "7px 12px", background: "rgba(8,114,77,0.34)", color: "#8EE8C5", fontSize: 11.5 } }, toast),

        // Media preview bar (when active)
        preview && h("div", { style: { background: "#000", borderBottom: "1px solid rgba(255,255,255,0.12)", position: "relative" } },
          preview.type === "video"
            ? h("video", { key: preview.src, src: preview.src, controls: true, autoPlay: true, muted: true, style: { width: "100%", maxHeight: 220, display: "block" } })
            : h("img", { src: preview.src, alt: preview.name, style: { width: "100%", maxHeight: 220, objectFit: "contain", display: "block", background: "#111" } }),
          h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", padding: "5px 10px", background: "#0F172A" } },
            h("span", { style: { fontSize: 11, color: "#CBD5E1", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 230 } }, preview.name),
            h("div", { style: { display: "flex", gap: 6 } },
              h("button", { type: "button", style: btn(true), onClick: () => sendToComposer("素材路径：" + preview.path, setToast, "append") }, "+加路径"),
              h("button", { type: "button", style: btn(false), onClick: () => setPreview(null) }, "关闭")
            )
          )
        ),

        // Scroll Body
        h("div", { style: { flex: 1, overflowY: "auto", padding: 12, display: "flex", flexDirection: "column", gap: 9 } },

          // ── TAB 1: WORKBENCH ──────────────────────────────────────────────
          tab === "work" && h(react.Fragment, null,
            h("div", { style: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 } },
              h("div", { style: { background: "#131C31", padding: 10, borderRadius: 10, border: "1px solid rgba(255,255,255,0.08)" } },
                h("div", { style: { fontSize: 11, color: "#9AA9C7" } }, "RunningHub 积分"),
                h("div", { style: { fontSize: 17, fontWeight: 700, marginTop: 2, color: "#83A6FF" } },
                  data && data.balance != null ? Number(data.balance).toLocaleString("zh-CN") : "—")
              ),
              h("div", { style: { background: "#131C31", padding: 10, borderRadius: 10, border: "1px solid rgba(255,255,255,0.08)" } },
                h("div", { style: { fontSize: 11, color: "#9AA9C7" } }, "历史产出 / 未用舞蹈"),
                h("div", { style: { fontSize: 17, fontWeight: 700, marginTop: 2 } }, `${mem.total_records ?? 0} / ${mem.unused_dances_count ?? 0}`)
              )
            ),

            h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", background: "#131C31", padding: "8px 11px", borderRadius: 9 } },
              h("span", { style: { fontSize: 12 } }, data && data.paused ? "状态：已急停" : "状态：正常运行"),
              h("div", { style: { display: "flex", gap: 6 } },
                h("button", { type: "button", disabled: busy, style: btn(false), onClick: () => runOp("memoryBackfill", {}, "记忆库已同步回填") }, "同步记忆"),
                h("button", {
                  type: "button",
                  disabled: busy,
                  onClick: () => runOp("pause", { paused: !(data && data.paused) }, (data && data.paused) ? "已恢复自动化" : "已触发全局急停"),
                  style: {
                    cursor: "pointer",
                    border: "none",
                    borderRadius: 7,
                    padding: "5px 9px",
                    fontSize: 11.5,
                    fontWeight: 600,
                    background: (data && data.paused) ? "#08724D" : "#A72132",
                    color: "#FFFFFF",
                  },
                }, (data && data.paused) ? "恢复运行" : "一键急停")
              )
            ),

            h("div", { style: { fontSize: 11, color: "#9AA9C7", marginTop: 2 } }, "高频 6 大工作流（点击填入对话，回车执行）"),
            WORKFLOW_BUTTONS.map((w) =>
              h("button", {
                key: w.badge,
                type: "button",
                onClick: () => sendToComposer(w.prompt, setToast, "replace"),
                style: {
                  textAlign: "left",
                  padding: "9px 11px",
                  borderRadius: 9,
                  border: "1px solid rgba(94,139,255,0.28)",
                  background: "rgba(31,87,255,0.10)",
                  color: "#E8EEFC",
                  cursor: "pointer",
                  display: "flex",
                  flexDirection: "column",
                  gap: 3,
                },
              },
                h("div", { style: { fontWeight: 600, fontSize: 12.5 } }, `${w.badge} · ${w.label}`),
                h("div", { style: { fontSize: 11, color: "#A1AFCB" } }, w.desc)
              )
            ),

            jobs.length > 0 && h("div", { style: { marginTop: 2 } },
              h("div", { style: { fontSize: 11, color: "#9AA9C7", marginBottom: 6 } }, "后台任务"),
              jobs.slice(0, 4).map((j) =>
                h("div", { key: j.id, style: { background: "#131C31", padding: 8, borderRadius: 8, marginBottom: 6 } },
                  h("div", { style: { display: "flex", justifyContent: "space-between" } },
                    h("strong", { style: { fontSize: 12 } }, j.title),
                    h("span", { style: { fontSize: 11, color: j.state === "running" ? "#F7C477" : "#6BD4AC" } }, j.state)
                  ),
                  j.state === "running" && h("button", {
                    type: "button",
                    style: Object.assign(btn(false), { marginTop: 6 }),
                    onClick: () => runOp("stopJob", { job_id: j.id }, "已中止任务"),
                  }, "停止")
                )
              )
            )
          ),

          // ── TAB 2: ACCOUNTS ───────────────────────────────────────────────
          tab === "accounts" && h(react.Fragment, null,
            h("div", { style: { display: "flex", gap: 6 } },
              h("input", {
                value: newName,
                onChange: (e) => setNewName(e.target.value),
                placeholder: "账号备注（如 主号抖音）",
                style: { flex: 1, background: "#131C31", border: "1px solid rgba(255,255,255,0.14)", color: "#FFF", borderRadius: 8, padding: "6px 8px", fontSize: 12 },
              }),
              h("select", {
                value: newPlat,
                onChange: (e) => setNewPlat(e.target.value),
                style: { background: "#131C31", border: "1px solid rgba(255,255,255,0.14)", color: "#FFF", borderRadius: 8, padding: "6px", fontSize: 12 },
              },
                h("option", { value: "douyin" }, "抖音"),
                h("option", { value: "kuaishou" }, "快手"),
                h("option", { value: "xiaohongshu" }, "小红书")
              ),
              h("button", {
                type: "button",
                disabled: busy || !newName.trim(),
                onClick: () => { const n = newName.trim(); setNewName(""); runOp("accountCreate", { name: n, platform: newPlat }, "账号已添加"); },
                style: btn(true),
              }, "+添加")
            ),

            h("div", { style: { fontSize: 11, color: "#9AA9C7" } }, "点击「弹出浏览器登录」会直接打开本机 Chrome/Edge 创作者中心二维码页，扫码后自动加密保存登录态。"),
            accounts.map((acc) =>
              h("div", { key: acc.id, style: { background: "#131C31", padding: 10, borderRadius: 10, border: "1px solid rgba(255,255,255,0.08)", display: "flex", flexDirection: "column", gap: 7 } },
                h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center" } },
                  h("div", null, h("strong", null, acc.name), " · ", h("span", { style: { color: "#9AA9C7" } }, PLATFORMS[acc.platform] || acc.platform)),
                  h("span", { style: { fontSize: 11, color: acc.state === "connected" ? "#6BD4AC" : "#F7C477" } }, STATES[acc.state] || acc.state)
                ),
                h("div", { style: { display: "flex", gap: 6, flexWrap: "wrap" } },
                  h("button", {
                    type: "button",
                    disabled: busy,
                    style: btn(true),
                    onClick: () => runOp("accountLogin", { account_id: acc.id }, "已弹出浏览器窗口，请扫码登录（登录后自动保存）"),
                  }, "弹出浏览器登录"),
                  h("button", { type: "button", disabled: busy, style: btn(false), onClick: () => runOp("accountStatus", { account_id: acc.id }, "已刷新状态") }, "查状态"),
                  acc.platform !== "xiaohongshu" && h("button", {
                    type: "button",
                    style: btn(false),
                    onClick: () => sendToComposer(`请同步账号「${acc.name}」(id=${acc.id}, platform=${acc.platform}) 的评论，随机选 3-5 条按人设起草回复给我确认。`, setToast, "replace"),
                  }, "随机审评论")
                ),
                personas.length > 0 && h("select", {
                  value: acc.persona_id || "",
                  onChange: (e) => runOp("accountBindPersona", { account_id: acc.id, persona_id: e.target.value || null }, "人设已绑定"),
                  style: { background: "#0B1120", border: "1px solid rgba(255,255,255,0.12)", color: "#D6E0F5", borderRadius: 7, padding: "5px 7px", fontSize: 12 },
                },
                  h("option", { value: "" }, "未绑定人设卡"),
                  personas.map((p) => h("option", { key: p.id, value: p.id }, "人设：" + p.persona_name))
                )
              )
            )
          ),

          // ── TAB 3: OUTPUTS & PUBLISHED ────────────────────────────────────
          tab === "outputs" && h(react.Fragment, null,
            h("div", { style: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 } },
              [["outputs", `成品库 (${outputs.length})`], ["published", `已发布库 (${pubData.total || 0})`]].map(([id, label]) =>
                h("button", {
                  key: id,
                  type: "button",
                  onClick: () => setOutSub(id),
                  style: {
                    padding: "6px 8px",
                    borderRadius: 8,
                    border: "1px solid rgba(131,166,255,0.28)",
                    cursor: "pointer",
                    fontSize: 12,
                    fontWeight: outSub === id ? 600 : 400,
                    background: outSub === id ? "rgba(31,87,255,0.28)" : "#131C31",
                    color: "#F2F5FC",
                  },
                }, label)
              )
            ),

            outSub === "outputs" && h(react.Fragment, null,
              outputs.length === 0 && h("div", { style: { color: "#9AA9C7", textAlign: "center", padding: 14 } }, "暂无本地成品视频"),
              outputs.map((item) =>
                h("div", { key: item.rel_path, style: { background: "#131C31", padding: 9, borderRadius: 9, display: "flex", flexDirection: "column", gap: 6 } },
                  h("div", { style: { fontWeight: 600, fontSize: 12, wordBreak: "break-all" } }, item.name),
                  h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 } },
                    h("span", { style: { fontSize: 11, color: "#9AA9C7" } }, `${item.size_mb} MB`),
                    h("div", { style: { display: "flex", gap: 5 } },
                      h("button", { type: "button", style: btn(false), onClick: () => setPreview({ type: "video", src: "/atelier-bleu/media?path=" + encodeURIComponent(item.rel_path), name: item.name, path: item.path }) }, "播放"),
                      h("button", { type: "button", style: btn(false), onClick: () => sendToComposer("成品路径：" + item.path, setToast, "append") }, "+加路径"),
                      h("button", { type: "button", style: btn(true), onClick: () => sendToComposer(`请把成品视频 ${item.path} 创建定时发布任务发到我的抖音号：先起草去AI味标题和标签，dry_run=true 校验给我确认后再发布。`, setToast, "replace") }, "去发布")
                    )
                  )
                )
              )
            ),

            outSub === "published" && h(react.Fragment, null,
              (!pubData.items || pubData.items.length === 0) && h("div", { style: { color: "#9AA9C7", textAlign: "center", padding: 14 } }, "暂无已发布/排期记录。在对话中发布或排期后会自动收录在这里。"),
              (pubData.items || []).map((item, idx) =>
                h("div", { key: item.id || idx, style: { background: "#131C31", padding: 9, borderRadius: 9, display: "flex", flexDirection: "column", gap: 5 } },
                  h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center" } },
                    h("strong", { style: { fontSize: 12 } }, item.title),
                    h("span", { style: { fontSize: 10.5, color: item.state === "published" ? "#6BD4AC" : "#F7C477" } }, `${(item.platforms || []).join("/")} · ${item.state}`)
                  ),
                  item.traffic_notes && h("div", { style: { fontSize: 11, color: "#9AA9C7" } }, item.traffic_notes),
                  item.path && h("div", { style: { display: "flex", gap: 5 } },
                    item.rel_path && h("button", { type: "button", style: btn(false), onClick: () => setPreview({ type: "video", src: "/atelier-bleu/media?scope=library&path=" + encodeURIComponent(item.rel_path), name: item.title, path: item.path }) }, "播放"),
                    h("button", { type: "button", style: btn(false), onClick: () => sendToComposer("已发视频路径：" + item.path, setToast, "append") }, "+加路径")
                  )
                )
              )
            )
          ),

          // ── TAB 4: RESOURCE LIBRARY ───────────────────────────────────────
          tab === "library" && h(react.Fragment, null,
            h("div", { style: { display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 4 } },
              [["anime", "二次元"], ["outfits", "穿搭"], ["dances", "舞蹈"], ["characters", "母版"], ["x_media", "推特/X"]].map(([id, label]) =>
                h("button", {
                  key: id,
                  type: "button",
                  onClick: () => { setLibKind(id); setLibFolder(""); },
                  style: {
                    padding: "5px 3px",
                    borderRadius: 7,
                    border: "1px solid rgba(131,166,255,0.24)",
                    cursor: "pointer",
                    fontSize: 11,
                    fontWeight: libKind === id ? 600 : 400,
                    background: libKind === id ? "rgba(31,87,255,0.32)" : "#131C31",
                    color: "#F2F5FC",
                  },
                }, label)
              )
            ),

            libKind === "x_media" && h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, background: "#131C31", padding: "6px 9px", borderRadius: 8 } },
              h("span", { style: { fontSize: 11, color: "#A1AFCB" } }, "推文链接免登录；抓博主/搜索需登录 X"),
              h("button", {
                type: "button",
                disabled: busy,
                style: btn(true),
                onClick: () => runOp("xLogin", {}, "已弹出 Chrome/Edge 窗口，请登录 X 账号（登录后自动保存）"),
              }, "登录 X")
            ),

            h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 } },
              h("select", {
                value: libFolder,
                onChange: (e) => setLibFolder(e.target.value),
                style: { flex: 1, background: "#131C31", border: "1px solid rgba(255,255,255,0.14)", color: "#F2F5FC", borderRadius: 7, padding: "5px 8px", fontSize: 12 },
              },
                h("option", { value: "" }, `全部分组（共 ${libData.total || 0} 项）`),
                (libData.folders || []).map((f) => h("option", { key: f, value: f }, f))
              ),
              h("span", { style: { fontSize: 11, color: "#9AA9C7" } }, "点+加路径直进对话")
            ),

            (!libData.items || libData.items.length === 0) && h("div", { style: { color: "#9AA9C7", textAlign: "center", padding: 14 } }, "该分类暂无素材"),

            libKind === "x_media"
              ? h("div", { style: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 } },
                  (libData.items || []).map((item) => {
                    const src = "/atelier-bleu/media?scope=library&path=" + encodeURIComponent(item.rel_path);
                    const isVid = item.media_type === "video";
                    return h("div", { key: item.rel_path, style: { background: "#131C31", borderRadius: 9, overflow: "hidden", border: "1px solid rgba(255,255,255,0.07)", display: "flex", flexDirection: "column" } },
                      isVid
                        ? h("div", {
                            onClick: () => setPreview({ type: "video", src, name: item.name, path: item.path }),
                            style: { width: "100%", height: 148, background: "#090E1B", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", cursor: "pointer", gap: 6, color: "#83A6FF" },
                          },
                            h("span", { style: { fontSize: 24 } }, "▶"),
                            h("span", { style: { fontSize: 11, color: "#CBD5E1" } }, `MP4 · ${item.size_mb} MB`)
                          )
                        : h("img", {
                            src,
                            loading: "lazy",
                            alt: item.name,
                            onClick: () => setPreview({ type: "image", src, name: item.name, path: item.path }),
                            style: { width: "100%", height: 148, objectFit: "cover", cursor: "pointer", background: "#090E1B" },
                          }),
                      h("div", { style: { padding: 6, display: "flex", flexDirection: "column", gap: 4 } },
                        h("div", { style: { fontSize: 10.5, color: "#CBD5E1", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, title: item.name }, item.name),
                        h("button", {
                          type: "button",
                          style: Object.assign(btn(true), { width: "100%", padding: "4px 6px", fontSize: 11 }),
                          onClick: () => sendToComposer((isVid ? "视频路径：" : "图片路径：") + item.path, setToast, "append"),
                        }, "+ 加路径到对话")
                      )
                    );
                  })
                )
              : libKind !== "dances"
              ? h("div", { style: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 } },
                  (libData.items || []).map((item) => {
                    const src = "/atelier-bleu/media?scope=library&path=" + encodeURIComponent(item.rel_path);
                    return h("div", { key: item.rel_path, style: { background: "#131C31", borderRadius: 9, overflow: "hidden", border: "1px solid rgba(255,255,255,0.07)", display: "flex", flexDirection: "column" } },
                      h("img", {
                        src,
                        loading: "lazy",
                        alt: item.name,
                        onClick: () => setPreview({ type: "image", src, name: item.name, path: item.path }),
                        style: { width: "100%", height: 148, objectFit: "cover", cursor: "pointer", background: "#090E1B" },
                      }),
                      h("div", { style: { padding: 6, display: "flex", flexDirection: "column", gap: 4 } },
                        h("div", { style: { fontSize: 10.5, color: "#CBD5E1", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, title: item.name }, item.name),
                        h("button", {
                          type: "button",
                          style: Object.assign(btn(true), { width: "100%", padding: "4px 6px", fontSize: 11 }),
                          onClick: () => sendToComposer("图片路径：" + item.path, setToast, "append"),
                        }, "+ 加路径到对话")
                      )
                    );
                  })
                )
              : (libData.items || []).map((item) => {
                  const src = "/atelier-bleu/media?scope=library&path=" + encodeURIComponent(item.rel_path);
                  return h("div", { key: item.rel_path, style: { background: "#131C31", padding: 8, borderRadius: 9, display: "flex", flexDirection: "column", gap: 5 } },
                    h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 } },
                      h("span", { style: { fontSize: 11.5, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }, title: item.name }, item.name),
                      h("span", { style: { fontSize: 10.5, padding: "1px 6px", borderRadius: 99, background: item.used ? "rgba(167,33,50,0.28)" : "rgba(8,114,77,0.34)", color: item.used ? "#FFB3BE" : "#8EE8C5", flexShrink: 0 } }, item.used ? "已用" : "未用")
                    ),
                    h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "center" } },
                      h("span", { style: { fontSize: 10.5, color: "#9AA9C7" } }, `${item.folder} · ${item.size_mb} MB`),
                      h("div", { style: { display: "flex", gap: 5 } },
                        h("button", { type: "button", style: btn(false), onClick: () => setPreview({ type: "video", src, name: item.name, path: item.path }) }, "播放"),
                        h("button", { type: "button", style: btn(true), onClick: () => sendToComposer("舞蹈视频路径：" + item.path, setToast, "append") }, "+ 加路径")
                      )
                    )
                  );
                })
          )
        )
      );
    }

    function apply(ctx) {
      ctx.slots.inject("shell.overlay", () =>
        ctx.slots.register(
          { name: "shell.overlay", id: "dsh-atelier-bleu-dock", order: 60 },
          () => h(AtelierBleuSidebar)
        )
      );
    }

    exports.name = name;
    exports.inject = inject;
    exports.apply = apply;
    return module.exports;
  },
});
