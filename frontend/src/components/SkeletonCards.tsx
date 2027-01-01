export function SkeletonCards() {
  return (
    <div className="space-y-4" aria-label="Loading matching labs">
      {[0, 1, 2].map((idx) => (
        <div
          key={idx}
          className="animate-pulse rounded-xl border border-[#E5E7EB] bg-white p-5"
        >
          <div className="flex items-start justify-between gap-4">
            <div className="space-y-2">
              <div className="h-4 w-48 rounded bg-[#E2E8F0]" />
              <div className="h-3 w-64 rounded bg-[#F1F5F9]" />
            </div>
            <div className="h-7 w-20 rounded-full bg-[#EFF6FF]" />
          </div>
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="h-7 rounded bg-[#F1F5F9]" />
            <div className="h-7 rounded bg-[#F1F5F9]" />
            <div className="h-7 rounded bg-[#F1F5F9]" />
          </div>
          <div className="mt-4 space-y-2">
            <div className="h-3 w-full rounded bg-[#F1F5F9]" />
            <div className="h-3 w-5/6 rounded bg-[#F1F5F9]" />
          </div>
        </div>
      ))}
    </div>
  );
}
