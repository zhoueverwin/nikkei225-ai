// Component below this comment was added inline to App.tsx to keep things together
export function SkeletonCard() {
  return (
    <div className="border border-border-light rounded-lg p-3 mb-2">
      <div className="flex items-center gap-2 mb-2">
        <div className="w-2 h-2 rounded-full bg-border-light animate-pulse" />
        <div className="w-10 h-3 bg-border-light rounded animate-pulse" />
        <div className="w-24 h-4 bg-border-light rounded animate-pulse" />
      </div>
      <div className="flex gap-5 mb-2">
        {[1, 2, 3].map((i) => (
          <div key={i}>
            <div className="w-8 h-2.5 bg-border-light rounded animate-pulse mb-1" />
            <div className="w-16 h-4 bg-border-light rounded animate-pulse" />
          </div>
        ))}
      </div>
      <div className="w-full h-3 bg-border-light rounded animate-pulse" />
    </div>
  );
}

export function SkeletonReport() {
  return (
    <div className="p-4 lg:p-6">
      <div className="w-32 h-3 bg-border-light rounded animate-pulse mb-4" />
      <div className="flex items-center gap-2 mb-4">
        <div className="w-3 h-3 rounded-full bg-border-light animate-pulse" />
        <div className="w-10 h-3 bg-border-light rounded animate-pulse" />
        <div className="w-32 h-5 bg-border-light rounded animate-pulse" />
      </div>
      <div className="flex gap-5 mb-4 pb-4 border-b border-border-light">
        {[1, 2, 3].map((i) => (
          <div key={i}>
            <div className="w-8 h-2.5 bg-border-light rounded animate-pulse mb-1" />
            <div className="w-20 h-5 bg-border-light rounded animate-pulse mb-1" />
            <div className="w-12 h-3 bg-border-light rounded animate-pulse" />
          </div>
        ))}
      </div>
      <div className="bg-surface rounded-lg p-4 mb-4">
        <div className="w-20 h-2.5 bg-border-light rounded animate-pulse mb-2" />
        <div className="w-full h-3 bg-border-light rounded animate-pulse mb-1" />
        <div className="w-3/4 h-3 bg-border-light rounded animate-pulse" />
      </div>
      {[1, 2, 3, 4, 5].map((i) => (
        <div key={i} className="flex justify-between py-2 border-b border-border-light">
          <div className="w-16 h-3 bg-border-light rounded animate-pulse" />
          <div className="w-20 h-3 bg-border-light rounded animate-pulse" />
          <div className="w-20 h-3 bg-border-light rounded animate-pulse" />
          <div className="w-12 h-3 bg-border-light rounded animate-pulse" />
        </div>
      ))}
    </div>
  );
}
