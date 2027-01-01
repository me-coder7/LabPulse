import { Loader2, Search, ShieldCheck } from "lucide-react";
import type { RegionFilter } from "../types";

export interface SampleProfile {
  label: string;
  query: string;
}

export const SAMPLE_PROFILES: SampleProfile[] = [
  {
    label: "Protein Diffusion & SE(3)",
    query:
      "Equivariant diffusion models and SE(3) flow matching for de novo protein backbone generation.",
  },
  {
    label: "LLM Alignment & Rewards",
    query:
      "Large language model post-training alignment, verifiable reward modeling, and speculative decoding.",
  },
  {
    label: "Sim-to-Real Robotics",
    query:
      "Sim-to-real reinforcement learning and visuomotor policy learning for dexterous robotic manipulation.",
  },
];

const REGIONS: { label: string; value: RegionFilter }[] = [
  { label: "All", value: "ALL" },
  { label: "US", value: "US" },
  { label: "EU", value: "EU" },
  { label: "India", value: "IN" },
];

const RECENCY_OPTIONS: { label: string; value: number | null }[] = [
  { label: "2024–Present", value: null },
  { label: "2025+", value: 2025 },
  { label: "2026+", value: 2026 },
];

interface SearchComposerProps {
  query: string;
  region: RegionFilter;
  minPubYear: number | null;
  grantOnly: boolean;
  loading: boolean;
  onQueryChange: (val: string) => void;
  onRegionChange: (val: RegionFilter) => void;
  onMinYearChange: (val: number | null) => void;
  onGrantOnlyChange: (val: boolean) => void;
  onSubmit: (overrideQuery?: string) => void;
}

export function SearchComposer({
  query,
  region,
  minPubYear,
  grantOnly,
  loading,
  onQueryChange,
  onRegionChange,
  onMinYearChange,
  onGrantOnlyChange,
  onSubmit,
}: SearchComposerProps) {
  const canSubmit = query.trim().length >= 3 && !loading;

  return (
    <section className="mx-auto max-w-[960px]">
      <div className="mb-5 text-center">
        <h1 className="font-display text-2xl font-bold tracking-tight text-[#0F172A] sm:text-3xl">
          Method-level lab discovery, backed by DOIs and grant runway
        </h1>
        <p className="mt-1.5 text-sm text-[#475569]">
          Match your exact methodology against 4,958 active CS/AI faculty across US, Europe, and India.
        </p>
      </div>

      <div className="rounded-xl border border-[#E5E7EB] bg-white p-4 shadow-[0_1px_3px_rgba(15,23,42,0.04)] sm:p-5">
        <label htmlFor="research-query" className="sr-only">
          Research abstract or target methods
        </label>
        <textarea
          id="research-query"
          rows={3}
          maxLength={2000}
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && canSubmit) {
              e.preventDefault();
              onSubmit();
            }
          }}
          placeholder="Paste your research abstract, project summary, or specific methods (e.g., verifiable reward modeling, equivariant flow matching, sim-to-real RL)..."
          className="w-full resize-y rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] px-3.5 py-2.5 text-sm leading-relaxed text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#1D4ED8] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#1D4ED8]/15"
        />

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11px] font-medium text-[#64748B]">Try sample:</span>
            {SAMPLE_PROFILES.map((sample) => (
              <button
                key={sample.label}
                type="button"
                disabled={loading}
                onClick={() => {
                  onQueryChange(sample.query);
                  onSubmit(sample.query);
                }}
                className="rounded-full border border-[#E5E7EB] bg-[#FAFAFB] px-2.5 py-1 text-[11px] font-medium text-[#334155] transition hover:border-[#1D4ED8]/40 hover:bg-[#EFF6FF] hover:text-[#1D4ED8] disabled:opacity-50"
              >
                {sample.label}
              </button>
            ))}
          </div>
          <span className="font-mono text-[11px] text-[#94A3B8]">
            {query.length}/2000 · Ctrl+Enter
          </span>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[#F1F5F9] pt-3.5">
          <div className="flex flex-wrap items-center gap-3">
            {/* Segmented Region Control */}
            <div
              role="group"
              aria-label="Region filter"
              className="inline-flex rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-0.5"
            >
              {REGIONS.map((item) => {
                const active = region === item.value;
                return (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => onRegionChange(item.value)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                      active
                        ? "bg-white text-[#0F172A] shadow-2xs"
                        : "text-[#64748B] hover:text-[#0F172A]"
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>

            {/* Paper Recency Dropdown */}
            <select
              aria-label="Paper recency"
              value={minPubYear === null ? "all" : String(minPubYear)}
              onChange={(e) =>
                onMinYearChange(e.target.value === "all" ? null : Number(e.target.value))
              }
              className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#334155] focus:border-[#1D4ED8] focus:outline-none"
            >
              {RECENCY_OPTIONS.map((opt) => (
                <option key={opt.label} value={opt.value === null ? "all" : String(opt.value)}>
                  {opt.label}
                </option>
              ))}
            </select>

            {/* Verified Grants Only Toggle Switch */}
            <button
              type="button"
              role="switch"
              aria-checked={grantOnly}
              onClick={() => onGrantOnlyChange(!grantOnly)}
              className="inline-flex items-center gap-2 rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-xs font-medium text-[#334155] transition hover:border-[#CBD5E1]"
            >
              <span
                className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full transition-colors ${
                  grantOnly ? "bg-[#059669]" : "bg-[#CBD5E1]"
                }`}
              >
                <span
                  className={`inline-block h-3 w-3 transform rounded-full bg-white transition-transform ${
                    grantOnly ? "translate-x-3.5" : "translate-x-0.5"
                  }`}
                />
              </span>
              <ShieldCheck
                className={`h-3.5 w-3.5 ${grantOnly ? "text-[#059669]" : "text-[#64748B]"}`}
              />
              <span>Verified Grants Only</span>
            </button>
          </div>

          <button
            type="button"
            disabled={!canSubmit}
            onClick={() => onSubmit()}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-[#1D4ED8] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#1E40AF] disabled:cursor-not-allowed disabled:bg-[#93C5FD]"
          >
            {loading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Search className="h-3.5 w-3.5" />
            )}
            <span>{loading ? "Matching Labs..." : "Find Matching Labs"}</span>
          </button>
        </div>
      </div>
    </section>
  );
}
