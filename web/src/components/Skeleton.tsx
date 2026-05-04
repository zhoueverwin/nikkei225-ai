export function SkeletonCard() {
  return (
    <div className="py-3 border-b border-border-light">
      <div className="flex items-center gap-2 mb-2">
        <div className="w-10 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
        <div className="w-24 h-4 bg-[#EEEEEA] rounded-sm animate-pulse" />
      </div>
      <div className="flex gap-5 mb-2">
        {[1, 2, 3].map(i => (
          <div key={i}>
            <div className="w-8 h-2.5 bg-[#EEEEEA] rounded-sm animate-pulse mb-1" />
            <div className="w-16 h-4 bg-[#EEEEEA] rounded-sm animate-pulse" />
          </div>
        ))}
      </div>
      <div className="w-full h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
    </div>
  );
}

export function SkeletonReport() {
  return (
    <div className="max-w-4xl mx-auto px-4 py-6">
      <div className="w-32 h-3 bg-[#EEEEEA] rounded-sm animate-pulse mb-4" />
      <div className="flex items-center gap-2 mb-4">
        <div className="w-10 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
        <div className="w-32 h-5 bg-[#EEEEEA] rounded-sm animate-pulse" />
      </div>
      <div className="flex gap-5 mb-4 pb-4 border-b border-border-light">
        {[1, 2, 3].map(i => (
          <div key={i}>
            <div className="w-8 h-2.5 bg-[#EEEEEA] rounded-sm animate-pulse mb-1" />
            <div className="w-20 h-5 bg-[#EEEEEA] rounded-sm animate-pulse mb-1" />
            <div className="w-12 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
          </div>
        ))}
      </div>
      {[1, 2, 3, 4, 5].map(i => (
        <div key={i} className="flex justify-between py-2 border-b border-border-light">
          <div className="w-16 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
          <div className="w-20 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
          <div className="w-20 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
          <div className="w-12 h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
        </div>
      ))}
    </div>
  );
}
