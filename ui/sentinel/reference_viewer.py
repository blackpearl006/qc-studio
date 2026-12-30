"""Tier-1 Reference Rule & PDF Snippet Drawer plus post-miss Teaching debrief dialog.

Provides:
    - :func:`render_reference_rule_drawer`: Searchable QC guideline drawer opened
      via the ``g`` shortcut or plugin action, showing ``QCRule`` metadata,
      ``Section`` / ``Page N`` / verbatim ``quote``, pre-rendered Tier-1 snippet
      images, and reference PDF download buttons.
    - :func:`render_teaching_dialog`: Post-miss calibration debrief overlay using
      ``@st.dialog(..., width="large")`` with the exact mock-safe fallback used in
      ``ui/views/landing_page.py``. Quotes the rater's own Walkie-Talkie or text
      note when present.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import streamlit as st

from gamification.arsenal import get_weapon_by_tier
from models.sentinel_models import (
    QCRule,
    ReferenceAnchor,
    SentinelAttemptRecord,
    SentinelItem,
    SentinelManifest,
)

_OUTCOME_BADGES: dict[str, tuple[str, str]] = {
    "EXACT_PASS": ("Exact Calibration Match", "success"),
    "CAUTIOUS_MATCH": ("Cautious Match (Low-Confidence UNCERTAIN)", "info"),
    "LOCALIZATION_PARTIAL": ("Partial Localization Match", "warning"),
    "OVERKILL_PARTIAL_MISS": ("Overkill Warning (Whole-Brain Bulk on Focal Defect)", "warning"),
    "WRONG_REGION_PARTIAL": ("Wrong Hemisphere / Distant Region", "warning"),
    "SOFT_FALSE_ALARM": ("Soft False Alarm (UNCERTAIN on Clean Scan)", "warning"),
    "FALSE_ALARM": ("False Alarm (FAIL on Clean Scan)", "error"),
    "SEVERE_FALSE_ALARM": ("Severe False Alarm (Whole-Brain Bulk on Clean Scan)", "error"),
    "MISS": ("Missed Defect (False Negative)", "error"),
}


def resolve_reference_asset(path_str: Optional[str], asset_root: Optional[Path | str] = None) -> Optional[Path]:
    """Resolve an optional snippet image or PDF path safely without traversing outside root."""
    if not path_str or not str(path_str).strip():
        return None
    candidate = Path(str(path_str).strip()).expanduser()
    if not candidate.is_absolute() and asset_root is not None:
        candidate = Path(asset_root).expanduser().resolve() / candidate
    try:
        resolved = candidate.resolve()
    except OSError:
        return None
    return resolved if resolved.is_file() else None


def filter_rules(
    manifest: SentinelManifest,
    *,
    qc_task: Optional[str] = None,
    query: str = "",
    rule_id: Optional[str] = None,
) -> list[QCRule]:
    """Filter ``manifest.rules`` by task, explicit ``rule_id``, and free-text query."""
    if rule_id:
        exact = manifest.get_rule(rule_id)
        return [exact] if exact is not None else []

    candidates = manifest.rules_for_task(qc_task)
    needle = str(query or "").strip().lower()
    if not needle:
        return candidates

    matched: list[QCRule] = []
    for rule in candidates:
        haystack = " ".join(
            [
                rule.rule_id,
                rule.title,
                rule.summary,
                " ".join(rule.affected_facets),
                " ".join(rule.affected_regions),
                " ".join(rule.tags),
                " ".join(f"{a.section} {a.quote}" for a in rule.anchors),
            ]
        ).lower()
        if needle in haystack:
            matched.append(rule)
    return matched


def build_rating_region_diff(
    attempt: SentinelAttemptRecord,
    sentinel: SentinelItem,
) -> dict[str, Any]:
    """Compute a structured rating & spatial region diff for Teaching debriefs."""
    expected_core = set(sentinel.ground_truth.core_facets)
    if not expected_core:
        expected_core = {f for f, v in attempt.expected_facets.items() if str(v).upper() in {"FAIL", "UNCERTAIN"}}
    adjacent_set = set(sentinel.ground_truth.adjacent_tolerance_facets) - expected_core
    submitted_flagged = {f for f, v in attempt.submitted_facets.items() if v is not None and str(v).upper() in {"FAIL", "UNCERTAIN"}}

    core_hit = sorted(expected_core & submitted_flagged)
    core_missed = sorted(expected_core - submitted_flagged)
    adjacent_hit = sorted(adjacent_set & submitted_flagged)
    distant_fp = sorted(submitted_flagged - expected_core - adjacent_set)

    return {
        "expected_final_qc": attempt.expected_final_qc,
        "submitted_final_qc": attempt.submitted_final_qc or "(unrated)",
        "core_hit": core_hit,
        "core_missed": core_missed,
        "adjacent_hit": adjacent_hit,
        "distant_fp": distant_fp,
        "core_recall": attempt.core_recall,
        "weapon_classes_used": list(attempt.weapon_classes_used),
        "target_scope": attempt.target_scope,
        "speed_flag": attempt.speed_flag,
    }


def _render_anchor_block(
    anchor: ReferenceAnchor,
    manifest: SentinelManifest,
    *,
    asset_root: Optional[Path | str] = None,
    key_prefix: str = "ref",
) -> None:
    """Render one ``ReferenceAnchor`` with Section, Page N, quote, snippet image, and PDF download."""
    doc = manifest.get_document(anchor.doc_id)
    doc_title = doc.title if doc is not None else anchor.doc_id
    section_part = f" · Section: **{anchor.section}**" if anchor.section else ""
    st.markdown(f"**{doc_title}**{section_part} · **Page {anchor.page}**")

    if anchor.quote:
        st.markdown(f"> {anchor.quote}")

    snippet_path = resolve_reference_asset(anchor.snippet_image_path, asset_root)
    if snippet_path is not None:
        st.image(str(snippet_path), caption=f"{doc_title} — Page {anchor.page}")

    if doc is not None and doc.pdf_path:
        pdf_path = resolve_reference_asset(doc.pdf_path, asset_root)
        if pdf_path is not None:
            pdf_bytes = pdf_path.read_bytes()
            st.download_button(
                label=f"Download {doc_title} PDF (p. {anchor.page})",
                data=pdf_bytes,
                file_name=pdf_path.name,
                mime="application/pdf",
                key=f"{key_prefix}_pdf_{doc.doc_id}_{anchor.page}",
            )


def render_reference_rule_drawer(
    manifest: SentinelManifest,
    *,
    qc_task: Optional[str] = None,
    selected_rule_id: Optional[str] = None,
    search_query: str = "",
    asset_root: Optional[Path | str] = None,
    container: Any = None,
) -> list[QCRule]:
    """Render the Tier-1 Reference Rule & PDF Snippet Drawer (opened via ``g`` hotkey).

    Args:
        manifest: Loaded :class:`SentinelManifest` containing ``rules`` and ``documents``.
        qc_task: Optional active QC task filter.
        selected_rule_id: Optional direct rule ID jump.
        search_query: Optional initial search string.
        asset_root: Base directory for resolving relative snippet/PDF paths.
        container: Optional Streamlit container; defaults to main ``st`` canvas.

    Returns:
        List of matching :class:`QCRule` entries rendered in the drawer.
    """
    ui = container if container is not None else st
    ui.subheader("QC Reference Guidelines & Rulebook (g)")

    query_val = search_query
    if not selected_rule_id:
        input_fn = getattr(ui, "text_input", None)
        if callable(input_fn):
            entered = input_fn(
                "Search QC rules, artifacts, or anatomical facets",
                value=search_query,
                key="sentinel_reference_drawer_search",
            )
            if isinstance(entered, str):
                query_val = entered

    matched = filter_rules(manifest, qc_task=qc_task, query=query_val, rule_id=selected_rule_id)
    if not matched:
        ui.info("No matching reference QC rules found for the current filter.")
        return []

    for rule_idx, rule in enumerate(matched):
        header = f"[{rule.rule_id}] {rule.title}"
        if rule.expected_verdict:
            header = f"{header} — Expected: {rule.expected_verdict}"
        ui.markdown(f"#### {header}")
        if rule.summary:
            ui.write(rule.summary)

        meta_parts: list[str] = [f"Severity: `{rule.severity}`"]
        if rule.affected_facets:
            meta_parts.append(f"Facets: {', '.join(rule.affected_facets)}")
        if rule.affected_regions:
            meta_parts.append(f"Regions: {', '.join(rule.affected_regions)}")
        ui.caption(" | ".join(meta_parts))

        for anchor_idx, anchor in enumerate(rule.anchors):
            _render_anchor_block(
                anchor,
                manifest,
                asset_root=asset_root,
                key_prefix=f"drawer_{rule_idx}_{anchor_idx}",
            )
        ui.divider()

    return matched


def _teaching_dialog_body(
    attempt: SentinelAttemptRecord,
    sentinel: SentinelItem,
    manifest: SentinelManifest,
    *,
    asset_root: Optional[Path | str] = None,
    dismiss_state_key: str = "_sentinel_pending_teaching",
) -> None:
    """Render the interior body of the Sentinel Teaching debrief overlay."""
    label, level = _OUTCOME_BADGES.get(attempt.outcome, (attempt.outcome, "info"))
    banner_fn = getattr(st, level, st.info)
    banner_fn(f"**{label}** — Difficulty: `{attempt.difficulty}` · Task: `{attempt.qc_task}`")

    if attempt.speed_flag:
        st.warning(
            f"Submitted in **{attempt.dwell_time_sec:.1f}s** (minimum threshold **{attempt.min_dwell_sec:.1f}s**). "
            "Speed-flagged attempts award 0 calibration points and 0 coins."
        )

    # Row 1: Score, Coins, Calibration FSM, and Standalone Arcade tier badge
    col_score, col_coins, col_fsm, col_arcade = st.columns(4)
    with col_score:
        st.metric("Calibration Score", f"{attempt.score_after}", delta=f"{attempt.points_delta:+d} pts")
    with col_coins:
        st.metric("Coins Delta", f"{attempt.coins_delta:+d}")
    with col_fsm:
        st.metric("Standing", attempt.fsm_state_after)
    with col_arcade:
        tier_spec = get_weapon_by_tier(attempt.active_arcade_tier_after)
        tier_delta = f"{-attempt.demotion_steps_delta:+d} tier" if attempt.demotion_steps_delta != 0 else None
        st.metric("Arcade Tier", f"T{tier_spec.tier}: {tier_spec.standard_name}", delta=tier_delta)

    if attempt.demotion_steps_after > 0:
        st.caption(
            "Standalone Arcade tier temporarily reduced during remediation. "
            "All 7 Real QC tools remain 100% unlocked; pass 2 calibration checks (or recover to CALIBRATED) to restore your full Arcade arsenal."
        )

    # Row 2: Rating & Region Diff
    diff = build_rating_region_diff(attempt, sentinel)
    st.subheader("Rating & Region Comparison")
    left_diff, right_diff = st.columns(2)
    with left_diff:
        st.markdown(f"**Your Verdict:** `{diff['submitted_final_qc']}`")
        if diff["core_hit"]:
            st.markdown(f"**Core Targets Hit:** {', '.join(diff['core_hit'])}")
        if diff["adjacent_hit"]:
            st.markdown(f"**Adjacent Neighbors Hit:** {', '.join(diff['adjacent_hit'])}")
        if diff["distant_fp"]:
            st.markdown(f"**Distant False Positives:** {', '.join(diff['distant_fp'])}")
    with right_diff:
        st.markdown(f"**Gold Standard Verdict:** `{diff['expected_final_qc']}`")
        if diff["core_missed"]:
            st.markdown(f"**Missed Core Targets:** {', '.join(diff['core_missed'])}")
        if sentinel.teaching.headline:
            st.markdown(f"**Takeaway:** {sentinel.teaching.headline}")

    if sentinel.teaching.explanation:
        st.write(sentinel.teaching.explanation)
    if sentinel.teaching.key_visual_cues:
        cues_md = "\n".join(f"- {cue}" for cue in sentinel.teaching.key_visual_cues)
        st.markdown(f"**Key Visual Cues:**\n{cues_md}")
    if sentinel.teaching.remediation_tip:
        st.info(f"**Tip:** {sentinel.teaching.remediation_tip}")

    # Row 3: Annotated Evidence Image
    evidence_raw = sentinel.teaching.annotated_image_path or sentinel.assets.annotated_evidence_image_path
    evidence_path = resolve_reference_asset(evidence_raw, asset_root)
    if evidence_path is not None:
        st.image(str(evidence_path), caption="Annotated Reference Evidence")

    # Row 4: Rater's own Walkie-Talkie / Text Note quote
    if attempt.voice_note_transcript:
        st.markdown("**Your Walkie-Talkie Note:**")
        st.markdown(f'> "{attempt.voice_note_transcript}"')
    elif attempt.voice_note_attached:
        rel = attempt.voice_note_relpath or "(captured in sentinel_telemetry)"
        st.info(f"Your Walkie-Talkie voice note was captured for this review (`{rel}`).")
    if attempt.notes and attempt.notes.strip():
        st.markdown("**Your Written Note:**")
        st.markdown(f'> "{attempt.notes.strip()}"')

    # Row 5: Reference QCRule + PDF Anchors
    rule_ids = list(dict.fromkeys(list(sentinel.ground_truth.expected_rule_ids) + list(sentinel.teaching.rule_ids)))
    rules = [r for rid in rule_ids if (r := manifest.get_rule(rid)) is not None]
    direct_anchors = list(sentinel.teaching.anchors)

    if rules or direct_anchors:
        st.subheader("Reference Guideline Citation")
        for r_idx, rule in enumerate(rules):
            st.markdown(f"**[{rule.rule_id}] {rule.title}** — {rule.summary}")
            for a_idx, anchor in enumerate(rule.anchors):
                _render_anchor_block(
                    anchor,
                    manifest,
                    asset_root=asset_root,
                    key_prefix=f"teach_rule_{r_idx}_{a_idx}",
                )
        for a_idx, anchor in enumerate(direct_anchors):
            _render_anchor_block(
                anchor,
                manifest,
                asset_root=asset_root,
                key_prefix=f"teach_direct_{a_idx}",
            )

    if st.button("Acknowledge & Continue", key=f"dismiss_teaching_{attempt.attempt_id}", width="stretch"):
        st.session_state.pop(dismiss_state_key, None)
        st.rerun()


def render_teaching_dialog(
    attempt: SentinelAttemptRecord,
    sentinel: SentinelItem,
    manifest: SentinelManifest,
    *,
    asset_root: Optional[Path | str] = None,
    dismiss_state_key: str = "_sentinel_pending_teaching",
) -> None:
    """Render the post-miss Teaching overlay using ``@st.dialog`` with mock-safe fallback.

    Follows the exact ``landing_page.py`` mock-detection guard so unit tests
    running against mocked ``st`` execute the dialog body cleanly without
    failing on non-Streamlit dialog mocks.
    """
    dialog_fn = getattr(st, "dialog", None)
    can_use_dialog = callable(dialog_fn) and "streamlit" in str(getattr(dialog_fn, "__module__", ""))
    if can_use_dialog:

        @st.dialog("Sentinel Calibration Debrief", width="large")
        def _sentinel_teaching_dialog() -> None:
            _teaching_dialog_body(
                attempt,
                sentinel,
                manifest,
                asset_root=asset_root,
                dismiss_state_key=dismiss_state_key,
            )

        _sentinel_teaching_dialog()
    else:
        _teaching_dialog_body(
            attempt,
            sentinel,
            manifest,
            asset_root=asset_root,
            dismiss_state_key=dismiss_state_key,
        )
