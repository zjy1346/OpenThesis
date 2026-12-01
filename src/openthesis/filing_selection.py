from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import re

from .domain import FilingDocument
from .disclosure_identity import DisclosureIdentityResolver


_CN_ENGLISH_EDITION_RE = re.compile(
    r"[（(]\s*英文\s*[）)]|英文版|英文全文|英文报告|英文報告|\benglish\b",
    re.I,
)


def is_cn_english_edition_title(title: str) -> bool:
    return bool(_CN_ENGLISH_EDITION_RE.search(str(title or "")))


ANNUAL = "ANNUAL_REPORT"
PERIODIC = frozenset({"INTERIM_REPORT", "QUARTERLY_REPORT"})
LISTING = frozenset({"PROSPECTUS", "LISTING_REPORT"})


@dataclass(frozen=True, slots=True)
class FilingPlan:
    """Stable selection metadata separating display history from comparators."""

    display_years: int
    comparison_years: tuple[int, ...]
    candidate_limit: int
    candidate_surplus: int
    missing_years: tuple[int, ...]
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ResearchFilingSet:
    """A policy result describing the official documents safe to research."""

    documents: tuple[FilingDocument, ...]
    annual_years: tuple[int, ...]
    used_listing_fallback: bool
    plan: FilingPlan


def select_research_filings(
    candidates: list[FilingDocument],
    *,
    annual_limit: int = 5,
) -> ResearchFilingSet:
    """Prefer annual reports; use periodic reports only for years lacking one.

    Listing documents are a last-resort source for newly listed companies and are
    included only when no annual report exists anywhere in the discovered set.
    """

    resolver = DisclosureIdentityResolver()
    normalised_candidates: list[FilingDocument] = []
    for item in candidates:
        identity = resolver.resolve(
            title=item.primary_document,
            filed_at=item.filed_at,
            provider_metadata={
                "period_end": item.period_end,
                "fiscal_period": item.fiscal_period,
                "revision": item.revision,
            },
        )
        updates: dict[str, object] = {}
        if identity.fiscal_period and identity.fiscal_period != item.fiscal_period:
            updates["fiscal_period"] = identity.fiscal_period
        item_end = str(item.period_end or "")[:10]
        filed_at = str(item.filed_at or "")[:10]
        if (
            identity.provisional
            and identity.fiscal_period in {"H1", "Q1", "Q2", "Q3", "Q4"}
            and item_end.endswith("-12-31")
        ) or (
            len(item_end) == 10 and len(filed_at) == 10 and item_end > filed_at
        ):
            # Do not pass an invented/future date into parsing.  The period
            # remains provisional until an observed statement date resolves it.
            updates["period_end"] = ""
            updates["period_metadata_status"] = "unresolved"
        if item.revision in {"period_end_provisional", "period_end_verified"}:
            updates["revision"] = "original"
            updates.setdefault("period_metadata_status",
                "unresolved" if item.revision == "period_end_provisional" else "discovered")
        normalised_candidates.append(replace(item, **updates) if updates else item)

    # De-duplicate by fiscal period, not announcement date/document id.  A
    # correction/revision is a new document id but must replace the original
    # for analysis while the original remains available to audit callers.
    by_period: dict[tuple[int, str], FilingDocument] = {}
    for item in normalised_candidates:
        key = (_fiscal_year(item), (item.fiscal_period or "FY").upper())
        current = by_period.get(key)
        if current is None or _revision_rank(item) > _revision_rank(current):
            by_period[key] = item
    ordered = sorted(by_period.values(), key=_sort_key, reverse=True)
    annual_by_year: dict[int, FilingDocument] = {}
    periodic_by_year: dict[int, list[FilingDocument]] = {}
    listing: list[FilingDocument] = []
    for filing in ordered:
        year = _fiscal_year(filing)
        if filing.form_type == ANNUAL:
            annual_by_year.setdefault(year, filing)
        elif filing.form_type in PERIODIC:
            periodic_by_year.setdefault(year, []).append(filing)
        elif filing.form_type in LISTING:
            listing.append(filing)

    display_limit = max(1, annual_limit)
    kept_annual_years = tuple(sorted(annual_by_year, reverse=True)[:display_limit])
    selected: list[FilingDocument] = [annual_by_year[year] for year in kept_annual_years]

    # Keep one hidden annual comparator for the oldest displayed year.  This
    # is deliberately separate from the display count so a report cannot
    # mistake the comparison companion for another user-facing year.
    comparison_years: tuple[int, ...] = ()
    if kept_annual_years:
        comparison_year = min(kept_annual_years) - 1
        if comparison_year in annual_by_year:
            comparison_years = (comparison_year,)
            selected.append(annual_by_year[comparison_year])
    missing_years = tuple(
        year
        for year in range(max(kept_annual_years, default=0), min(kept_annual_years, default=0), -1)
        if year not in annual_by_year
    )
    plan = FilingPlan(
        display_years=display_limit,
        comparison_years=comparison_years,
        candidate_limit=display_limit + 1 + 2,
        candidate_surplus=2,
        missing_years=missing_years,
        diagnostics=(f"missing_fiscal_years:{','.join(map(str, missing_years))}",) if missing_years else (),
    )

    # A periodic filing is normally useful only when its fiscal year has no annual
    # report. Keep every discovered period for such a year so a newly listed
    # issuer can be researched from Q1/H1/Q3 instead of one arbitrarily chosen
    # snapshot.
    primary_periodics: list[FilingDocument] = []
    for year in sorted(periodic_by_year, reverse=True):
        if year in annual_by_year:
            continue
        current = sorted(periodic_by_year[year], key=_period_rank)
        selected.extend(current)
        primary_periodics.extend(current)

    # Like-for-like interim growth needs the previous year's same period even if
    # that prior year also has an annual report. Retain only that bounded
    # comparison companion; do not reintroduce every same-year periodic filing or
    # compare cumulative Q1/H1/Q3 values with a full fiscal year.
    selected_ids = {item.document_id for item in selected}
    for filing in primary_periodics:
        companion = by_period.get((_fiscal_year(filing) - 1, filing.fiscal_period.upper()))
        if companion is not None and companion.document_id not in selected_ids:
            selected.append(companion)
            selected_ids.add(companion.document_id)

    used_listing_fallback = not annual_by_year and bool(listing)
    if used_listing_fallback:
        selected.extend(listing[:2])

    selected.sort(key=_sort_key, reverse=True)
    return ResearchFilingSet(
        documents=tuple(selected),
        annual_years=kept_annual_years,
        used_listing_fallback=used_listing_fallback,
        plan=plan,
    )


def _fiscal_year(filing: FilingDocument) -> int:
    try:
        return int(filing.period_end[:4])
    except (TypeError, ValueError):
        try:
            return int(filing.filed_at[:4])
        except (TypeError, ValueError):
            return 0


def _period_rank(filing: FilingDocument) -> tuple[int, str]:
    rank = {"Q1": 1, "H1": 2, "Q3": 3, "Q": 3}.get(filing.fiscal_period, 0)
    return rank, filing.filed_at


def _sort_key(filing: FilingDocument) -> tuple[date, int, int, str]:
    try:
        period_end = date.fromisoformat(filing.period_end[:10])
    except (TypeError, ValueError):
        period_end = date.min
    kind_rank = {
        "ANNUAL_REPORT": 4,
        "QUARTERLY_REPORT": 3,
        "INTERIM_REPORT": 2,
        "PROSPECTUS": 1,
        "LISTING_REPORT": 0,
    }.get(filing.form_type, -1)
    return period_end, kind_rank, _document_authority(filing), filing.filed_at


def _document_authority(filing: FilingDocument) -> int:
    """Prefer the native-market full annual report over mirrored announcements."""

    title = (filing.primary_document or "").casefold()
    company_id = (filing.company_cik or "").casefold()
    rank = 0
    if company_id.startswith("cn_a:"):
        if any(token in title for token in ("港股公告", "h股公告")) or is_cn_english_edition_title(title):
            rank -= 100
        if any(token in title for token in ("年度报告", "年度報告", "annual report")):
            rank += 30
        if "摘要" in title or "summary" in title:
            rank -= 40
    if company_id.startswith("hk:") or company_id.startswith("hkex:"):
        if "interim report" in title or "中期報告" in title or "中期报告" in title:
            rank += 30
        if "interim result" in title or "中期業績" in title or "中期业绩" in title:
            rank += 10
    return rank


def _revision_rank(filing: FilingDocument) -> tuple[int, int, str]:
    """Prefer explicit corrected versions, then the latest filed timestamp."""
    title = (filing.primary_document or "").casefold()
    revision = 1 if filing.revision.casefold() not in {
        "",
        "original",
        "orig",
        # HKEX adapters use these values to describe period-date certainty;
        # they are provenance statuses, not corrected-document revisions.
        "period_end_provisional",
        "period_end_verified",
        "provisional_results_announcement",
    } else 0
    if any(token in title for token in ("更正", "修订", "revision", "restated", "corrigendum")):
        revision = max(revision, 1)
    if filing.supersedes_document_id:
        revision += 1
    return revision, _document_authority(filing), str(filing.filed_at)
