"""Minimalist editorial Streamlit UI for LabPulse Auditable Fit Cards."""

from __future__ import annotations

from pathlib import Path
import sys
import uuid

import streamlit as st

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.download_artifacts import ensure_artifacts
from src.api.main import FeedbackRequest, LabPulseEngine, MatchRequest
from src.api.telemetry import VALID_REJECT_REASONS

SAMPLE_QUERIES: dict[str, str] = {
    "Protein Diffusion & SE(3)": "Equivariant diffusion models and SE(3) flow matching for de novo protein backbone generation.",
    "LLM Alignment & Rewards": "Large language model post-training alignment, verifiable reward modeling, and speculative decoding.",
    "Sim-to-Real Robotics": "Sim-to-real reinforcement learning and visuomotor policy learning for dexterous robotic manipulation.",
}
REGION_OPTIONS: dict[str, str] = {"All Regions": "ALL", "United States": "US", "Europe": "EU", "India": "IN"}
YEAR_OPTIONS: dict[str, int | None] = {"2024–Present (All 36m)": None, "2025+": 2025, "2026+": 2026}

st.set_page_config(page_title="LabPulse — Active Lab & Method Matcher", layout="wide")


@st.cache_resource(show_spinner="Loading SPECTER2 encoder, 45K-paper embeddings, and BM25 index...")
def load_engine() -> LabPulseEngine:
    """Download artifacts if configured, then warm up LabPulseEngine once."""
    ensure_artifacts(build_bm25=True)
    return LabPulseEngine()


def _init_state() -> None:
    defaults = {
        "session_id": str(uuid.uuid4()),
        "query_text": "",
        "match_response": None,
        "feedback_sent": {},
        "open_hooks": set(),
        "open_rejects": set(),
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _render_fit_card(engine: LabPulseEngine, card: dict, rank: int, query_id: str) -> None:
    pid = card["professor_id"]
    with st.container(border=True):
        c_left, c_right = st.columns([4, 1])
        with c_left:
            st.markdown(
                f"### #{rank} · [{card['name']}]({card['openalex_url']})  \n"
                f"**{card['institution']}** · `{card['country_code']}` · `{card['region']}`"
            )
        with c_right:
            st.metric("Match Score", f"{card['final_score'] * 100:.1f}%")

        if card["grant_coverage_scope"] == "OUT_OF_SCOPE":
            st.info(f"ℹ️ {card['grant_badge']}")
        elif card["active_grants"]:
            badges = " · ".join(f"**{g['agency']}** `{g['grant_id']}` (Ends {g['end_date']})" for g in card["active_grants"][:3])
            st.success(f"Verified Federal Runway: {badges}")
        else:
            st.caption("No active NSF/NIH grant matched in current window.")

        m1, m2, m3 = st.columns(3)
        with m1:
            st.caption(f"Method Fit (`{card['rrf_norm']:.2f}`)")
            st.progress(min(1.0, max(0.0, float(card["rrf_norm"]))))
        with m2:
            if card["grant_norm"] is None:
                st.caption("Grant Runway (Re-weighted 0.73 / 0.27)")
                st.progress(0.0)
            else:
                runway = card["active_grant_runway_months"] or 0.0
                st.caption(f"Grant Runway (`{runway:.1f}` mo · `{card['grant_norm']:.2f}`)")
                st.progress(min(1.0, max(0.0, float(card["grant_norm"]))))
        with m3:
            st.caption(f"24m Student Influx (`{card['new_first_authors_24m']}` new 1st-authors)")
            st.progress(min(1.0, max(0.0, float(card["velocity_norm"]))))

        st.markdown("**Overlapping Recent Papers**")
        for paper in card.get("top_papers", []):
            kws = " ".join(f"`{k}`" for k in paper.get("matched_keywords", []))
            doi = paper.get("doi_url") or card["openalex_url"]
            st.markdown(f"- [{paper['title']}]({doi}) ({paper['pub_year']}) {kws}")

        fb_key = f"{query_id}:{pid}"
        b1, b2, b3, b4 = st.columns([1, 1.3, 1.2, 2.5])
        if b1.button("Shortlist", key=f"sl_{fb_key}"):
            engine.record_feedback(FeedbackRequest(query_id=query_id, professor_id=pid, rank_position=rank, action="shortlist"))
            st.session_state.feedback_sent[fb_key] = "Shortlisted"
        if b2.button("Copy Outreach Hook", key=f"hk_{fb_key}"):
            if fb_key not in st.session_state.open_hooks:
                engine.record_feedback(FeedbackRequest(query_id=query_id, professor_id=pid, rank_position=rank, action="copy_hook"))
            st.session_state.open_hooks.add(fb_key)
            st.session_state.feedback_sent[fb_key] = "Outreach hook logged"
        if b3.button("Not Relevant", key=f"nr_{fb_key}"):
            st.session_state.open_rejects.add(fb_key)
        if fb_key in st.session_state.feedback_sent:
            b4.caption(f"Recorded: **{st.session_state.feedback_sent[fb_key]}**")

        if fb_key in st.session_state.open_hooks:
            st.code(card["outreach_hook"], language=None)
        if fb_key in st.session_state.open_rejects:
            rc1, rc2 = st.columns([3, 1])
            reason = rc1.selectbox("Reason", VALID_REJECT_REASONS, key=f"rs_{fb_key}", label_visibility="collapsed")
            if rc2.button("Submit", key=f"sub_{fb_key}"):
                engine.record_feedback(FeedbackRequest(
                    query_id=query_id, professor_id=pid, rank_position=rank, action="not_relevant", reject_reason=reason,
                ))
                st.session_state.feedback_sent[fb_key] = f"Not Relevant ({reason})"
                st.session_state.open_rejects.discard(fb_key)
                st.rerun()


def _render_limitations(health: dict) -> None:
    etl = health.get("etl_report") or {}
    ev = health.get("eval_results") or {}
    with st.expander("Model & Data Limitations (FR-12)"):
        st.markdown(
            f"- **Corpus Coverage:** `{etl.get('total_professors', health['professors_count']):,}` active CS/AI faculty across `50` universities "
            f"(`US`: `{etl.get('professors_by_country', {}).get('US', '—')}`, `EU+UK+CH`: `{sum(v for k, v in (etl.get('professors_by_country') or {}).items() if k not in {'US', 'IN'})}`, `IN`: `{etl.get('professors_by_country', {}).get('IN', '—')}`), "
            f"`{etl.get('total_papers', health['papers_count']):,}` recent papers (`100%` OpenAlex DOIs), and `{etl.get('total_active_grants', health['active_grants_count']):,}` active NSF/NIH grants. Last ETL refresh: `{etl.get('generated_at', 'N/A')}`.\n"
            "- **NSF/NIH Geographic Scope:** Federal award records cover US-affiliated PIs only. Non-US labs in Europe and India are explicitly tagged `OUT_OF_SCOPE` and ranked via re-normalized weights (`0.73` Method Fit + `0.27` Student Influx) so they are never penalized to zero.\n"
            "- **OpenAlex Disambiguation & Authorship Caveats:** Name/institution matching uses `>= 0.88` fuzzy thresholds; theoretical CS subfields often use alphabetical author ordering, where last-author position does not always denote senior PI status."
        )
        strats = ev.get("strategies") or {}
        if strats:
            rows = [
                {
                    "Strategy": label,
                    "Overall Error (N=1,653)": f"{strats[key]['overall_error_rate']:.4f}",
                    "Easy |diff|>=2 (N=429)": f"{strats[key]['easy_diff_ge_2_error_rate']:.4f}",
                    "Hard |diff|==1 (N=251)": f"{strats[key]['hard_diff_eq_1_error_rate']:.4f}",
                    "p95 Latency (ms)": strats[key]["p95_latency_ms"],
                }
                for key, label in [("bm25_only", "BM25 Only"), ("specter2_only", "SPECTER2 Only"), ("hybrid_rrf", "SPECTER2 + BM25 RRF (k=60)")]
                if key in strats
            ]
            st.table(rows)


def main() -> None:
    _init_state()
    st.title("LabPulse")
    st.caption("Method-level professor matching grounded in OpenAlex DOIs, active NSF/NIH grant runway, and 24-month first-author influx.")

    try:
        engine = load_engine()
    except Exception as exc:
        st.error(f"Could not initialize LabPulse engine: {exc}")
        st.stop()

    health = engine.health()
    st.markdown("**Try a sample research profile:**")
    s_cols = st.columns(len(SAMPLE_QUERIES))
    trigger_search = False
    for col, (label, sample_txt) in zip(s_cols, SAMPLE_QUERIES.items()):
        if col.button(label, use_container_width=True):
            st.session_state.query_text = sample_txt
            trigger_search = True

    query_input = st.text_area(
        "Paste your research abstract, project summary, or target methods (max 2,000 chars):",
        key="query_text",
        height=110,
        max_chars=2000,
        placeholder="e.g., Training diffusion policies with sim-to-real domain randomization for bimanual manipulation...",
    )
    f1, f2, f3, f4 = st.columns([1.4, 1.3, 1.4, 1.2])
    region_label = f1.selectbox("Region", list(REGION_OPTIONS.keys()))
    year_label = f2.selectbox("Paper Recency", list(YEAR_OPTIONS.keys()))
    grant_only = f3.toggle("Verified Active Grant Only", value=False)
    submitted = f4.button("Find Matching Labs", type="primary", use_container_width=True)

    if (submitted or trigger_search) and query_input.strip():
        if len(query_input.strip()) < 3:
            st.warning("Please enter at least 3 characters describing your research methods.")
        else:
            req = MatchRequest(
                query=query_input.strip(),
                region_filter=REGION_OPTIONS[region_label],  # type: ignore[arg-type]
                min_pub_year=YEAR_OPTIONS[year_label],
                grant_only=grant_only,
                top_k=10,
                session_id=st.session_state.session_id,
            )
            st.session_state.match_response = engine.match(req)

    resp = st.session_state.match_response
    if resp is not None:
        results = resp["results"]
        st.caption(f"Showing **{len(results)}** of **{resp['total_candidates']}** candidate labs · End-to-end latency: **{resp['latency_ms']} ms**")
        if not results:
            st.warning("No labs matched the active filters. Try widening Region or disabling 'Verified Active Grant Only'.")
        for idx, card in enumerate(results, start=1):
            _render_fit_card(engine, card, idx, resp["query_id"])

    _render_limitations(health)


if __name__ == "__main__":
    main()
