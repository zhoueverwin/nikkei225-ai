import { useState, type ReactNode } from "react";

/**
 * Universal collapse pill used by ThinkingPanel, InlineWidget, CitationFootnotes.
 * Plain button + React state — no <details>/<summary> quirks.
 *
 * The whole header is one button. Click anywhere on it to toggle.
 * Body conditionally rendered below. No browser-native disclosure marker.
 */
export default function Collapsible({
  header,
  children,
  defaultOpen = false,
  containerClass = "",
  buttonClass = "",
  bodyClass = "",
}: {
  header: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  containerClass?: string;
  buttonClass?: string;
  bodyClass?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={containerClass}>
      <button
        type="button"
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        aria-expanded={open}
        className={
          "block w-full text-left cursor-pointer select-none " +
          buttonClass
        }
      >
        <span className="flex items-center justify-between gap-2 w-full">
          <span className="flex items-center gap-1.5 min-w-0">{header}</span>
          <span
            className="flex-shrink-0 inline-block transition-transform"
            style={{ transform: open ? "rotate(90deg)" : "none" }}
          >
            ▸
          </span>
        </span>
      </button>
      {open && <div className={bodyClass}>{children}</div>}
    </div>
  );
}
