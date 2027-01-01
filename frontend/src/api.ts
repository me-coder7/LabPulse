import type {
  FeedbackAction,
  HealthResponse,
  MatchRequestPayload,
  MatchResponse,
  RejectReason,
  ShortlistItem,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      // keep status message
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function fetchMatch(payload: MatchRequestPayload): Promise<MatchResponse> {
  return requestJson<MatchResponse>("/api/match", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function sendFeedback(payload: {
  query_id: string;
  professor_id: string;
  rank_position: number;
  action: FeedbackAction;
  reject_reason?: RejectReason | null;
}): Promise<{ status: string; event_id: string }> {
  return requestJson<{ status: string; event_id: string }>("/api/feedback", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function formatShortlistCsv(items: ShortlistItem[]): string {
  const escape = (val: string) => `"${val.replace(/"/g, '""')}"`;
  const header = ["Name", "Institution", "Country", "Match %", "Grant Status", "Top Paper", "DOI", "OpenAlex"];
  const rows = items.map((item) => [
    escape(item.name),
    escape(item.institution),
    escape(item.country_code),
    `${(item.final_score * 100).toFixed(1)}%`,
    escape(item.grant_badge),
    escape(item.top_paper_title),
    escape(item.top_paper_doi),
    escape(item.openalex_url),
  ]);
  return [header.join(","), ...rows.map((r) => r.join(","))].join("\n");
}

export function formatShortlistMarkdown(items: ShortlistItem[]): string {
  const lines = [
    "# LabPulse Shortlisted Faculty",
    "",
    "| Professor | Institution | Match | Funding / Scope | Top Evidence Paper |",
    "| :--- | :--- | ---: | :--- | :--- |",
  ];
  for (const item of items) {
    const profLink = `[${item.name}](${item.openalex_url})`;
    const paperLink = item.top_paper_doi
      ? `[${item.top_paper_title}](${item.top_paper_doi})`
      : item.top_paper_title || "—";
    lines.push(
      `| ${profLink} | ${item.institution} (${item.country_code}) | ${(item.final_score * 100).toFixed(1)}% | ${item.grant_badge} | ${paperLink} |`
    );
  }
  return lines.join("\n") + "\n";
}
