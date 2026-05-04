import { useState, useEffect, useCallback, useRef } from "react";
import { useAgentTasks } from "../context/AgentTasksContext";
import { apiClient, ApiError } from "../utils";

const API = "";

// Module-level dedupe: a given run_id may only auto-open exactly one tab per
// page session, no matter how many pollers (regenerate + resumePoll + remounts)
// observe its completion.
const _openedRuns = new Set<string>();
function openReportOnce(runId: string, url: string) {
  if (_openedRuns.has(runId)) return;
  _openedRuns.add(runId);
  window.open(url, "_blank");
}

type ReportType = "rapid" | "deep";

type AgentStatus = {
  hasRapid: boolean;
  hasDeep: boolean;
  rapidRating: string | null; // "POSITIVE" | "NEGATIVE"
  rapidPeriod: string;
  deepTitle: string;
};

export default function AgentReport({ code, name }: { code: string; name?: string }) {
  const agentTasks = useAgentTasks();
  const [status, setStatus] = useState<AgentStatus>({
    hasRapid: false, hasDeep: false, rapidRating: null, rapidPeriod: "", deepTitle: "",
  });
  const [genTypes, setGenTypes] = useState<Set<ReportType>>(new Set());
  const [genStages, setGenStages] = useState<Record<ReportType, string>>({ rapid: "", deep: "" });

  const displayName = name || code;

  // Track active pollers by run_id so we can (a) cancel them on unmount, and
  // (b) refuse to start a duplicate poller for the same run. This prevents the
  // "many tabs open at once" bug caused by stale pollers leaking across
  // unmounts + a remount spawning a fresh resumePoll for the same run.
  const activePolls = useRef<Map<string, ReturnType<typeof setInterval>>>(new Map());
  useEffect(() => {
    return () => {
      for (const id of activePolls.current.values()) clearInterval(id);
      activePolls.current.clear();
    };
  }, []);

  // Check existing reports + resume any in-progress runs.
  // Fetches run in parallel and each updates state independently so the card
  // renders immediately; per-row content flips to 閲覧 when its own check resolves.
  useEffect(() => {
    let cancelled = false;

    // Rapid-rating existence check (returns JSON with has_rapid_rating + memo)
    fetch(`${API}/api/agents/report/${code}`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(agentData => {
        if (cancelled || !agentData?.has_rapid_rating || !agentData.rapid_rating) return;
        const m = agentData.rapid_rating.executive_summary?.match(/Rating:\s*(POSITIVE|NEGATIVE)/i);
        setStatus(prev => ({
          ...prev,
          hasRapid: true,
          rapidRating: m ? m[1].toUpperCase() : null,
          rapidPeriod: agentData.rapid_rating.fiscal_period || "",
        }));
      });

    // Deep-research existence check (GET endpoint — HEAD returns 404 on FastAPI)
    fetch(`${API}/api/agents/deep-research/${code}/exists`)
      .then(r => r.ok ? r.json() : null)
      .catch(() => null)
      .then(deepCheck => {
        if (cancelled || !deepCheck?.exists) return;
        setStatus(prev => ({ ...prev, hasDeep: true, deepTitle: deepCheck.title || "" }));
      });

    // Check for in-progress runs — resume polling if found + register globally
    fetch(`${API}/api/agents/runs/${code}/active`)
      .then(r => r.ok ? r.json() : [])
      .catch(() => [])
      .then((runs: { run_id: string; run_type: string }[]) => {
        if (cancelled || !Array.isArray(runs)) return;
        for (const run of runs) {
          const type: ReportType = run.run_type === "rapid_rating" ? "rapid" : "deep";
          agentTasks.addTask({ runId: run.run_id, code, name: displayName, type });
          resumePoll(type, run.run_id);
        }
      });
    return () => { cancelled = true; };
  }, [code]);

  const startGen = (type: ReportType) => setGenTypes(prev => new Set(prev).add(type));
  const stopGen = (type: ReportType) => setGenTypes(prev => { const n = new Set(prev); n.delete(type); return n; });
  const setStage = (type: ReportType, stage: string) => setGenStages(prev => ({ ...prev, [type]: stage }));

  // Resume polling for an in-progress run (e.g. after page reload)
  const resumePoll = useCallback((type: ReportType, runId: string) => {
    // Dedupe — if a poller for this runId is already active, don't start a second one
    if (activePolls.current.has(runId)) return;

    startGen(type);
    setStage(type, type === "rapid" ? "生成中（再接続）..." : "リサーチ中（再接続）...");

    const statusUrl = type === "rapid"
      ? `${API}/api/agents/rapid-rating/${code}/status/${runId}`
      : `${API}/api/agents/deep-research/${code}/status/${runId}`;
    const htmlUrl = type === "rapid"
      ? `${API}/api/agents/report/${code}/html`
      : `${API}/api/agents/deep-research/${code}/html`;
    const interval = type === "rapid" ? 10000 : 15000;

    const poll = setInterval(async () => {
      try {
        const s = await fetch(statusUrl).then(r => r.json());
        if (s.status !== "running") {
          clearInterval(poll);
          activePolls.current.delete(runId);
          stopGen(type);
          if (s.status === "failed") {
            const errMsg = typeof s.result === "string" ? s.result : JSON.stringify(s.result ?? "").slice(0, 200);
            alert(`${type === "rapid" ? "Rapid Rating" : "Deep Research"}の生成に失敗しました:\n\n${errMsg || "詳細不明"}`);
            return;
          }
          if (type === "rapid") {
            setStatus(prev => ({ ...prev, hasRapid: true, rapidRating: s.result?.rating || null }));
          } else {
            setStatus(prev => ({ ...prev, hasDeep: true, deepTitle: s.result?.title || "" }));
          }
          openReportOnce(runId, htmlUrl);
        }
      } catch {
        clearInterval(poll);
        activePolls.current.delete(runId);
        stopGen(type);
      }
    }, interval);
    activePolls.current.set(runId, poll);
  }, [code]);

  // Purchase: check cache first, only generate if nothing exists
  const purchase = useCallback(async (type: ReportType) => {
    if (genTypes.has(type)) return; // only block if THIS type is already running

    const htmlUrl = type === "rapid"
      ? `${API}/api/agents/report/${code}/html`
      : `${API}/api/agents/deep-research/${code}/html`;

    // Check if report already exists — uses GET on a JSON existence endpoint,
    // NOT HEAD on the HTML endpoint (FastAPI GET routes return 404 for HEAD).
    const existsUrl = type === "rapid"
      ? `${API}/api/agents/report/${code}`
      : `${API}/api/agents/deep-research/${code}/exists`;
    const checkJson = await fetch(existsUrl).then(r => r.ok ? r.json() : null).catch(() => null);
    const exists = type === "rapid"
      ? !!checkJson?.has_rapid_rating
      : !!checkJson?.exists;

    if (exists) {
      startGen(type);
      setStage(type, "決済処理中...");
      await new Promise(r => setTimeout(r, 600));
      stopGen(type);
      if (type === "rapid") {
        setStatus(prev => ({ ...prev, hasRapid: true }));
      } else {
        setStatus(prev => ({ ...prev, hasDeep: true }));
      }
      window.open(htmlUrl, "_blank");
      return;
    }

    // No cache — run full generation
    await regenerate(type);
  }, [code, genTypes]);

  // Regenerate: always runs fresh LLM pipeline
  const regenerate = useCallback(async (type: ReportType) => {
    if (genTypes.has(type)) return; // only block if THIS type is already running
    startGen(type);

    setStage(type, "決済処理中...");
    await new Promise(r => setTimeout(r, 600));

    const endpoint = type === "rapid"
      ? `${API}/api/agents/rapid-rating/${code}/generate`
      : `${API}/api/agents/deep-research/${code}/generate`;
    const statusEndpoint = type === "rapid"
      ? (rid: string) => `${API}/api/agents/rapid-rating/${code}/status/${rid}`
      : (rid: string) => `${API}/api/agents/deep-research/${code}/status/${rid}`;
    const htmlUrl = type === "rapid"
      ? `${API}/api/agents/report/${code}/html`
      : `${API}/api/agents/deep-research/${code}/html`;

    setStage(type, type === "rapid" ? "財務データを分析中..." : "リサーチを開始中...");

    let run_id: string;
    try {
      // apiClient auto-opens LoginModal on 401 / PaywallModal on 402 / toast on 429.
      const resp = await apiClient<{ run_id: string }>(endpoint, { method: "POST" });
      run_id = resp.run_id;
    } catch (e) {
      stopGen(type);
      if (e instanceof ApiError && e.status !== 401 && e.status !== 402 && e.status !== 429) {
        alert("レポート生成の開始に失敗しました。時間をおいて再度お試しください。");
      }
      return;
    }
    try {

      // Register in global task tracker — survives navigation + page refresh
      agentTasks.addTask({ runId: run_id, code, name: displayName, type });

      const stages = type === "rapid"
        ? ["財務データを分析中...", "事業環境を評価中...", "総合判定を導出中..."]
        : ["マクロ分析中...", "セクション執筆中...", "レポート編集中...", "最終チェック中..."];
      let idx = 0;
      const startedAt = Date.now();

      const interval = type === "rapid" ? 15000 : 20000;

      // Dedupe — if somehow a poller for this run_id already exists, bail
      if (activePolls.current.has(run_id)) return;

      const poll = setInterval(async () => {
        // Advance through the stage labels; once we reach the last one, start
        // showing an elapsed-time suffix so the user knows the process is still
        // alive rather than frozen. Deep Research can legitimately take 2-5 min.
        if (idx < stages.length - 1) {
          idx += 1;
          setStage(type, stages[idx]);
        } else {
          const elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
          const mm = Math.floor(elapsedSec / 60);
          const ss = elapsedSec % 60;
          const label = type === "rapid"
            ? `総合判定を導出中... (${mm}:${ss.toString().padStart(2, "0")} 経過)`
            : `最終チェック中... (${mm}:${ss.toString().padStart(2, "0")} 経過)`;
          setStage(type, label);
        }
        try {
          const s = await fetch(statusEndpoint(run_id)).then(r => r.json());
          if (s.status !== "running") {
            clearInterval(poll);
            activePolls.current.delete(run_id);
            stopGen(type);
            if (s.status === "failed") {
              const errMsg = typeof s.result === "string" ? s.result : JSON.stringify(s.result ?? "").slice(0, 200);
              alert(`${type === "rapid" ? "Rapid Rating" : "Deep Research"}の生成に失敗しました:\n\n${errMsg || "詳細不明 — 再試行してください"}`);
              return;
            }
            if (type === "rapid") {
              setStatus(prev => ({ ...prev, hasRapid: true, rapidRating: s.result?.rating || null }));
            } else {
              setStatus(prev => ({ ...prev, hasDeep: true, deepTitle: s.result?.title || "" }));
            }
            openReportOnce(run_id, htmlUrl);
          }
        } catch {
          clearInterval(poll);
          activePolls.current.delete(run_id);
          stopGen(type);
        }
      }, interval);
      activePolls.current.set(run_id, poll);
    } catch {
      stopGen(type);
    }
  }, [code, genTypes, agentTasks, displayName]);

  // Render immediately — existence checks update state as they resolve (~200ms each),
  // rather than blocking the whole card on a sequential network round-trip.
  const isPos = status.rapidRating === "POSITIVE";

  function InlineSpinner({ type }: { type: ReportType }) {
    if (!genTypes.has(type)) return null;
    return (
      <div className="flex items-center gap-2 px-2 py-1 bg-accent/5 rounded">
        <div className="relative w-3 h-3 flex-shrink-0">
          <div className="absolute inset-0 border-2 border-accent/30 rounded-full" />
          <div className="absolute inset-0 border-2 border-accent border-t-transparent rounded-full animate-spin" />
        </div>
        <span className="text-[10px] text-accent">{genStages[type]}</span>
      </div>
    );
  }

  return (
    <div className="bg-surface border border-border-light rounded-lg mb-3 overflow-hidden">
      <div className="px-3 py-2 border-b border-border-light">
        <span className="text-[10px] text-accent font-medium uppercase tracking-wider">AI研究レポート</span>
      </div>

      <div className="divide-y divide-white/[0.04]">
        {/* Rapid Rating row */}
        <div className="flex items-center justify-between px-3 py-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-[13px]">⚡</span>
            <div className="min-w-0">
              <div className="text-[11px] font-medium text-text-primary">Rapid Rating</div>
              <div className="text-[9px] text-text-muted">決算データ自動分析・総合判定（約2分）</div>
            </div>
            {status.hasRapid && status.rapidRating && (
              <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-bold ${
                isPos ? "bg-green-400/15 text-green-400" : "bg-red-400/15 text-red-400"
              }`}>
                <span className={`w-1.5 h-1.5 rounded-full ${isPos ? "bg-green-400" : "bg-red-400"}`} />
                {status.rapidRating}
              </span>
            )}
            {status.hasRapid && status.rapidPeriod && (
              <span className="text-[9px] text-text-muted font-mono">{status.rapidPeriod}</span>
            )}
          </div>
          <div className="flex items-center gap-1.5 flex-shrink-0">
            {genTypes.has("rapid") ? (
              <InlineSpinner type="rapid" />
            ) : status.hasRapid ? (
              <>
                <button
                  onClick={() => window.open(`${API}/api/agents/report/${code}/html`, "_blank")}
                  className="text-[10px] px-2.5 py-1 rounded bg-accent text-white font-medium hover:bg-accent/90 transition-colors"
                >
                  閲覧
                </button>
                <button
                  onClick={() => regenerate("rapid")}
                  className="text-[9px] px-1.5 py-1 rounded border border-white/10 text-text-muted hover:text-text-primary transition-colors"
                  title="再生成"
                >
                  ↻
                </button>
              </>
            ) : (
              <button
                onClick={() => purchase("rapid")}
                className="text-[10px] px-3 py-1 rounded bg-accent text-white font-medium hover:bg-accent/90 transition-colors"
              >
                生成する
              </button>
            )}
          </div>
        </div>

        {/* Deep Research row */}
        <div className="flex items-center justify-between px-3 py-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-[13px]">🔬</span>
            <div className="min-w-0">
              <div className="text-[11px] font-medium text-text-primary">Deep Research</div>
              <div className="text-[9px] text-text-muted">多角的な調査分析・詳細レポート（約5〜8分）</div>
            </div>
            {status.hasDeep && status.deepTitle && (
              <span className="text-[9px] text-text-muted truncate max-w-[120px]">{status.deepTitle}</span>
            )}
          </div>
          <div className="flex items-center gap-1.5 flex-shrink-0">
            {genTypes.has("deep") ? (
              <InlineSpinner type="deep" />
            ) : status.hasDeep ? (
              <>
                <button
                  onClick={() => window.open(`${API}/api/agents/deep-research/${code}/html`, "_blank")}
                  className="text-[10px] px-2.5 py-1 rounded bg-accent text-white font-medium hover:bg-accent/90 transition-colors"
                >
                  閲覧
                </button>
                <button
                  onClick={() => regenerate("deep")}
                  className="text-[9px] px-1.5 py-1 rounded border border-white/10 text-text-muted hover:text-text-primary transition-colors"
                  title="再生成"
                >
                  ↻
                </button>
              </>
            ) : (
              <button
                onClick={() => purchase("deep")}
                className="text-[10px] px-3 py-1 rounded bg-accent text-white font-medium hover:bg-accent/90 transition-colors"
              >
                生成する
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="px-3 py-1.5 text-[8px] text-text-muted border-t border-white/[0.04] leading-relaxed">
        ※ 本分析は情報提供を目的としたものであり、特定銘柄の売買を推奨するものではありません。投資判断はご自身の責任で行ってください。
      </div>
    </div>
  );
}
