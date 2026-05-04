import { useRef } from "react";

/**
 * Chat composer. Enter = newline (desktop convention), ⌘/Ctrl+Enter = send.
 * Auto-grows up to 6 lines, then scrolls internally.
 */
export default function MessageInput({
  value,
  onChange,
  onSend,
  disabled,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  disabled?: boolean;
  placeholder?: string;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      if (!disabled && value.trim()) onSend();
    }
  };
  return (
    <div className="py-2 border-t border-border">
      <div className="flex gap-2 items-end">
        <textarea
          ref={ref}
          value={value}
          onChange={e => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder ?? (disabled ? "AI回答中..." : "質問を入力... (⌘+Enter で送信、Enter で改行)")}
          disabled={disabled}
          rows={1}
          onInput={e => {
            const t = e.currentTarget;
            t.style.height = "auto";
            t.style.height = Math.min(t.scrollHeight, 144) + "px";
          }}
          aria-label="AIアナリストへの質問"
          className="flex-1 px-3 py-2 text-xs bg-bg border border-border focus:outline-none focus:border-accent disabled:opacity-50 resize-none leading-relaxed"
          style={{ minHeight: 36 }}
        />
        <button
          onClick={onSend}
          disabled={disabled || !value.trim()}
          className="px-4 py-2 bg-accent text-white text-xs font-medium hover:bg-accent/90 disabled:opacity-50 flex-shrink-0"
        >
          送信
        </button>
      </div>
      <div className="text-[9px] text-text-muted mt-1 font-mono">
        ⌘+Enter で送信 / Enter で改行
      </div>
    </div>
  );
}
