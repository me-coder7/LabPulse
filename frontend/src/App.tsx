import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { fetchHealth, fetchMatch, sendFeedback } from "./api";
import { FitCard } from "./components/FitCard";
import { HeaderBar } from "./components/HeaderBar";
import { SearchComposer } from "./components/SearchComposer";
import { ShortlistDrawer } from "./components/ShortlistDrawer";
import { SkeletonCards } from "./components/SkeletonCards";
import { TransparencyDrawer } from "./components/TransparencyDrawer";
import type {
  FeedbackAction,
  HealthResponse,
  MatchResponse,
  ProfessorCard,
  RegionFilter,
  RejectReason,
  ShortlistItem,
} from "./types";

const SHORTLIST_KEY = "labpulse_shortlist_v1";
const SESSION_KEY = "labpulse_session_id";

function getOrCreateSessionId(): string {
  const existing = sessionStorage.getItem(SESSION_KEY);
  if (existing) return existing;
  const fresh = crypto.randomUUID();
  sessionStorage.setItem(SESSION_KEY, fresh);
  return fresh;
}

function loadShortlist(): ShortlistItem[] {
  try {
    const raw = localStorage.getItem(SHORTLIST_KEY);
    return raw ? (JSON.parse(raw) as ShortlistItem[]) : [];
  } catch {
    return [];
  }
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [query, setQuery] = useState("");
  const [region, setRegion] = useState<RegionFilter>("ALL");
  const [minPubYear, setMinPubYear] = useState<number | null>(null);
  const [grantOnly, setGrantOnly] = useState(false);

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [matchResp, setMatchResp] = useState<MatchResponse | null>(null);

  const [shortlist, setShortlist] = useState<ShortlistItem[]>(loadShortlist);
  const [shortlistOpen, setShortlistOpen] = useState(false);
  const [transparencyOpen, setTransparencyOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((curr) => (curr === msg ? null : curr));
    }, 2400);
  }, []);

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => {
        // Keep graceful fallback metrics in header
      });
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(SHORTLIST_KEY, JSON.stringify(shortlist));
    } catch {
      // ignore storage quota errors
    }
  }, [shortlist]);

  const handleSearch = async (overrideQuery?: string) => {
    const target = (overrideQuery ?? query).trim();
    if (target.length < 3) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const resp = await fetchMatch({
        query: target,
        region_filter: region,
        min_pub_year: minPubYear,
        grant_only: grantOnly,
        top_k: 10,
        session_id: getOrCreateSessionId(),
      });
      setMatchResp(resp);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to fetch matching labs.");
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (
    professorId: string,
    rank: number,
    action: FeedbackAction,
    rejectReason?: RejectReason
  ) => {
    if (!matchResp?.query_id) return;
    try {
      await sendFeedback({
        query_id: matchResp.query_id,
        professor_id: professorId,
        rank_position: rank,
        action,
        reject_reason: rejectReason ?? null,
      });
    } catch {
      // Never disrupt user interaction if telemetry endpoint transiently fails
    }
  };

  const handleToggleShortlist = (card: ProfessorCard, rank: number) => {
    const exists = shortlist.some((item) => item.professor_id === card.professor_id);
    if (exists) {
      setShortlist((prev) => prev.filter((item) => item.professor_id !== card.professor_id));
      notify(`Removed ${card.name} from shortlist`);
      return;
    }
    const topPaper = card.top_papers[0];
    const entry: ShortlistItem = {
      professor_id: card.professor_id,
      name: card.name,
      institution: card.institution,
      country_code: card.country_code,
      region: card.region,
      openalex_url: card.openalex_url,
      final_score: card.final_score,
      grant_badge: card.grant_badge,
      top_paper_title: topPaper?.title ?? "",
      top_paper_doi: topPaper?.doi_url ?? "",
      outreach_hook: card.outreach_hook,
      saved_at: new Date().toISOString(),
    };
    setShortlist((prev) => [entry, ...prev]);
    notify(`Added ${card.name} to shortlist`);
    void handleFeedback(card.professor_id, rank, "shortlist");
  };

  const shortlistedIds = new Set(shortlist.map((i) => i.professor_id));

  return (
    <div className="min-h-screen bg-[#FAFAFB] text-[#0F172A]">
      <HeaderBar
        health={health}
        shortlistCount={shortlist.length}
        onOpenShortlist={() => setShortlistOpen(true)}
        onOpenTransparency={() => setTransparencyOpen(true)}
      />

      <main className="mx-auto max-w-[1040px] px-4 py-8 sm:px-6 sm:py-10">
        <SearchComposer
          query={query}
          region={region}
          minPubYear={minPubYear}
          grantOnly={grantOnly}
          loading={loading}
          onQueryChange={setQuery}
          onRegionChange={setRegion}
          onMinYearChange={setMinPubYear}
          onGrantOnlyChange={setGrantOnly}
          onSubmit={handleSearch}
        />

        <section className="mx-auto mt-7 max-w-[960px]">
          {errorMsg && (
            <div className="mb-4 flex items-center gap-2 rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {loading ? (
            <SkeletonCards />
          ) : matchResp ? (
            <>
              <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2 px-0.5 font-mono text-xs text-[#64748B]">
                <span>
                  Showing {matchResp.results.length} labs · {matchResp.latency_ms} ms · SPECTER2 +
                  BM25 RRF
                </span>
                <span>{matchResp.total_candidates} candidate PIs scored</span>
              </div>

              {matchResp.results.length === 0 ? (
                <div className="rounded-xl border border-[#E5E7EB] bg-white p-8 text-center">
                  <p className="font-display text-sm font-semibold text-[#0F172A]">
                    No labs matched the active filters
                  </p>
                  <p className="mt-1 text-xs text-[#64748B]">
                    Try widening Region, changing Paper Recency, or disabling Verified Grants Only.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  {matchResp.results.map((card, idx) => (
                    <FitCard
                      key={`${matchResp.query_id}-${card.professor_id}`}
                      card={card}
                      rank={idx + 1}
                      queryId={matchResp.query_id}
                      isShortlisted={shortlistedIds.has(card.professor_id)}
                      onToggleShortlist={handleToggleShortlist}
                      onFeedback={handleFeedback}
                      onNotify={notify}
                    />
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="rounded-xl border border-dashed border-[#E2E8F0] bg-white/60 p-8 text-center">
              <p className="text-sm font-medium text-[#334155]">
                Describe your research methods above or pick a sample profile to inspect Auditable Fit Cards.
              </p>
              <p className="mt-1 text-xs text-[#64748B]">
                Every card surfaces direct paper DOIs, NSF/NIH award IDs, and 24-month student author influx.
              </p>
            </div>
          )}
        </section>
      </main>

      <ShortlistDrawer
        open={shortlistOpen}
        items={shortlist}
        onClose={() => setShortlistOpen(false)}
        onRemove={(pid) => setShortlist((prev) => prev.filter((item) => item.professor_id !== pid))}
        onClearAll={() => setShortlist([])}
      />

      <TransparencyDrawer
        open={transparencyOpen}
        health={health}
        onClose={() => setTransparencyOpen(false)}
      />

      {toast && (
        <div className="fixed right-5 bottom-5 z-50 inline-flex items-center gap-2 rounded-lg border border-[#E5E7EB] bg-[#0F172A] px-3.5 py-2 text-xs font-medium text-white shadow-lg">
          <CheckCircle2 className="h-3.5 w-3.5 text-[#34D399]" />
          <span>{toast}</span>
        </div>
      )}
    </div>
  );
}
