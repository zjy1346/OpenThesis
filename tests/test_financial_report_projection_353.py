from __future__ import annotations

from openthesis.financials import calculate_interim_metrics, calculate_metrics
from openthesis.report_document import (
    assemble_report_document,
    render_html,
    render_markdown,
)
from openthesis.reporting import render_research_run


def _fact(
    accession: str,
    concept: str,
    value: float,
    *,
    year: int,
    period: str,
    page: int,
) -> dict[str, object]:
    interim = period != "FY"
    return {
        "fact_id": f"{accession}-{period}-{concept}",
        "company_cik": "CN_A:SSE:600309.SH",
        "entity": "万华化学",
        "concept": concept,
        "value": value,
        "fiscal_year": year,
        "fiscal_period": period,
        "start_date": f"{year}-01-01" if interim else f"{year}-01-01",
        "end_date": f"{year}-09-30" if interim else f"{year}-12-31",
        "filed_at": "2026-10-27" if interim else f"{year + 1}-04-16",
        "accession_number": accession,
        "source_document": f"万华化学{year}年{'第三季度' if interim else '年度'}报告",
        "source_url": f"https://static.cninfo.com.cn/finalpage/{accession}.PDF",
        "source_page": page,
        "currency": "CNY",
        "unit_scale": 1.0,
        "unit_provenance": "explicit_pdf_table_unit",
        "consolidated_scope": "consolidated",
        "generation_id": accession,
        "parser_version": "financial-ingestion-ast-v35",
        "usage_status": "canonical_research",
    }


def _source_profit_facts() -> list[dict[str, object]]:
    return [
        _fact("1225130793", "revenue", 203_234_573_814.42, year=2025, period="FY", page=83),
        _fact("1225130793", "net_income", 14_039_935_975.43, year=2025, period="FY", page=84),
        _fact("1225130793", "parent_net_income", 12_527_201_094.15, year=2025, period="FY", page=84),
        _fact("1225130793", "minority_interest_profit", 1_512_734_881.28, year=2025, period="FY", page=84),
        _fact("1223097325", "revenue", 182_069_119_160.94, year=2024, period="FY", page=83),
        _fact("1223097325", "net_income", 14_791_313_747.02, year=2024, period="FY", page=84),
        _fact("1223097325", "parent_net_income", 13_033_066_612.84, year=2024, period="FY", page=84),
        _fact("1223097325", "minority_interest_profit", 1_758_247_134.18, year=2024, period="FY", page=84),
        _fact("1225622843", "revenue", 185_866_695_487.88, year=2026, period="Q3", page=9),
        _fact("1225622843", "net_income", 17_714_176_455.40, year=2026, period="Q3", page=9),
        _fact("1225622843", "parent_net_income", 15_657_978_353.00, year=2026, period="Q3", page=9),
        _fact("1225622843", "minority_interest_profit", 2_056_198_102.40, year=2026, period="Q3", page=9),
    ]


def _financial_artifact() -> dict[str, object]:
    facts = _source_profit_facts()
    annual = calculate_metrics(facts)
    interim = calculate_interim_metrics(facts)
    return {
        "artifact_type": "deterministic-financial-summary",
        "artifact_id": "wanhua-financial-353",
        "run_id": "wanhua-financial-353",
        "content": {
            "company": {"name": "万华化学", "ticker": "600309.SH", "market": "CN_A"},
            "currency": "CNY",
            "metrics": annual,
            "interim_metrics": interim,
            "evidence": [],
        },
    }


def test_wanhua_owner_profit_projects_separately_for_annual_and_q3_in_three_locales():
    artifact = _financial_artifact()
    annual_by_year = {row["year"]: row for row in artifact["content"]["metrics"]}
    interim = artifact["content"]["interim_metrics"]

    assert annual_by_year[2025]["net_income"] == 14_039_935_975.43
    assert annual_by_year[2025]["parent_net_income"] == 12_527_201_094.15
    assert annual_by_year[2024]["net_income"] == 14_791_313_747.02
    assert annual_by_year[2024]["parent_net_income"] == 13_033_066_612.84
    assert interim[0]["period"] == "Q3"
    assert interim[0]["net_income"] == 17_714_176_455.40
    assert interim[0]["parent_net_income"] == 15_657_978_353.00

    locales = (
        ("en", "Net income", "Profit attributable to owners", "2026 Q3 is cumulative period data"),
        ("zh-CN", "净利润", "归母净利润", "2026 Q3 为累计期间数据"),
        ("zh-TW", "淨利潤", "歸母淨利潤", "2026 Q3 為累計期間資料"),
    )
    for language, group_label, owner_label, cumulative_note in locales:
        document = assemble_report_document(
            "wanhua-financial-353", [artifact], language=language
        )
        overview = next(section for section in document.sections if section.section_id == "financial-overview")
        tables = [node.rows for node in overview.nodes if node.kind == "table"]
        assert len(tables) == 2
        annual_headers, *annual_rows = tables[0]
        group_column = annual_headers.index(group_label)
        owner_column = annual_headers.index(owner_label)
        annual_cells = {row[0]: row for row in annual_rows}
        assert annual_cells["2025"][group_column] == "¥14.04B"
        assert annual_cells["2025"][owner_column] == "¥12.53B"
        assert annual_cells["2024"][group_column] == "¥14.79B"
        assert annual_cells["2024"][owner_column] == "¥13.03B"

        interim_headers, *interim_rows = tables[1]
        group_column = interim_headers.index(group_label)
        owner_column = interim_headers.index(owner_label)
        assert interim_rows[0][0] == "2026 Q3"
        assert interim_rows[0][group_column] == "¥17.71B"
        assert interim_rows[0][owner_column] == "¥15.66B"
        assert any(node.kind == "quote" and node.text.startswith(cumulative_note) for node in overview.nodes)

        markdown = render_markdown(document)
        html = render_html(document)
        assert owner_label in markdown and "¥12.53B" in markdown and "¥15.66B" in markdown
        assert owner_label in html and "¥12.53B" in html and "¥15.66B" in html
        assert render_research_run("wanhua-financial-353", [artifact], language=language) == markdown


def test_cancelled_ordinary_report_has_one_gap_notice_in_markdown_and_html():
    from openthesis.report_document import render_html, render_markdown

    artifact = {
        "artifact_type": "research-report",
        "artifact_id": "wanhua-cancelled-353",
        "run_id": "wanhua-cancelled-353",
        "content": {"report": {}},
    }
    expectations = (
        ("en", "Verified qualitative analysis is still missing"),
        ("zh-CN", "以下定性分析尚未形成可核验结论"),
        ("zh-TW", "以下定性分析尚未形成可核驗結論"),
    )
    for language, notice in expectations:
        document = assemble_report_document("wanhua-cancelled-353", [artifact], language=language)
        markdown, html = render_markdown(document), render_html(document)
        assert markdown.count(notice) == 1
        assert html.count(notice) == 1
        action = (
            "continue the existing research task" if language == "en" else
            "请继续原研究任务" if language == "zh-CN" else
            "請繼續原研究任務"
        )
        assert action.casefold() in markdown.casefold()
        assert "This section was not returned with verifiable content" not in markdown
        assert "本阶段尚未返回可核验内容" not in markdown
