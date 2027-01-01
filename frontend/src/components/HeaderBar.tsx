import { Activity, Bookmark, Info } from "lucide-react";
import type { HealthResponse } from "../types";

interface HeaderBarProps {
  health: HealthResponse | null;
  shortlistCount: number;
  onOpenShortlist: () => void;
  onOpenTransparency: () => void;
}

export function HeaderBar({
  health,
  shortlistCount,
  onOpenShortlist,
  onOpenTransparency,
}: HeaderBarProps) {
  const profs = health ? health.professors_count.toLocaleString() : "4,958";
  const papers = health ? health.papers_count.toLocaleString() : "45,422";
  const grants = health ? health.active_grants_count.toLocaleString() : "896";

  return (
    <header className="sticky top-0 z-30 border-b border-[#E5E7EB] bg-[#FAFAFB]/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1040px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#1D4ED8] text-white shadow-xs">
              <Activity className="h-4 w-4" strokeWidth={2.3} />
            </span>
            <span className="font-display text-lg font-bold tracking-tight text-[#0F172A]">
              LabPulse
            </span>
          </div>
          <div className="hidden items-center gap-2 rounded-full border border-[#E5E7EB] bg-white px-3 py-1 font-mono text-[11px] text-[#475569] md:flex">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                health?.status === "ok" ? "bg-[#059669]" : "bg-[#94A3B8]"
              }`}
            />
            <span>{profs} Faculty</span>
            <span className="text-[#CBD5E1]">·</span>
            <span>{papers} Papers</span>
            <span className="text-[#CBD5E1]">·</span>
            <span>{grants} Active Grants</span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenShortlist}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A] transition hover:border-[#CBD5E1] hover:bg-[#F8FAFC]"
          >
            <Bookmark className="h-3.5 w-3.5 text-[#1D4ED8]" />
            <span>Shortlist</span>
            <span className="rounded-md bg-[#F1F5F9] px-1.5 py-0.5 font-mono text-[11px] font-medium text-[#334155]">
              {shortlistCount}
            </span>
          </button>

          <button
            type="button"
            onClick={onOpenTransparency}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#475569] transition hover:border-[#CBD5E1] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
          >
            <Info className="h-3.5 w-3.5" />
            <span>Transparency</span>
          </button>
        </div>
      </div>
    </header>
  );
}
