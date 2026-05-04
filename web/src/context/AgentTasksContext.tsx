import { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import { API } from "../utils";

export type AgentTaskType = "rapid" | "deep";
export type AgentTaskStatus = "running" | "completed" | "failed";

export type AgentTask = {
  runId: string;
  code: string;
  name: string;                // company name
  type: AgentTaskType;
  status: AgentTaskStatus;
  startedAt: number;           // epoch ms
  completedAt?: number;
  stage?: string;              // human-readable progress
  result?: { rating?: string; title?: string };
  error?: string;
};

type Toast = {
  id: string;
  kind: "success" | "error";
  title: string;
  body: string;
  code?: string;
  url?: string;
};

type Ctx = {
  tasks: AgentTask[];
  toasts: Toast[];
  runningCount: number;
  addTask: (t: Omit<AgentTask, "startedAt" | "status"> & { status?: AgentTaskStatus }) => void;
  dismissTask: (runId: string) => void;
  dismissToast: (id: string) => void;
  onNavigateStock?: (code: string) => void;
};

const AgentTasksCtx = createContext<Ctx | null>(null);

const STORAGE_KEY = "n225_agent_tasks_v1";
const MAX_TASKS = 50;
const KEEP_COMPLETED_MS = 60 * 60 * 1000; // 1 hour

function loadTasks(): AgentTask[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as AgentTask[];
    if (!Array.isArray(parsed)) return [];
    const now = Date.now();
    return parsed.filter(t => {
      if (t.status === "running") return true;
      return t.completedAt && (now - t.completedAt) < KEEP_COMPLETED_MS;
    });
  } catch {
    return [];
  }
}

function saveTasks(tasks: AgentTask[]) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks.slice(0, MAX_TASKS)));
  } catch {}
}

function statusUrl(code: string, type: AgentTaskType, runId: string): string {
  return type === "rapid"
    ? `${API}/api/agents/rapid-rating/${code}/status/${runId}`
    : `${API}/api/agents/deep-research/${code}/status/${runId}`;
}

function htmlUrl(code: string, type: AgentTaskType): string {
  return type === "rapid"
    ? `${API}/api/agents/report/${code}/html`
    : `${API}/api/agents/deep-research/${code}/html`;
}

export function AgentTasksProvider({
  children, onNavigateStock,
}: {
  children: React.ReactNode;
  onNavigateStock?: (code: string) => void;
}) {
  const [tasks, setTasks] = useState<AgentTask[]>(() => loadTasks());
  const [toasts, setToasts] = useState<Toast[]>([]);
  const tasksRef = useRef(tasks);
  tasksRef.current = tasks;

  // Persist on every change
  useEffect(() => { saveTasks(tasks); }, [tasks]);

  const addTask = useCallback<Ctx["addTask"]>((t) => {
    setTasks(prev => {
      const existing = prev.find(x => x.runId === t.runId);
      if (existing) return prev;
      const next: AgentTask = {
        ...t,
        status: t.status || "running",
        startedAt: Date.now(),
      };
      return [next, ...prev].slice(0, MAX_TASKS);
    });
  }, []);

  const dismissTask = useCallback((runId: string) => {
    setTasks(prev => prev.filter(t => t.runId !== runId));
  }, []);

  const pushToast = useCallback((toast: Omit<Toast, "id">) => {
    const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts(prev => [...prev, { ...toast, id }]);
    // Auto-dismiss after 12s
    setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 12000);
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts(prev => prev.filter(t => t.id !== id));
  }, []);

  // Global polling loop — checks status for all "running" tasks
  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      const running = tasksRef.current.filter(t => t.status === "running");
      if (running.length === 0) return;

      const updates = await Promise.all(running.map(async task => {
        try {
          const res = await fetch(statusUrl(task.code, task.type, task.runId));
          if (!res.ok) return null;
          const s = await res.json();
          if (s.status === "running") return null;
          return { task, serverStatus: s };
        } catch {
          return null;
        }
      }));

      if (stopped) return;

      for (const u of updates) {
        if (!u) continue;
        const { task, serverStatus } = u;
        const done = serverStatus.status === "complete" || serverStatus.status === "completed";
        const failed = serverStatus.status === "failed" || serverStatus.status === "error";

        setTasks(prev => prev.map(t => {
          if (t.runId !== task.runId) return t;
          return {
            ...t,
            status: failed ? "failed" : done ? "completed" : t.status,
            completedAt: Date.now(),
            result: serverStatus.result && typeof serverStatus.result === "object" ? serverStatus.result : undefined,
            error: failed ? (typeof serverStatus.result === "string" ? serverStatus.result : JSON.stringify(serverStatus.result || "詳細不明").slice(0, 200)) : undefined,
          };
        }));

        if (done) {
          pushToast({
            kind: "success",
            title: `${task.type === "rapid" ? "⚡ Rapid Rating" : "🔬 Deep Research"} 完了`,
            body: `${task.code} ${task.name}`,
            code: task.code,
            url: htmlUrl(task.code, task.type),
          });
        } else if (failed) {
          pushToast({
            kind: "error",
            title: `${task.type === "rapid" ? "⚡ Rapid Rating" : "🔬 Deep Research"} 失敗`,
            body: `${task.code} ${task.name} — 再試行してください`,
            code: task.code,
          });
        }
      }
    };

    const intervalId = setInterval(poll, 12000);
    // Run once immediately in case a task finished while the tab was backgrounded
    poll();
    return () => { stopped = true; clearInterval(intervalId); };
  }, [pushToast]);

  const runningCount = tasks.filter(t => t.status === "running").length;

  return (
    <AgentTasksCtx.Provider
      value={{ tasks, toasts, runningCount, addTask, dismissTask, dismissToast, onNavigateStock }}
    >
      {children}
    </AgentTasksCtx.Provider>
  );
}

export function useAgentTasks() {
  const ctx = useContext(AgentTasksCtx);
  if (!ctx) throw new Error("useAgentTasks must be inside <AgentTasksProvider>");
  return ctx;
}
