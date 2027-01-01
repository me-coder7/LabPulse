import { useEffect } from "react";
import { X } from "lucide-react";
import type { HealthResponse } from "../types";

interface TransparencyDrawerProps {
  open: boolean;
  health: HealthResponse | null;
  onClose: () => void;
}

const BENCH_LABELS: { key: string; label: string }[] = [
  { key: "bm25_only", label: "BM25 Only" },
  { key: "specter2_only", label: "SPECTER2 Only" },
  { key: "hybrid_rrf", label: "SPECTER2 + BM25 RRF (k=60)" },
];

export function TransparencyDrawer({ open, health, onClose }: TransparencyDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const etl = health?.etl_report;
  const countries = etl?.professors_by_country ?? {};
  const euTotal = Object.entries(countries)
    .filter(([code]) => code !== "US" && code !== "IN")
    .reduce((acc, [, v]) => acc + v, 0);
  const strategies = health?.eval_results?.strategies ?? {};

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0F172A]/30 p-4 backdrop-blur-[1px]">
      <div className="fixed inset-0" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-label="Data and Model Transparency"
        className="relative z-10 max-h-[88vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4 border-b border-[#F1F5F9] pb-4">
          <div>
            <h2 className="font-display text-lg font-bold text-[#0F172A]">
              Data &amp; Model Transparency
            </h2>
            <p className="mt-0.5 text-xs text-[#64748B]">
              Corpus coverage, ranking methodology, offline benchmark accuracy, and known limits.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close transparency dialog"
            className="rounded-lg p-1.5 text-[#64748B] hover:bg-[#F1F5F9] hover:text-[#0F172A]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-5 text-xs leading-relaxed text-[#334155]">
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-3">
              <div className="text-[11px] text-[#64748B]">Active Faculty</div>
              <div className="mt-1 font-mono text-base font-semibold text-[#0F172A]">
                {(etl?.total_professors ?? health?.professors_count ?? 4958).toLocaleString()}
              </div>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-3">
              <div className="text-[11px] text-[#64748B]">Indexed Papers</div>
              <div className="mt-1 font-mono text-base font-semibold text-[#0F172A]">
                {(etl?.total_papers ?? health?.papers_count ?? 45422).toLocaleString()}
              </div>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-3">
              <div className="text-[11px] text-[#64748B]">Active Grants</div>
              <div className="mt-1 font-mono text-base font-semibold text-[#059669]">
                {(etl?.total_active_grants ?? health?.active_grants_count ?? 896).toLocaleString()}
              </div>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-3">
              <div className="text-[11px] text-[#64748B]">Valid DOIs</div>
              <div className="mt-1 font-mono text-base font-semibold text-[#0F172A]">
                {etl?.valid_doi_pct ?? 100}%
              </div>
            </div>
          </section>

          <section>
            <h3 className="font-display text-sm font-semibold text-[#0F172A]">
              Scoring &amp; Geographic Scope
            </h3>
            <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[#475569]">
              <li>
                <strong className="text-[#0F172A]">US Faculty ({countries.US ?? 2959}):</strong>{" "}
                Scored via{" "}
                <span className="font-mono text-[#0F172A]">
                  0.55 · Method + 0.25 · GrantRunway + 0.20 · StudentInflux
                </span>{" "}
                against NSF Awards and NIH RePORTER v2 grants.
              </li>
              <li>
                <strong className="text-[#0F172A]">
                  Non-US Faculty (EU/UK/CH: {euTotal || 1199}, IN: {countries.IN ?? 800}):
                </strong>{" "}
                Federal grant APIs cover US-affiliated PIs only. International labs are marked{" "}
                <span className="font-mono">Outside NSF/NIH scope</span> and re-weighted across{" "}
                <span className="font-mono text-[#0F172A]">
                  0.73 · Method + 0.27 · StudentInflux
                </span>{" "}
                so they are never penalized to zero.
              </li>
              <li>
                <strong className="text-[#0F172A]">Disambiguation &amp; Authorship:</strong>{" "}
                PI-to-grant joins require fuzzy name + institution similarity &ge; 0.88. In
                theoretical CS groups with alphabetical author ordering, last-author influx may not
                reflect PI mentorship structure.
              </li>
            </ul>
          </section>

          {Object.keys(strategies).length > 0 && (
            <section>
              <h3 className="font-display text-sm font-semibold text-[#0F172A]">
                Offline Gold-Standard Benchmark (Pairwise Ordering Error — Lower is Better)
              </h3>
              <p className="mt-1 text-[11px] text-[#64748B]">
                Evaluated on{" "}
                <span className="font-mono">
                  {health?.eval_results?.dataset ?? "niharshah/goldstandard-reviewer-paper-match"}
                </span>{" "}
                (58 reviewers · 463 queries · 1,653 pairs).
              </p>
              <div className="mt-2 overflow-x-auto rounded-lg border border-[#E5E7EB]">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#E5E7EB] bg-[#FAFAFB] text-[11px] font-semibold text-[#475569]">
                    <tr>
                      <th className="px-3 py-2">Retriever</th>
                      <th className="px-3 py-2 text-right">Overall Error</th>
                      <th className="px-3 py-2 text-right">Easy (|diff|&ge;2)</th>
                      <th className="px-3 py-2 text-right">Hard (|diff|=1)</th>
                      <th className="px-3 py-2 text-right">p95 (ms)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F1F5F9] font-mono text-[11px]">
                    {BENCH_LABELS.filter(({ key }) => Boolean(strategies[key])).map(
                      ({ key, label }) => {
                        const row = strategies[key];
                        const isBest = key === "hybrid_rrf";
                        return (
                          <tr key={key} className={isBest ? "bg-[#EFF6FF]/60 font-semibold" : ""}>
                            <td className="px-3 py-2 font-sans text-xs text-[#0F172A]">{label}</td>
                            <td className="px-3 py-2 text-right">{row.overall_error_rate.toFixed(4)}</td>
                            <td className="px-3 py-2 text-right">
                              {row.easy_diff_ge_2_error_rate.toFixed(4)}
                            </td>
                            <td className="px-3 py-2 text-right">
                              {row.hard_diff_eq_1_error_rate.toFixed(4)}
                            </td>
                            <td className="px-3 py-2 text-right">{row.p95_latency_ms}</td>
                          </tr>
                        );
                      }
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
