import { useState } from "react";
import {
  Bookmark,
  Check,
  Copy,
  ExternalLink,
  FileText,
  Mail,
  ShieldCheck,
  ThumbsDown,
} from "lucide-react";
import { REJECT_REASONS, type FeedbackAction, type ProfessorCard, type RejectReason } from "../types";

interface FitCardProps {
  card: ProfessorCard;
  rank: number;
  queryId: string;
  isShortlisted: boolean;
  onToggleShortlist: (card: ProfessorCard, rank: number) => void;
  onFeedback: (
    professorId: string,
    rank: number,
    action: FeedbackAction,
    rejectReason?: RejectReason
  ) => Promise<void>;
  onNotify: (msg: string) => void;
}

function formatEndDate(iso: string): string {
  if (!iso) return "";
  const parts = iso.split("-");
  if (parts.length < 2) return iso;
  const year = Number(parts[0]);
  const monthIdx = Number(parts[1]) - 1;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  if (!Number.isFinite(year) || monthIdx < 0 || monthIdx > 11) return iso;
  return `${months[monthIdx]} ${year}`;
}

export function FitCard({
  card,
  rank,
  queryId,
  isShortlisted,
  onToggleShortlist,
  onFeedback,
  onNotify,
}: FitCardProps) {
  const [showHook, setShowHook] = useState(false);
  const [hookLogged, setHookLogged] = useState(false);
  const [copiedHook, setCopiedHook] = useState(false);
  const [showRejectPicker, setShowRejectPicker] = useState(false);
  const [recordedReject, setRecordedReject] = useState<RejectReason | null>(null);

  const isOutOfScope = card.grant_coverage_scope === "OUT_OF_SCOPE";
  const fitPct = Math.round(card.final_score * 100);
  const methodPct = Math.round(card.rrf_norm * 100);
  const grantPct = card.grant_norm !== null ? Math.round(card.grant_norm * 100) : 0;
  const velocityPct = Math.round(card.velocity_norm * 100);

  const handleOpenHook = async () => {
    setShowHook((prev) => !prev);
    if (!hookLogged) {
      setHookLogged(true);
      await onFeedback(card.professor_id, rank, "copy_hook");
    }
  };

  const handleCopyHook = async () => {
    try {
      await navigator.clipboard.writeText(card.outreach_hook);
      setCopiedHook(true);
      onNotify("Outreach hook copied to clipboard");
      setTimeout(() => setCopiedHook(false), 1800);
    } catch {
      onNotify("Could not copy automatically — select text to copy");
    }
  };

  const handleReject = async (reason: RejectReason) => {
    setRecordedReject(reason);
    setShowRejectPicker(false);
    await onFeedback(card.professor_id, rank, "not_relevant", reason);
    onNotify(`Feedback recorded (${reason})`);
  };

  return (
    <article
      key={`${queryId}-${card.professor_id}`}
      className="rounded-xl border border-[#E5E7EB] bg-white p-5 transition duration-150 hover:border-[#CBD5E1] hover:shadow-[0_4px_14px_rgba(15,23,42,0.05)]"
    >
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-2 py-0.5 font-mono text-xs font-semibold text-[#475569]">
              #{rank}
            </span>
            <a
              href={card.openalex_url}
              target="_blank"
              rel="noreferrer"
              className="group inline-flex items-center gap-1.5 font-display text-lg font-bold text-[#0F172A] transition hover:text-[#1D4ED8]"
            >
              <span>{card.name}</span>
              <ExternalLink className="h-3.5 w-3.5 text-[#94A3B8] transition group-hover:text-[#1D4ED8]" />
            </a>
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[#475569]">
            <span className="font-medium text-[#334155]">{card.institution}</span>
            <span className="text-[#CBD5E1]">·</span>
            <span className="inline-flex items-center rounded border border-[#E5E7EB] bg-[#FAFAFB] px-1.5 py-0.5 font-mono text-[11px] text-[#475569]">
              {card.country_code} · {card.region}
            </span>
          </div>
        </div>

        <div className="inline-flex items-center rounded-full border border-[#DBEAFE] bg-[#EFF6FF] px-3 py-1 font-mono text-xs font-semibold tabular-nums text-[#1D4ED8]">
          {fitPct}% fit
        </div>
      </div>

      {/* 3 Side-by-Side Micro-Bars */}
      <div className="mt-4 grid grid-cols-1 gap-3.5 rounded-lg border border-[#F1F5F9] bg-[#FAFAFB] p-3 sm:grid-cols-3">
        <div>
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-medium text-[#475569]">Method Fit</span>
            <span className="font-mono font-medium tabular-nums text-[#0F172A]">
              {methodPct}%
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E2E8F0]">
            <div
              className="h-full rounded-full bg-[#1D4ED8] transition-all"
              style={{ width: `${Math.max(4, methodPct)}%` }}
            />
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-medium text-[#475569]">Grant Runway</span>
            {isOutOfScope ? (
              <span className="font-mono text-[11px] text-[#64748B]">Out of NSF/NIH scope</span>
            ) : (
              <span className="font-mono font-medium tabular-nums text-[#059669]">
                {(card.active_grant_runway_months ?? 0).toFixed(1)} mo
              </span>
            )}
          </div>
          {isOutOfScope ? (
            <p className="mt-1.5 text-[11px] text-[#64748B]">
              Re-weighted across method &amp; influx
            </p>
          ) : (
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E2E8F0]">
              <div
                className="h-full rounded-full bg-[#059669] transition-all"
                style={{ width: `${grantPct}%` }}
              />
            </div>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-medium text-[#475569]">24m Student Influx</span>
            <span className="font-mono font-medium tabular-nums text-[#0F172A]">
              {card.new_first_authors_24m} new 1st-authors
            </span>
          </div>
          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#E2E8F0]">
            <div
              className="h-full rounded-full bg-[#0F172A] transition-all"
              style={{ width: `${velocityPct}%` }}
            />
          </div>
        </div>
      </div>

      {/* Grant Proof Strip */}
      <div className="mt-3.5 flex flex-wrap items-center gap-2">
        {card.active_grants.length > 0 ? (
          <>
            {card.active_grants.slice(0, 3).map((g) => (
              <span
                key={g.grant_id}
                title={g.title}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#A7F3D0] bg-[#ECFDF5] px-2.5 py-1 font-mono text-[11px] font-medium text-[#065F46]"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-[#059669]" />
                <span>
                  {g.agency} {g.grant_id} · Ends {formatEndDate(g.end_date)}
                </span>
              </span>
            ))}
            {card.active_grants.length > 3 && (
              <span className="font-mono text-[11px] text-[#059669]">
                +{card.active_grants.length - 3} more
              </span>
            )}
          </>
        ) : isOutOfScope ? (
          <span className="inline-flex items-center rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1 text-[11px] font-medium text-[#64748B]">
            Outside NSF/NIH scope — verify lab page
          </span>
        ) : (
          <span className="inline-flex items-center rounded-md border border-[#E5E7EB] bg-[#FAFAFB] px-2.5 py-1 text-[11px] text-[#64748B]">
            No active NSF/NIH grant matched in current window
          </span>
        )}
      </div>

      {/* Overlapping Evidence Papers */}
      <div className="mt-4">
        <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
          <FileText className="h-3.5 w-3.5" />
          <span>Overlapping Evidence Papers</span>
        </div>
        <ul className="space-y-2">
          {card.top_papers.map((paper) => (
            <li
              key={paper.paper_id}
              className="flex flex-col gap-1 rounded-lg border border-[#F1F5F9] bg-[#FAFAFB]/70 px-3 py-2 sm:flex-row sm:items-center sm:justify-between sm:gap-3"
            >
              <div className="min-w-0 flex-1 text-xs leading-snug">
                <span className="mr-2 inline-block rounded bg-[#E2E8F0]/70 px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#334155]">
                  {paper.pub_year}
                </span>
                <a
                  href={paper.doi_url || card.openalex_url}
                  target="_blank"
                  rel="noreferrer"
                  className="font-medium text-[#0F172A] underline decoration-[#CBD5E1] underline-offset-2 transition hover:text-[#1D4ED8] hover:decoration-[#1D4ED8]"
                >
                  {paper.title}
                </a>
              </div>
              {paper.matched_keywords.length > 0 && (
                <div className="flex shrink-0 flex-wrap gap-1">
                  {paper.matched_keywords.map((kw) => (
                    <span
                      key={kw}
                      className="rounded bg-[#EFF6FF] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#1D4ED8]"
                    >
                      {kw}
                    </span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>

      {/* Action Footer */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#F1F5F9] pt-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => onToggleShortlist(card, rank)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              isShortlisted
                ? "border-[#1D4ED8] bg-[#EFF6FF] text-[#1D4ED8]"
                : "border-[#E5E7EB] bg-white text-[#334155] hover:border-[#CBD5E1] hover:bg-[#F8FAFC]"
            }`}
          >
            <Bookmark className={`h-3.5 w-3.5 ${isShortlisted ? "fill-[#1D4ED8]" : ""}`} />
            <span>{isShortlisted ? "Shortlisted" : "Shortlist"}</span>
          </button>

          <button
            type="button"
            onClick={handleOpenHook}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
              showHook
                ? "border-[#CBD5E1] bg-[#F8FAFC] text-[#0F172A]"
                : "border-[#E5E7EB] bg-white text-[#334155] hover:border-[#CBD5E1] hover:bg-[#F8FAFC]"
            }`}
          >
            <Mail className="h-3.5 w-3.5 text-[#475569]" />
            <span>Outreach Hook</span>
          </button>
        </div>

        <div className="flex items-center">
          {recordedReject ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-1 text-[11px] font-medium text-[#475569]">
              <Check className="h-3 w-3 text-[#059669]" />
              <span>Feedback recorded · {recordedReject}</span>
            </span>
          ) : (
            <button
              type="button"
              onClick={() => setShowRejectPicker((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-transparent px-2.5 py-1.5 text-xs font-medium text-[#64748B] transition hover:border-[#E5E7EB] hover:bg-[#FAFAFB] hover:text-[#0F172A]"
            >
              <ThumbsDown className="h-3.5 w-3.5" />
              <span>Not Relevant</span>
            </button>
          )}
        </div>
      </div>

      {/* Inline Outreach Hook Panel */}
      {showHook && (
        <div className="mt-3 rounded-lg border border-[#DBEAFE] bg-[#F8FAFC] p-3">
          <div className="flex items-start justify-between gap-3">
            <p className="text-xs leading-relaxed text-[#0F172A]">{card.outreach_hook}</p>
            <button
              type="button"
              onClick={handleCopyHook}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#CBD5E1] bg-white px-2.5 py-1 text-[11px] font-medium text-[#0F172A] transition hover:border-[#1D4ED8] hover:text-[#1D4ED8]"
            >
              {copiedHook ? (
                <>
                  <Check className="h-3 w-3 text-[#059669]" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  <span>Copy</span>
                </>
              )}
            </button>
          </div>
        </div>
      )}

      {/* Inline Not-Relevant Reason Pills */}
      {showRejectPicker && !recordedReject && (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-[#FAFAFB] p-2.5">
          <span className="mr-1 text-[11px] font-medium text-[#475569]">Why not relevant?</span>
          {REJECT_REASONS.map((reason) => (
            <button
              key={reason}
              type="button"
              onClick={() => handleReject(reason)}
              className="rounded-full border border-[#E5E7EB] bg-white px-2.5 py-1 text-[11px] font-medium text-[#334155] transition hover:border-[#0F172A] hover:text-[#0F172A]"
            >
              {reason}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
