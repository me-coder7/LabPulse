import { useEffect } from "react";
import { Download, ExternalLink, Trash2, X } from "lucide-react";
import { formatShortlistCsv, formatShortlistMarkdown } from "../api";
import type { ShortlistItem } from "../types";

interface ShortlistDrawerProps {
  open: boolean;
  items: ShortlistItem[];
  onClose: () => void;
  onRemove: (professorId: string) => void;
  onClearAll: () => void;
}

function downloadTextFile(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function ShortlistDrawer({
  open,
  items,
  onClose,
  onRemove,
  onClearAll,
}: ShortlistDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#0F172A]/25 backdrop-blur-[1px]">
      <div className="fixed inset-0" onClick={onClose} aria-hidden="true" />
      <aside
        role="dialog"
        aria-label="Shortlisted Labs"
        className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-[#E5E7EB] bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-[#E5E7EB] px-5 py-4">
          <div>
            <h2 className="font-display text-base font-bold text-[#0F172A]">
              Shortlisted Labs ({items.length})
            </h2>
            <p className="text-xs text-[#64748B]">Saved in this browser for export.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close shortlist drawer"
            className="rounded-lg p-1.5 text-[#64748B] hover:bg-[#F1F5F9] hover:text-[#0F172A]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-5">
          {items.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[#CBD5E1] bg-[#FAFAFB] p-6 text-center">
              <p className="text-sm font-medium text-[#334155]">No labs shortlisted yet</p>
              <p className="mt-1 text-xs text-[#64748B]">
                Click Shortlist on any Fit Card to collect target faculty and export CSV or Markdown.
              </p>
            </div>
          ) : (
            items.map((item) => (
              <div
                key={item.professor_id}
                className="rounded-xl border border-[#E5E7EB] bg-[#FAFAFB] p-3.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <a
                      href={item.openalex_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-display text-sm font-bold text-[#0F172A] hover:text-[#1D4ED8]"
                    >
                      <span>{item.name}</span>
                      <ExternalLink className="h-3 w-3 text-[#94A3B8]" />
                    </a>
                    <p className="text-xs text-[#475569]">
                      {item.institution} · <span className="font-mono">{item.country_code}</span>
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="rounded-full bg-[#EFF6FF] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#1D4ED8]">
                      {Math.round(item.final_score * 100)}%
                    </span>
                    <button
                      type="button"
                      onClick={() => onRemove(item.professor_id)}
                      aria-label={`Remove ${item.name}`}
                      className="rounded p-1 text-[#94A3B8] hover:bg-white hover:text-[#DC2626]"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                <p className="mt-2 font-mono text-[11px] text-[#475569]">{item.grant_badge}</p>
                {item.top_paper_title && (
                  <a
                    href={item.top_paper_doi || item.openalex_url}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-1.5 block truncate text-xs text-[#1D4ED8] hover:underline"
                  >
                    {item.top_paper_title}
                  </a>
                )}
              </div>
            ))
          )}
        </div>

        {items.length > 0 && (
          <div className="border-t border-[#E5E7EB] bg-[#FAFAFB] px-5 py-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    downloadTextFile("labpulse_shortlist.csv", formatShortlistCsv(items), "text/csv")
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:border-[#CBD5E1]"
                >
                  <Download className="h-3.5 w-3.5 text-[#1D4ED8]" />
                  <span>Export CSV</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    downloadTextFile(
                      "labpulse_shortlist.md",
                      formatShortlistMarkdown(items),
                      "text/markdown"
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:border-[#CBD5E1]"
                >
                  <Download className="h-3.5 w-3.5 text-[#1D4ED8]" />
                  <span>Export Markdown</span>
                </button>
              </div>
              <button
                type="button"
                onClick={onClearAll}
                className="text-xs font-medium text-[#64748B] hover:text-[#DC2626]"
              >
                Clear all
              </button>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
