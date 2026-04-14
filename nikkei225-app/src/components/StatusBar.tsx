export function StatusBar() {
  return (
    <div className="h-6 bg-surface border-t border-border flex items-center px-4 text-[10px] text-text-muted font-mono gap-4">
      <span>Data synced 2 min ago</span>
      <span className="text-border">│</span>
      <span>Claude API: <span className="text-positive">●</span> Connected</span>
      <span className="text-border">│</span>
      <span>EDINET: <span className="text-positive">●</span></span>
      <span className="flex-1" />
      <span>Est. cost: ~$0.43</span>
      <span className="text-border">│</span>
      <span>v0.1.0</span>
    </div>
  );
}
