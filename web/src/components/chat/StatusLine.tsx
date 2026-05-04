/**
 * Shown while the assistant is mid-turn. Single line with an animated dot and
 * the server-emitted status text (e.g. "ニュース検索中…"). Fades out as soon
 * as the first text delta arrives.
 */
export default function StatusLine({ text }: { text: string }) {
  return (
    <div className="flex items-center gap-2 text-[11px] text-text-muted py-1.5">
      <span className="relative flex h-1.5 w-1.5">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
        <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-accent" />
      </span>
      <span className="font-mono tracking-tight">{text}</span>
    </div>
  );
}
