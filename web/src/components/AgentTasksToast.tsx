import { useAgentTasks } from "../context/AgentTasksContext";

export default function AgentTasksToast() {
  const { toasts, dismissToast, onNavigateStock } = useAgentTasks();
  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-4 right-4 z-[70] space-y-2 flex flex-col items-end pointer-events-none">
      {toasts.map(t => {
        const isSuccess = t.kind === "success";
        const borderClr = isSuccess ? "border-[#CC2222]" : "border-[#1A55C8]";
        const iconBg = isSuccess ? "bg-[#CC2222]" : "bg-[#1A55C8]";
        return (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-2 bg-white border-l-4 ${borderClr} border-t border-r border-b border-border shadow-xl rounded-sm px-3 py-2.5 w-[320px] max-w-[92vw] toast-enter`}
          >
            <span className={`flex items-center justify-center w-5 h-5 rounded-full text-white text-[11px] font-bold flex-shrink-0 ${iconBg}`}>
              {isSuccess ? "✓" : "!"}
            </span>
            <div className="flex-1 min-w-0">
              <div className="text-[11px] font-semibold text-text-primary">{t.title}</div>
              <div className="text-[11px] text-text-secondary truncate mt-0.5">{t.body}</div>
              <div className="flex items-center gap-2 mt-1.5">
                {t.code && (
                  <button
                    onClick={() => {
                      onNavigateStock?.(t.code!);
                      dismissToast(t.id);
                    }}
                    className={`text-[10px] px-2 py-0.5 rounded font-semibold text-white ${iconBg} hover:opacity-90`}
                  >
                    銘柄ページへ
                  </button>
                )}
                {t.url && isSuccess && (
                  <button
                    onClick={() => {
                      window.open(t.url, "_blank");
                      dismissToast(t.id);
                    }}
                    className="text-[10px] px-2 py-0.5 rounded border border-border text-text-secondary hover:bg-surface-hover"
                  >
                    レポートを開く
                  </button>
                )}
              </div>
            </div>
            <button
              onClick={() => dismissToast(t.id)}
              className="text-[12px] text-text-muted hover:text-text-primary flex-shrink-0"
              title="閉じる"
            >
              ✕
            </button>
          </div>
        );
      })}
    </div>
  );
}
