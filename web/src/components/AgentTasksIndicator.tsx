import { useEffect, useRef, useState } from "react";
import { useAgentTasks } from "../context/AgentTasksContext";
import type { AgentTask } from "../context/AgentTasksContext";

function elapsedLabel(startedAt: number): string {
  const s = Math.floor((Date.now() - startedAt) / 1000);
  if (s < 60) return `${s}秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}分`;
  return `${Math.floor(m / 60)}時間${m % 60}分`;
}

function TaskIcon({ type, status }: { type: "rapid" | "deep"; status: AgentTask["status"] }) {
  if (status === "running") {
    return (
      <span className="relative inline-block w-3 h-3 flex-shrink-0">
        <span className="absolute inset-0 border border-accent/30 rounded-full" />
        <span className="absolute inset-0 border border-accent border-t-transparent rounded-full animate-spin" />
      </span>
    );
  }
  if (status === "completed") {
    return <span className="text-[10px] text-[#059669] flex-shrink-0">✓</span>;
  }
  return <span className="text-[10px] text-[#CC2222] flex-shrink-0">✗</span>;
}

export default function AgentTasksIndicator() {
  const { tasks, runningCount, dismissTask, onNavigateStock } = useAgentTasks();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Close panel when clicking outside
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  // Force re-render every 10s so the elapsed time ticks
  const [, setTick] = useState(0);
  useEffect(() => {
    if (runningCount === 0) return;
    const id = setInterval(() => setTick(t => t + 1), 10000);
    return () => clearInterval(id);
  }, [runningCount]);

  // Hide entirely if no tasks at all
  if (tasks.length === 0) return null;

  const running = tasks.filter(t => t.status === "running");
  const recent = tasks.filter(t => t.status !== "running").slice(0, 5);

  return (
    <div ref={ref} className="relative flex-shrink-0">
      <button
        onClick={() => setOpen(o => !o)}
        className={`flex items-center gap-1.5 px-2 py-1 rounded text-[11px] transition-colors ${
          runningCount > 0
            ? "bg-white/15 text-white hover:bg-white/25"
            : "bg-white/5 text-white/70 hover:bg-white/10"
        }`}
        title={runningCount > 0 ? `${runningCount}件のAI分析が実行中` : "AI分析履歴"}
        aria-label="AI分析タスク一覧"
      >
        {runningCount > 0 ? (
          <>
            <span className="relative w-2 h-2 flex-shrink-0">
              <span className="absolute inset-0 bg-[#CC2222] rounded-full animate-ping" />
              <span className="absolute inset-0 bg-[#CC2222] rounded-full" />
            </span>
            <span className="font-mono font-bold">{runningCount}</span>
            <span className="hidden sm:inline">実行中</span>
          </>
        ) : (
          <>
            <span className="opacity-70">🕐</span>
            <span className="hidden sm:inline font-mono">{tasks.length}</span>
          </>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-full mt-1 w-[340px] max-w-[92vw] bg-white border border-border shadow-xl rounded-sm overflow-hidden z-[60]">
          <div className="flex items-center justify-between px-3 py-2 bg-[#FAFAF8] border-b border-border-light">
            <div className="text-[11px] font-semibold text-text-primary">AI分析タスク</div>
            <div className="text-[10px] text-text-muted">
              実行中 <span className="text-[#CC2222] font-semibold font-mono">{running.length}</span> · 履歴 <span className="font-mono">{tasks.length - running.length}</span>
            </div>
          </div>

          {/* Running */}
          {running.length > 0 && (
            <div className="max-h-[260px] overflow-y-auto">
              {running.map(t => (
                <TaskRow
                  key={t.runId}
                  task={t}
                  onOpen={() => { setOpen(false); onNavigateStock?.(t.code); }}
                  onDismiss={() => dismissTask(t.runId)}
                />
              ))}
            </div>
          )}

          {/* Recent (completed / failed) */}
          {recent.length > 0 && (
            <>
              <div className="px-3 py-1 bg-[#FAFAF8] border-t border-b border-border-light text-[9px] text-text-muted uppercase tracking-wider">
                最近の結果
              </div>
              <div className="max-h-[200px] overflow-y-auto">
                {recent.map(t => (
                  <TaskRow
                    key={t.runId}
                    task={t}
                    onOpen={() => { setOpen(false); onNavigateStock?.(t.code); }}
                    onDismiss={() => dismissTask(t.runId)}
                  />
                ))}
              </div>
            </>
          )}

          <div className="px-3 py-1.5 bg-[#FAFAF8] border-t border-border-light text-[9px] text-text-muted">
            完了したタスクは1時間後に自動的に削除されます
          </div>
        </div>
      )}
    </div>
  );
}

function TaskRow({ task, onOpen, onDismiss }: { task: AgentTask; onOpen: () => void; onDismiss: () => void }) {
  const typeLabel = task.type === "rapid" ? "⚡ Rapid Rating" : "🔬 Deep Research";
  const stage = task.status === "running" ? (task.stage || (task.type === "rapid" ? "分析中..." : "リサーチ中...")) :
                task.status === "completed" ? (task.result?.rating ? `判定: ${task.result.rating}` : "完了") :
                task.error || "エラー";
  const elapsed = elapsedLabel(task.startedAt);

  return (
    <div className="flex items-start gap-2 px-3 py-2 hover:bg-surface-hover border-b border-border-light last:border-b-0">
      <TaskIcon type={task.type} status={task.status} />
      <button onClick={onOpen} className="flex-1 min-w-0 text-left">
        <div className="flex items-center gap-1.5 mb-0.5">
          <span className="text-[9px] text-text-muted font-medium flex-shrink-0">{typeLabel}</span>
          <span className="font-mono text-[10px] text-text-muted flex-shrink-0">{task.code}</span>
          <span className="text-[11px] font-medium text-text-primary truncate">{task.name}</span>
        </div>
        <div className="text-[10px] text-text-secondary truncate" title={stage}>
          {stage}
        </div>
        <div className="text-[9px] text-text-muted mt-0.5 font-mono">
          {task.status === "running" ? `経過 ${elapsed}` : new Date(task.completedAt || task.startedAt).toLocaleTimeString("ja-JP", { hour: "2-digit", minute: "2-digit" })}
        </div>
      </button>
      {task.status !== "running" && (
        <button
          onClick={onDismiss}
          className="text-[10px] text-text-muted hover:text-text-secondary flex-shrink-0 px-1"
          title="削除"
        >
          ✕
        </button>
      )}
    </div>
  );
}
