export type RegionFilter = "ALL" | "US" | "EU" | "IN";
export type FeedbackAction = "shortlist" | "copy_hook" | "not_relevant";
export type RejectReason =
  | "Wrong Subfield"
  | "Outdated Focus"
  | "Not Taking Students"
  | "Wrong Affiliation"
  | "Other";

export const REJECT_REASONS: RejectReason[] = [
  "Wrong Subfield",
  "Outdated Focus",
  "Not Taking Students",
  "Wrong Affiliation",
  "Other",
];

export interface PaperEvidence {
  paper_id: string;
  title: string;
  doi_url: string;
  pub_year: number;
  matched_keywords: string[];
}

export interface GrantRecord {
  grant_id: string;
  professor_id: string;
  agency: "NSF" | "NIH" | string;
  title: string;
  award_amount_usd: number | null;
  end_date: string;
  match_confidence: number;
}

export interface ProfessorCard {
  professor_id: string;
  name: string;
  institution: string;
  country_code: string;
  region: "US" | "EU" | "IN" | string;
  openalex_url: string;
  new_first_authors_24m: number;
  active_grant_runway_months: number | null;
  final_score: number;
  rrf_norm: number;
  grant_norm: number | null;
  velocity_norm: number;
  weights_used: Record<string, number>;
  grant_coverage_scope: "US_FEDERAL_CHECKED" | "OUT_OF_SCOPE" | string;
  active_grants: GrantRecord[];
  grant_badge: string;
  top_papers: PaperEvidence[];
  outreach_hook: string;
}

export interface MatchRequestPayload {
  query: string;
  region_filter: RegionFilter;
  min_pub_year: number | null;
  grant_only: boolean;
  top_k: number;
  session_id: string;
}

export interface MatchResponse {
  query_id: string;
  session_id: string;
  latency_ms: number;
  total_candidates: number;
  results: ProfessorCard[];
}

export interface BenchmarkStrategy {
  overall_error_rate: number;
  n_overall: number;
  easy_diff_ge_2_error_rate: number;
  n_easy_diff_ge_2: number;
  hard_diff_eq_1_error_rate: number;
  n_hard_diff_eq_1: number;
  p50_latency_ms: number;
  p95_latency_ms: number;
}

export interface HealthResponse {
  status: string;
  professors_count: number;
  papers_count: number;
  active_grants_count: number;
  embeddings_shape: number[] | null;
  encoder_loaded: boolean;
  etl_report: {
    generated_at?: string;
    total_professors?: number;
    total_papers?: number;
    valid_doi_pct?: number;
    total_active_grants?: number;
    professors_by_country?: Record<string, number>;
    professors_by_grant_scope?: Record<string, number>;
    active_grants_by_agency?: Record<string, number>;
  };
  eval_results: {
    dataset?: string;
    num_reviewers?: number;
    num_queries?: number;
    strategies?: Record<string, BenchmarkStrategy>;
  };
}

export interface ShortlistItem {
  professor_id: string;
  name: string;
  institution: string;
  country_code: string;
  region: string;
  openalex_url: string;
  final_score: number;
  grant_badge: string;
  top_paper_title: string;
  top_paper_doi: string;
  outreach_hook: string;
  saved_at: string;
}
