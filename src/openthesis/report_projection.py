from __future__ import annotations

import logging
import math
import re
from typing import Any

from .financials import format_money
from .i18n import EN, ZH_HANT, normalize_language
from .research_response import ROOT_METADATA_FIELDS, response_parts
from .research_content_semantics import metadata_field, normalize_content_aliases


_LOGGER = logging.getLogger(__name__)
_EXTENSION_MAX_DEPTH = 64
_EXTENSION_SECRET_FIELD_RE = re.compile(
    r"(?i)(?:api[_-]?key|(?:access|refresh|session|bearer|provider)?[_-]?token|"
    r"secret|password|credential|authorization|cookie|private[_-]?key|signed[_-]?url)"
)


_INTERNAL_FIELDS = frozenset(
    {
        "agent",
        "evidence_ids",
        "assigned_evidence_ids",
        "input_evidence_ids",
        "input_fact_ids",
        "supporting_evidence_ids",
        "contradicting_evidence_ids",
        "source_evidence_ids",
        "classification_evidence_ids",
        "analysis_source_id",
        "analysis_id",
        "analysis_ids",
        "analysis_refs",
        "source_ids",
        "fact_ids",
        "unknown_evidence_ids",
        "target_opportunity_ids",
        "opportunity_id",
        "structured_output_valid",
        "_response_meta",
        "role",
        "research_complete",
        "cross_section_synthesis_status",
        "provider_error_code",
        "provider_retryable",
        "section_ids",
        "policy_version",
        "schema",
        # Original identity and verification records already have dedicated report views.
        "_audit", "claim_id", "claim_ids", "section_id", "claim_contract", "deterministic_fields_source",
        "accession_number", "consolidated_scope", "dimensions", "filed_at", "form_type",
        "source_document", "start_date", "unit_provenance", "unit_scale", "period_continuity", "period_coverage", "rejected_periods",
    }
)

# Stable report protocol keys.  Unknown keys are retained only in technical
# mode; non-technical projections must not turn an accidental JSON field into
# a visible English implementation detail.
_REPORT_FIELDS = frozenset(
    {
        "executive_summary", "business_model", "financial_quality", "balance_sheet",
        "competitive_position", "growth_opportunities", "counterarguments",
        "scenarios", "implied_expectations", "thesis", "invalidation_conditions",
        "leading_indicators", "unresolved_questions", "report", "verification",
        "narrative", "mode", "metrics", "currency", "interim_metrics",
        "market_snapshot", "industry_support", "claims", "text", "kind",
        "confidence", "title", "argument", "counterargument", "severity",
        "summary", "body", "analysis", "conclusion", "strengths", "concerns",
        "text_format_warning",
        "extensions", "context", "field", "evidence_context",
        "risks", "unknowns", "possible_moats", "assumptions", "assumption",
        "financial_analysis", "accounting_risk", "information_gaps",
        "mechanism", "category", "maturity_stage", "time_horizon_years",
        "condition", "indicator", "metric", "trigger", "question",
        "probability", "probability_range", "scenario_eligibility",
        "capital_requirements", "leading_indicators", "invalidation_conditions",
        "evidence_grade", "supporting_evidence_count", "contradicting_evidence_count",
        "evidence_count",
        "opportunities", "evidence", "evidence_count", "current_price", "share_price",
        "market_cap", "enterprise_value", "equity_value", "as_of", "valuation",
        "valuation_range", "implied_growth", "implied_revenue_growth", "required_growth",
        "required_return", "expected_return", "discount_rate", "wacc",
        "terminal_growth_rate", "margin_of_safety", "formula", "source",
        "strongest_counterarguments", "unsupported_assumptions", "missing_evidence",
        "risk_flags", "benign_explanations", "follow_up_questions",
        "description", "durability",
        "name", "cagr", "market_assumption", "sensitivity_note",
        "revenue_path", "evidence_basis", "value", "current", "required", "unit",
        "management_and_capital_allocation", "existing_growth_engines",
        "industry_changes_and_value_allocation", "source_risk_review", "valuation_and_sensitivity", "evidence_and_methodology",
        "management", "capital_allocation", "industry_changes", "value_allocation",
        "methodology", "limitations", "sensitivity", "applicability", "reason",
        "fcf_growth", "implied_fcf_growth", "equity_market_value", "terminal_growth", "horizon_years",
    }
)

_FIELD_LABELS: dict[str, tuple[str, str]] = {
    "concept": ("财务概念", "Financial concept"),
    "fiscal_year": ("财年", "Fiscal year"), "fiscal_period": ("报告期间", "Reporting period"),
    "end_date": ("期间截止日", "Period end"), "scope": ("报表口径", "Statement scope"),
    "entity": ("报告主体", "Reporting entity"), "market": ("市场", "Market"),
    "numerator": ("分子", "Numerator"), "denominator": ("分母", "Denominator"),
    "previous": ("比较期间", "Comparative period"), "formula": ("计算公式", "Calculation"),
    "inputs": ("计算依据", "Calculation inputs"), "detail": ("详细分析", "Detailed analysis"),
    "capital_expenditure": ("资本开支", "Capital expenditure"),
    "operating_cash_flow": ("经营现金流", "Operating cash flow"),
    "base_fcf_period": ("现金流基期", "Cash-flow base period"),
    "base_free_cash_flow": ("基期自由现金流", "Base free cash flow"),
    "cash_flow_basis": ("现金流口径", "Cash-flow basis"),
    "liquidity_inventory_and_liabilities": ("流动性、存货与负债", "Liquidity, inventory and liabilities"),
    "revenue_mix_and_channels": ("收入结构与渠道", "Revenue mix and channels"),
    "moat_durability_and_erosion_vectors": ("竞争优势持续性与侵蚀因素", "Moat durability and erosion factors"),
    "key_counterarguments": ("主要反方观点", "Key counterarguments"),
    "reporting_framework": ("报告依据", "Reporting framework"),
    "scenario_and_epistemic_discipline": ("情景假设与认知边界", "Scenario assumptions and knowledge limits"),
    "valuation_policy": ("估值方法与边界", "Valuation methodology and limits"),
    "fcf_growth": ("自由现金流增速", "FCF Growth"),
    "implied_fcf_growth": ("隐含自由现金流增速", "Implied FCF Growth"),
    "equity_value": ("权益价值", "Equity Value"),
    "equity_market_value": ("权益市值", "Equity Market Value"),
    "currency": ("币种", "Currency"),
    "discount_rate": ("折现率", "Discount Rate"),
    "terminal_growth": ("终值增长率", "Terminal Growth Rate"),
    "terminal_growth_rate": ("终值增长率", "Terminal Growth Rate"),
    "horizon_years": ("预测期限（年）", "Forecast Horizon (Years)"),
    "management_and_capital_allocation": ("管理层与资本配置", "Management and Capital Allocation"),
    "existing_growth_engines": ("现有增长引擎", "Existing Growth Engines"),
    "industry_changes_and_value_allocation": ("行业变化与价值分配", "Industry Changes and Value Allocation"),
    "source_risk_review": ("原件风险初读", "Source Risk Pre-review"),
    "valuation_and_sensitivity": ("估值与敏感性", "Valuation and Sensitivity"),
    "evidence_and_methodology": ("证据与研究方法", "Evidence and Methodology"),
    "management": ("管理层", "Management"), "capital_allocation": ("资本配置", "Capital Allocation"),
    "industry_changes": ("行业变化", "Industry Changes"), "value_allocation": ("价值分配", "Value Allocation"),
    "methodology": ("研究方法", "Methodology"), "limitations": ("研究限制", "Limitations"),
    "sensitivity": ("敏感性分析", "Sensitivity Analysis"), "applicability": ("适用性", "Applicability"),
    "reason": ("说明", "Reason"),
    "summary": ("摘要", "Summary"),
    "body": ("正文", "Body"),
    "analysis": ("分析", "Analysis"),
    "claims": ("主要结论", "Key Conclusions"),
    "unknowns": ("信息缺口", "Information Gaps"),
    "possible_moats": ("潜在护城河", "Potential Moats"),
    "description": ("说明", "Description"),
    "durability": ("持续性", "Durability"),
    "name": ("名称", "Name"),
    "cagr": ("复合增速", "CAGR"),
    "market_assumption": ("市场假设", "Market Assumption"),
    "sensitivity_note": ("敏感性说明", "Sensitivity Note"),
    "revenue_path": ("收入路径", "Revenue Path"),
    "evidence_basis": ("证据基础", "Evidence Basis"),
    "value": ("数值", "Value"),
    "current": ("当前值", "Current"),
    "required": ("要求值", "Required"),
    "unit": ("单位", "Unit"),
    "financial_analysis": ("财务分析", "Financial Analysis"),
    "accounting_risk": ("会计风险", "Accounting Risk"),
    "information_gaps": ("信息缺口", "Information Gaps"),
    "risks": ("主要风险", "Key Risks"),
    "conclusion": ("结论", "Conclusion"),
    "strengths": ("优势", "Strengths"),
    "concerns": ("关注事项", "Concerns"),
    "risk_flags": ("风险信号", "Risk Flags"),
    "benign_explanations": ("可能的合理解释", "Possible Benign Explanations"),
    "follow_up_questions": ("后续核查问题", "Follow-up Questions"),
    "strongest_counterarguments": ("核心反方观点", "Strongest Counterarguments"),
    "unsupported_assumptions": ("证据不足的假设", "Unsupported Assumptions"),
    "missing_evidence": ("缺失证据", "Missing Evidence"),
    "opportunities": ("增长机会", "Growth Opportunities"),
    "scenarios": ("情景", "Scenarios"),
    "capital_requirements": ("资本需求", "Capital Requirements"),
    "maturity_stage": ("成熟阶段", "Maturity Stage"),
    "category": ("类别", "Category"),
    "mechanism": ("增长机制", "Growth Mechanism"),
    "time_horizon_years": ("时间跨度（年）", "Time Horizon (Years)"),
    "leading_indicators": ("领先指标", "Leading Indicators"),
    "invalidation_conditions": ("失效条件", "Invalidation Conditions"),
    "argument": ("反方论点", "Argument"),
    "counterargument": ("反方观点", "Counterargument"),
    "severity": ("严重程度", "Severity"),
    "title": ("标题", "Title"),
    "assumption": ("假设", "Assumption"),
    "assumptions": ("关键假设", "Key Assumptions"),
    "challenge": ("质疑", "Challenge"),
    "confidence": ("置信度", "Confidence"),
    "evidence_count": ("有效引用数", "Valid Evidence References"),
    "supporting_evidence_count": ("支持证据数", "Supporting Evidence"),
    "contradicting_evidence_count": ("反证数", "Contradicting Evidence"),
    "assets": ("资产总额", "Total Assets"),
    "liabilities": ("负债总额", "Total Liabilities"),
    "equity": ("归属于母公司股东权益", "Equity Attributable to Owners"),
    "total_equity": ("所有者权益合计", "Total Equity"),
    "text": ("结论", "Conclusion"),
    "extensions": ("补充分析", "Additional Analysis"),
    "field": ("分析类型", "Analysis Field"),
    "context": ("情景上下文", "Scenario Context"),
    "kind": ("类型", "Type"),
    "base": ("基准情景", "Base Case"),
    "bear": ("悲观情景", "Bear Case"),
    "bull": ("乐观情景", "Bull Case"),
    "probability": ("可能性", "Probability"),
    "probability_range": ("可能性区间", "Probability Range"),
    "condition": ("失效条件", "Condition"),
    "indicator": ("指标", "Indicator"),
    "metric": ("指标", "Metric"),
    "question": ("待解问题", "Question"),
    "unknowns": ("信息缺口", "Information Gaps"),
    "revenue_cagr_range": ("营收复合增速区间", "Revenue CAGR Range"),
    "operating_margin_range": ("营业利润率区间", "Operating Margin Range"),
    "scenario_eligibility": ("情景适用性", "Scenario Eligibility"),
    "evidence_grade": ("证据等级", "Evidence Grade"),
    "evidence_grade_gate": ("证据等级门禁", "Evidence Grade Gate"),
    "dependency_gaps": ("依赖信息缺口", "Dependency Gaps"),
    "dependency_gap": ("依赖缺口", "Dependency Gap"),
    "missing_inputs_and_gaps": ("缺失输入与缺口", "Missing Inputs and Gaps"),
    "market_as_of": ("市场数据截止日", "Market Data As Of"),
    "cash_flow_and_working_capital_quality": ("现金流与营运资金质量", "Cash Flow and Working Capital Quality"),
    "probability_sum": ("概率合计", "Probability Sum"),
    "forecast_horizon_years": ("预测期（年）", "Forecast Horizon (Years)"),
    "focus_scope": ("研究聚焦范围", "Focus Scope"),
    "base_fcf_filed_at": ("基期现金流披露日期", "Base FCF Filing Date"),
    "core_judgment": ("核心判断", "Core Judgment"),
    "assumptions_and_forecasts": ("假设与情景预测", "Assumptions and Forecasts"),
    "governance_and_related_party_oversight": ("公司治理与关联交易监督", "Governance and Related-Party Oversight"),
    "assumption_status": ("假设状态", "Assumption Status"),
    "per_share_status": ("每股指标状态", "Per-Share Status"),
    "implied_growth": ("隐含增速", "Implied Growth"),
    "implied_revenue_growth": ("隐含营收增速", "Implied Revenue Growth"),
    "required_growth": ("要求增速", "Required Growth"),
    "required_return": ("要求回报率", "Required Return"),
    "expected_return": ("预期回报率", "Expected Return"),
    "margin_of_safety": ("安全边际", "Margin of Safety"),
    "wacc": ("加权平均资本成本（WACC）", "WACC"),
    "trigger": ("触发条件", "Trigger"),
    "status": ("状态", "Status"),
    "price": ("股价", "Price"),
    "valuation": ("估值", "Valuation"),
    "valuation_range": ("估值区间", "Valuation Range"),
    "market_cap": ("总市值", "Market Cap"),
    "enterprise_value": ("企业价值", "Enterprise Value"),
    "current_price": ("当前股价", "Current Price"),
    "share_price": ("股价", "Share Price"),
    "as_of": ("统计截至日", "As Of"),
    "facts": ("事实依据", "Facts"),
    "calculations": ("计算依据", "Calculations"),
    "inferences": ("推论依据", "Inferences"),
}
_FIELD_LABELS_HANT = {
    "concept": "財務概念", "fiscal_year": "財年", "fiscal_period": "報告期間",
    "end_date": "期間截止日", "scope": "報表口徑", "entity": "報告主體", "market": "市場",
    "numerator": "分子", "denominator": "分母", "previous": "比較期間", "formula": "計算公式",
    "inputs": "計算依據", "detail": "詳細分析", "capital_expenditure": "資本開支",
    "operating_cash_flow": "經營現金流", "base_fcf_period": "現金流基期",
    "base_free_cash_flow": "基期自由現金流", "cash_flow_basis": "現金流口徑",
    "liquidity_inventory_and_liabilities": "流動性、存貨與負債", "revenue_mix_and_channels": "收入結構與渠道",
    "moat_durability_and_erosion_vectors": "競爭優勢持續性與侵蝕因素", "key_counterarguments": "主要反方觀點",
    "reporting_framework": "報告依據", "scenario_and_epistemic_discipline": "情景假設與認知邊界",
    "valuation_policy": "估值方法與邊界",
    "fcf_growth": "自由現金流增速", "implied_fcf_growth": "隱含自由現金流增速",
    "equity_value": "權益價值", "equity_market_value": "權益市值", "currency": "幣種",
    "discount_rate": "折現率", "terminal_growth": "終值增長率", "terminal_growth_rate": "終值增長率",
    "horizon_years": "預測期限（年）",
    "management_and_capital_allocation": "管理層與資本配置", "existing_growth_engines": "現有增長引擎",
    "industry_changes_and_value_allocation": "行業變化與價值分配", "source_risk_review": "原件風險初讀", "valuation_and_sensitivity": "估值與敏感性",
    "evidence_and_methodology": "證據與研究方法", "management": "管理層", "capital_allocation": "資本配置",
    "industry_changes": "行業變化", "value_allocation": "價值分配", "methodology": "研究方法",
    "limitations": "研究限制", "sensitivity": "敏感性分析", "applicability": "適用性", "reason": "說明",
    "summary": "摘要", "analysis": "分析", "claims": "主要結論", "unknowns": "資訊缺口",
    "possible_moats": "潛在護城河", "risks": "主要風險", "conclusion": "結論",
    "description": "說明", "durability": "持續性",
    "extensions": "補充分析", "field": "分析類型", "context": "情境上下文",
    "name": "名稱", "cagr": "複合增速", "market_assumption": "市場假設",
    "sensitivity_note": "敏感性說明", "revenue_path": "收入路徑",
    "evidence_basis": "證據基礎", "value": "數值", "current": "當前值",
    "required": "要求值", "unit": "單位",
    "strengths": "優勢", "concerns": "關注事項", "opportunities": "增長機會",
    "leading_indicators": "領先指標", "invalidation_conditions": "失效條件",
    "counterargument": "反方觀點", "severity": "嚴重程度", "title": "標題",
    "confidence": "信心程度", "text": "結論", "kind": "類型",
    "evidence_count": "有效引用數",
    "supporting_evidence_count": "支持證據數",
    "contradicting_evidence_count": "反證數",
    "assets": "資產總額", "liabilities": "負債總額",
    "equity": "歸屬於母公司股東權益", "total_equity": "所有者權益合計",
    "financial_analysis": "財務分析", "accounting_risk": "會計風險",
    "information_gaps": "資訊缺口",
    "risk_flags": "風險信號", "benign_explanations": "可能的合理解釋",
    "follow_up_questions": "後續核查問題", "strongest_counterarguments": "核心反方觀點",
    "unsupported_assumptions": "證據不足的假設", "missing_evidence": "缺失證據",
    "scenarios": "情境", "capital_requirements": "資本需求",
    "maturity_stage": "成熟階段", "category": "類別", "mechanism": "增長機制",
    "time_horizon_years": "時間跨度（年）", "argument": "反方論點",
    "assumption": "假設", "assumptions": "關鍵假設", "challenge": "質疑",
    "base": "基準情境", "bear": "悲觀情境", "bull": "樂觀情境",
    "probability": "可能性", "probability_range": "可能性區間",
    "condition": "失效條件", "indicator": "指標", "metric": "指標", "question": "待解問題",
    "revenue_cagr_range": "營收複合增速區間",
    "operating_margin_range": "營業利潤率區間",
    "scenario_eligibility": "情境適用性",
    "evidence_grade": "證據等級",
    "evidence_grade_gate": "證據等級門檻",
    "dependency_gaps": "依賴資訊缺口",
    "dependency_gap": "依賴缺口",
    "missing_inputs_and_gaps": "缺失輸入與缺口",
    "market_as_of": "市場資料截止日",
    "cash_flow_and_working_capital_quality": "現金流與營運資金品質",
    "probability_sum": "機率合計",
    "forecast_horizon_years": "預測期（年）",
    "focus_scope": "研究聚焦範圍",
    "base_fcf_filed_at": "基期現金流揭露日期",
    "core_judgment": "核心判斷",
    "assumptions_and_forecasts": "假設與情境預測",
    "governance_and_related_party_oversight": "公司治理與關係人交易監督",
    "assumption_status": "假設狀態",
    "per_share_status": "每股指標狀態",
    "implied_growth": "隱含增速",
    "implied_revenue_growth": "隱含營收增速",
    "required_growth": "要求增速",
    "required_return": "要求報酬率",
    "expected_return": "預期報酬率",
    "margin_of_safety": "安全邊際",
    "wacc": "加權平均資本成本（WACC）",
    "trigger": "觸發條件",
    "status": "狀態",
    "price": "股價",
    "valuation": "估值",
    "valuation_range": "估值區間",
    "market_cap": "總市值",
    "enterprise_value": "企業價值",
    "current_price": "目前股價",
    "share_price": "股價",
    "as_of": "統計截至日",
    "facts": "事實依據",
    "calculations": "計算依據",
    "inferences": "推論依據",
}

_DISPLAY_VALUES_ZH = {
    "fcfe proxy = operating cash flow - capital expenditure": "股权自由现金流近似值＝经营现金流减资本开支",
    "conditional_policy_grid_not_a_forecast_or_market_price": "条件假设下的敏感性分析，不是预测或市场报价",
    "not_computed_requires_verified_share_count": "尚未计算：需要已核验的股数",
    "calculation": "计算",
    "assumption": "假设",
    "forecast": "预测",
    "risk": "风险",
    "inference": "推论",
    "fact": "事实",
    "opinion": "观点",
    "unknown": "未知",
    "cost_advantage": "成本优势",
    "network_effects": "网络效应",
    "switching_costs": "转换成本",
    "intangible_assets": "无形资产",
    "efficient_scale": "有效规模",
    "brand": "品牌",
    "distribution": "渠道优势",
    "data_advantage": "数据优势",
    "regulatory_advantage": "监管优势",
    "other": "其他",
    "base": "基准",
    "bear": "悲观",
    "bull": "乐观",
}

_DISPLAY_VALUES_EN = {
    "fcfe proxy = operating cash flow - capital expenditure": "FCFE proxy equals operating cash flow less capital expenditure",
    "conditional_policy_grid_not_a_forecast_or_market_price": "Conditional sensitivity analysis, not a forecast or market quotation",
    "not_computed_requires_verified_share_count": "Not calculated: verified share count required",
    "calculation": "Calculation",
    "assumption": "Assumption",
    "forecast": "Forecast",
    "risk": "Risk",
    "inference": "Inference",
    "fact": "Fact",
    "opinion": "Opinion",
    "unknown": "Unknown",
    "cost_advantage": "Cost advantage",
    "network_effects": "Network effects",
    "switching_costs": "Switching costs",
    "intangible_assets": "Intangible assets",
    "efficient_scale": "Efficient scale",
    "brand": "Brand",
    "distribution": "Distribution advantage",
    "data_advantage": "Data advantage",
    "regulatory_advantage": "Regulatory advantage",
    "other": "Other",
    "base": "Base",
    "bear": "Bear",
    "bull": "Bull",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
}


_DISPLAY_VALUES_ZH.update({"high": "高", "medium": "中", "low": "低"})

_DISPLAY_VALUES_HANT = {
    **_DISPLAY_VALUES_ZH,
    "fcfe proxy = operating cash flow - capital expenditure": "股權自由現金流近似值＝經營現金流減資本開支",
    "conditional_policy_grid_not_a_forecast_or_market_price": "條件假設下的敏感性分析，不是預測或市場報價",
    "not_computed_requires_verified_share_count": "尚未計算：需要已核驗的股數",
    "calculation": "計算",
    "assumption": "假設",
    "forecast": "預測",
    "risk": "風險",
    "inference": "推論",
    "fact": "事實",
    "opinion": "觀點",
    "unknown": "未知",
    "cost_advantage": "成本優勢",
    "network_effects": "網絡效應",
    "switching_costs": "轉換成本",
    "intangible_assets": "無形資產",
    "efficient_scale": "有效規模",
    "brand": "品牌",
    "distribution": "渠道優勢",
    "data_advantage": "數據優勢",
    "regulatory_advantage": "監管優勢",
    "other": "其他",
    "base": "基準",
    "bear": "悲觀",
    "bull": "樂觀",
    "high": "高",
    "medium": "中",
    "low": "低",
}


_INTERNAL_ID_RE = re.compile(
    r"(?i)(?:fact|evidence|filing|artifact|run|observation):[A-Za-z0-9_.:/-]+|"
    r"\banalysis:[0-9a-f]{8,64}\b|"
    r"\b[0-9a-f]{8}-[0-9a-f-]{27,}\b|"
    r"(?<![A-Za-z0-9_])@[EF]\d+(?![A-Za-z0-9_])"
)
_INTERNAL_ID_TOKEN_RE = re.compile(
    r"(?i)(?:fact|evidence|filing|artifact|run|observation):[A-Za-z0-9_.:/-]+|"
    r"\banalysis:[0-9a-f]{8,64}\b|"
    r"\b[0-9a-f]{8}-[0-9a-f-]{27,}\b|"
    r"(?<![A-Za-z0-9_])@[EF]\d+(?![A-Za-z0-9_])"
)
_PROTOCOL_VALUE_FIELDS = {
    "kind": {"fact", "calculation", "inference", "assumption", "forecast", "risk", "unknown", "opinion"},
    "severity": {"low", "medium", "high", "critical"},
    "mode": {"synthesized", "staged-fallback", "deterministic-only"},
}
_PATH_VALUE_FIELDS = {
    ("possible_moats", "kind"): {
        "cost_advantage", "network_effects", "switching_costs",
        "intangible_assets", "efficient_scale", "brand", "distribution",
        "data_advantage", "regulatory_advantage", "unknown", "other",
    },
    ("possible_moats", "durability"): {"low", "medium", "high", "unknown"},
}
_NESTED_TYPED_FIELDS = {
    "possible_moats": {"kind", "description", "durability", "summary", "text", "title"},
    "extensions": {"field", "text", "context", "evidence_count"},
}
_TYPED_SECTION_FIELDS = {
    "management_and_capital_allocation": {"summary", "text", "body", "analysis", "conclusion", "management", "capital_allocation", "risks", "limitations", "governance_and_related_party_oversight"},
    "existing_growth_engines": {"summary", "text", "body", "analysis", "conclusion", "mechanism", "risks", "limitations"},
    "industry_changes_and_value_allocation": {"summary", "text", "body", "analysis", "conclusion", "industry_changes", "value_allocation", "risks", "limitations"},
    "source_risk_review": {"summary", "text", "body", "analysis", "conclusion", "risks", "limitations", "information_gaps"},
    "valuation_and_sensitivity": {"summary", "text", "body", "analysis", "conclusion", "valuation", "sensitivity", "assumptions", "limitations", "applicability", "reason", "currency", "discount_rate", "terminal_growth_rate", "horizon_years", "base_fcf_period", "cash_flow_basis", "assumption_status", "per_share_status", "status"},
    "evidence_and_methodology": {"summary", "text", "body", "analysis", "methodology", "limitations", "reporting_framework", "scenario_and_epistemic_discipline"},
    "executive_summary": {"summary", "text", "body", "analysis", "conclusion"},
    "claims": {"text", "conclusion", "argument", "kind", "confidence", "title", "text_format_warning"},
    "business_model": {"summary", "body", "analysis", "conclusion", "possible_moats", "risks", "unknowns", "strengths", "concerns", "management_and_capital_allocation", "existing_growth_engines", "revenue_mix_and_channels"},
    "financial_quality": {"summary", "body", "analysis", "conclusion", "financial_analysis", "accounting_risk", "strengths", "concerns", "risks", "unknowns", "risk_flags", "benign_explanations", "follow_up_questions", "cash_flow_and_working_capital_quality"},
    "balance_sheet": {"summary", "body", "analysis", "conclusion", "strengths", "concerns", "risks", "unknowns", "risk_flags", "benign_explanations", "follow_up_questions", "assets", "liabilities", "equity", "total_equity", "liquidity_inventory_and_liabilities"},
    "competitive_position": {"summary", "body", "analysis", "conclusion", "possible_moats", "strengths", "concerns", "risks", "unknowns", "moat_durability_and_erosion_vectors"},
    "counterarguments": {"title", "counterargument", "argument", "text", "body", "severity", "confidence", "strongest_counterarguments", "key_counterarguments", "unsupported_assumptions", "missing_evidence", "claims"},
    "invalidation_conditions": {"title", "condition", "text", "body", "trigger", "confidence"},
    "leading_indicators": {"title", "indicator", "metric", "text", "body", "confidence"},
    "unresolved_questions": {"title", "question", "text", "body", "confidence"},
    "scenarios": {"summary", "body", "analysis", "conclusion", "base", "bear", "bull", "name", "cagr", "probability", "probability_range", "revenue_cagr_range", "operating_margin_range", "assumptions", "text", "extensions"},
    "thesis": {"summary", "body", "analysis", "conclusion", "text", "claims", "assumptions", "confidence", "core_judgment"},
    "implied_expectations": {
        "summary", "body", "analysis", "conclusion", "text", "assumptions", "scenarios",
        "current_price", "share_price", "market_cap", "enterprise_value", "equity_value", "equity_market_value",
        "currency", "as_of", "valuation", "valuation_range", "implied_growth",
        "implied_revenue_growth", "required_growth", "required_return", "expected_return",
        "revenue_cagr_range", "operating_margin_range", "probability", "probability_range",
        "discount_rate", "wacc", "terminal_growth_rate", "margin_of_safety", "formula",
        "source", "evidence", "confidence", "metrics",
        "horizon_years", "market_assumption", "sensitivity_note", "unit", "value", "current", "required",
        "valuation_and_sensitivity", "base_fcf_period", "cash_flow_basis", "market_as_of", "price", "status",
    },
}


def typed_section_fields(section: str) -> frozenset[str]:
    """Return the declared top-level fields for a report section."""

    return frozenset(_TYPED_SECTION_FIELDS.get(section, ()))
_REQUIRED_QUALITATIVE_SECTIONS = (
    "executive_summary",
    "claims",
    "business_model",
    "financial_quality",
    "balance_sheet",
    "competitive_position",
    "growth_opportunities",
    "counterarguments",
    "scenarios",
    "thesis",
    "invalidation_conditions",
    "leading_indicators",
    "unresolved_questions",
)
_MISSING = object()
_EXTENSION_PROSE_FIELDS = frozenset({
    "mechanism", "analysis", "explanation", "detail", "summary", "reason", "description",
    "evidence_basis", "limitations", "assumptions", "context", "findings",
})


def _safe_extension_field(name: str, allowed: Any = None, *, root: bool = False) -> bool:
    normalized = name.casefold().strip()
    if (not name.strip()
            or normalized.startswith("_")
            or normalized in _INTERNAL_FIELDS
            or metadata_field(normalized)
            or (root and normalized in _REPORT_FIELDS.union(_FIELD_LABELS)
                and (allowed is None or normalized not in _EXTENSION_PROSE_FIELDS))
            or (root and allowed is not None and name in allowed)
            or _EXTENSION_SECRET_FIELD_RE.search(name)):
        return False
    return True


def _extension_path_label(parts: tuple[str, ...]) -> str:
    labels: list[str] = []
    for part in parts:
        if part.startswith("[") and labels:
            labels[-1] += part
        else:
            labels.append(re.sub(r"[_-]+", " ", part).strip())
    return " › ".join(label for label in labels if label)


def _extension_omissions(
    value: Any,
    path: str,
    *,
    depth: int = 0,
    parent_key: str | None = None,
    container_key: str | None = None,
) -> tuple[str, ...]:
    """Locate nested extension values that cannot safely become prose.

    Unknown numeric/boolean values are deliberately not projected as trusted
    analysis. Their exact paths remain visible to report diagnostics. The
    depth limit protects recursive rendering and is likewise diagnostic, not a
    silent truncation.
    """
    if depth > _EXTENSION_MAX_DEPTH:
        return (path,)
    if isinstance(value, dict):
        omitted: list[str] = []
        for key, child in value.items():
            name = str(key)
            if not _safe_extension_field(name):
                if (metadata_field(name) and name not in ROOT_METADATA_FIELDS
                        and not name.startswith("_") and not _EXTENSION_SECRET_FIELD_RE.search(name)):
                    omitted.append(f"{path}.{name}" if path else name)
                continue
            child_path = f"{path}.{name}" if path else name
            omitted.extend(_extension_omissions(
                child,
                child_path,
                depth=depth + 1,
                parent_key=name,
                container_key=container_key,
            ))
        return tuple(omitted)
    if isinstance(value, (list, tuple)):
        omitted = []
        for index, child in enumerate(value):
            omitted.extend(_extension_omissions(
                child,
                f"{path}[{index}]",
                depth=depth + 1,
                parent_key=f"[{index}]",
                container_key=container_key,
            ))
        return tuple(omitted)
    if isinstance(value, str):
        projected = _project_scalar(value, parent_key=parent_key, container_key=container_key)
        return () if isinstance(projected, str) and projected.strip() else (path,)
    return (path,)


def _project_extension_records(
    name: str,
    value: Any,
    *,
    context: str,
    evidence_count: int,
    container_key: str | None,
    available_evidence: set[str] | None,
) -> list[dict[str, Any]]:
    """Flatten safe nested professional prose into renderer-readable paths."""
    records: list[dict[str, Any]] = []

    def visit(
        child: Any,
        parts: tuple[str, ...],
        *,
        depth: int,
        local_context: str,
        local_evidence_count: int,
    ) -> None:
        path = _extension_path_label(parts)
        if depth > _EXTENSION_MAX_DEPTH:
            record: dict[str, Any] = {
                "field": path,
                "text": "Additional nested analysis is pending review; the original candidate was retained but could not be projected past the safe nesting limit.",
            }
            if local_context:
                record["context"] = local_context
            if local_evidence_count:
                record["evidence_count"] = local_evidence_count
            records.append(record)
            return
        if isinstance(child, dict):
            nested_context = _extension_context(child, parts[-1] if parts else None) or local_context
            nested_evidence_count = local_evidence_count
            references = child.get("evidence_ids")
            if isinstance(references, (list, tuple)) and available_evidence is not None:
                nested_evidence_count = max(
                    nested_evidence_count,
                    len({str(item).strip() for item in references if str(item).strip() in available_evidence}),
                )
            for key, item in child.items():
                key_name = str(key)
                if not _safe_extension_field(key_name):
                    continue
                visit(
                    item,
                    (*parts, key_name),
                    depth=depth + 1,
                    local_context=nested_context,
                    local_evidence_count=nested_evidence_count,
                )
            return
        if isinstance(child, (list, tuple)):
            for index, item in enumerate(child):
                visit(
                    item,
                    (*parts, f"[{index}]"),
                    depth=depth + 1,
                    local_context=local_context,
                    local_evidence_count=local_evidence_count,
                )
            return
        if not isinstance(child, str) or not child.strip():
            return
        cleaned = _project_scalar(
            child, parent_key=parts[-1] if parts else name, container_key=container_key
        )
        if not isinstance(cleaned, str) or not cleaned.strip():
            return
        record = {"field": path, "text": cleaned.strip()}
        if local_context:
            record["context"] = local_context
        if local_evidence_count:
            record["evidence_count"] = local_evidence_count
        records.append(record)

    visit(value, (name,), depth=0, local_context=context, local_evidence_count=evidence_count)
    return records


def _extension_context(value: dict[str, Any], parent_key: str | None) -> str:
    for key in ("name", "title", "summary"):
        item = value.get(key)
        if isinstance(item, str) and item.strip() and len(item) <= 512:
            return item.strip()
    if parent_key in {"base", "bear", "bull"}:
        return parent_key
    return ""


def resolve_report_identity(
    artifacts: list[dict[str, Any]],
    *,
    explicit_name: str = "",
) -> dict[str, str]:
    """Resolve one canonical company identity for every report renderer."""

    identity: dict[str, str] = {
        "name": str(explicit_name or "").strip(),
        "ticker": "",
        "market": "",
        "exchange": "",
        "cik": "",
    }
    candidates: list[dict[str, Any]] = []
    for artifact in reversed(artifacts):
        if not isinstance(artifact, dict):
            continue
        content = artifact.get("content")
        if not isinstance(content, dict):
            continue
        company = content.get("company")
        if isinstance(company, dict):
            candidates.append(company)
        if artifact.get("artifact_type") == "verified-research-dossier":
            legacy = content.get("issuer")
            if isinstance(legacy, dict):
                candidates.append(legacy)
    for candidate in candidates:
        for key in identity:
            if key == "name" and identity[key]:
                continue
            value = str(candidate.get(key) or "").strip()
            if value and not identity[key]:
                identity[key] = value
        if identity["name"] and identity["ticker"]:
            break
    return identity


def report_identity_title(
    artifacts: list[dict[str, Any]],
    language: str,
    *,
    explicit_name: str = "",
) -> str:
    identity = resolve_report_identity(artifacts, explicit_name=explicit_name)
    name = identity["name"]
    ticker = identity["ticker"]
    if name:
        return f"{name} · {ticker}" if ticker and ticker not in name else name
    locale = normalize_language(language)
    return (
        "Company Research Report"
        if locale == EN
        else "公司研究報告"
        if locale == ZH_HANT
        else "公司研究报告"
    )


def _project_scalar(
    value: Any,
    *,
    parent_key: str | None,
    container_key: str | None = None,
) -> Any:
    if isinstance(value, str):
        allowed = _PATH_VALUE_FIELDS.get(
            (container_key or "", parent_key or ""),
            _PROTOCOL_VALUE_FIELDS.get(parent_key or ""),
        )
        if allowed is not None and value.casefold().strip() not in allowed:
            if container_key in _NESTED_TYPED_FIELDS and parent_key in {"kind", "durability"}:
                return "unknown"
            return _MISSING
        def remove_id_group(match: re.Match[str]) -> str:
            parts = [part.strip() for part in match.group(1).split(",")]
            return "" if parts and all(_INTERNAL_ID_TOKEN_RE.fullmatch(part) for part in parts) else match.group(0)

        cleaned = re.sub(r"\[([^\[\]]+)\]", remove_id_group, value)
        cleaned = _INTERNAL_ID_RE.sub("", cleaned)
        cleaned = re.sub(r"\[\s*(?:,\s*)+\]", "", cleaned)
        # Removing a private citation token can leave only its punctuation
        # inside the surrounding parentheses, e.g. ``(filing:id, )``.
        cleaned = re.sub(r"[\(（]\s*[,，;；、]*\s*[\)）]", "", cleaned)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if not cleaned or re.fullmatch(r"[,，;；、.。:：\s-]+", cleaned):
            return _MISSING
        return cleaned
    return value


def claim_body_text(value: Any) -> tuple[str | None, bool]:
    """Return only contract-valid claim text; never guess from malformed data."""

    if isinstance(value, str):
        text = value.strip()
        return (text or None), False
    return None, value is not None


def claim_text_format_notice(language: str) -> str:
    locale = normalize_language(language)
    return (
        "One or more conclusion text fields had an invalid type and were not displayed; retry synthesis to regenerate them."
        if locale == EN
        else "部分主要結論的正文欄位類型錯誤，內容未顯示；請重試綜合階段以重新產生。"
        if locale == ZH_HANT
        else "部分主要结论的正文文本字段类型错误，内容未显示；请重试综合阶段重新生成。"
    )


def _project_value(
    value: Any,
    *,
    parent_key: str | None = None,
    container_key: str | None = None,
    root_section: str | None = None,
    available_evidence: set[str] | None = None,
) -> Any:
    root_section = root_section or parent_key
    if isinstance(value, dict):
        # Identity/provenance metadata on a claim must never be inferred as
        # prose.  The previous extensible-field fallback appended unknown
        # strings (company, concept, period, unit) to ``text`` and changed a
        # valid string into a list that the strict renderer then rejected.
        if root_section == "claims" and not isinstance(value.get("text"), str):
            body_text, malformed_body = claim_body_text(value.get("body"))
            if body_text:
                value = {**value, "text": body_text}
            elif malformed_body:
                value = {**value, "text_format_warning": True}
        if root_section == "claims" and isinstance(value.get("text"), (list, tuple)):
            normalized_claim = dict(value)
            body_text, malformed = claim_body_text(value.get("text"))
            if body_text:
                normalized_claim["text"] = body_text
            else:
                normalized_claim.pop("text", None)
            if malformed:
                normalized_claim["text_format_warning"] = True
                _LOGGER.warning("report_projection_malformed_claim_text")
            value = normalized_claim
        allowed = _NESTED_TYPED_FIELDS.get(
            parent_key or "", _TYPED_SECTION_FIELDS.get(parent_key or "")
        )
        extension_source: dict[str, Any] = value
        if root_section == "scenarios":
            extension_source, _metadata, _diagnostics = response_parts(value)
        projected: dict[str, Any] = {}
        extensible_nested_expectations = root_section == "implied_expectations"
        unknown_evidence = {
            str(item).strip()
            for item in value.get("unknown_evidence_ids", [])
            if str(item).strip()
        } if isinstance(value.get("unknown_evidence_ids"), list) else set()
        for evidence_field, count_field in (
            ("supporting_evidence_ids", "supporting_evidence_count"),
            ("contradicting_evidence_ids", "contradicting_evidence_count"),
        ):
            evidence_ids = value.get(evidence_field)
            if isinstance(evidence_ids, list):
                projected[count_field] = len(
                    {
                        str(item).strip()
                        for item in evidence_ids
                        if str(item).strip()
                        and str(item).strip() not in unknown_evidence
                        and available_evidence is not None
                        and str(item).strip() in available_evidence
                    }
                )
        evidence_ids = value.get("evidence_ids")
        if isinstance(evidence_ids, list) and available_evidence is not None:
            projected["evidence_count"] = len(
                {
                    str(item).strip()
                    for item in evidence_ids
                    if str(item).strip() in available_evidence
                }
            )
        extensions = []
        if root_section in _TYPED_SECTION_FIELDS:
            context = _extension_context(extension_source, parent_key)
            evidence_references = set()
            for evidence_field in (
                "evidence_ids", "supporting_evidence_ids", "contradicting_evidence_ids"
            ):
                references = extension_source.get(evidence_field)
                if isinstance(references, (list, tuple)) and available_evidence is not None:
                    evidence_references.update(
                        str(item).strip() for item in references
                        if str(item).strip() in available_evidence
                    )
            for name, child in extension_source.items():
                field_name = str(name)
                if not _safe_extension_field(field_name, allowed, root=True):
                    continue
                if metadata_field(field_name):
                    continue
                if not isinstance(child, (str, dict, list, tuple)):
                    continue
                extensions.extend(
                    _project_extension_records(
                        field_name,
                        child,
                        context=context,
                        evidence_count=len(evidence_references),
                        container_key=parent_key,
                        available_evidence=available_evidence,
                    )
                )
            if extensions:
                projected["extensions"] = extensions

        for key, child in extension_source.items():
            name = str(key)
            # Evidence counts are derived above from registered evidence IDs;
            # never copy model-supplied count values back over that result.
            if name in {"supporting_evidence_count", "contradicting_evidence_count"}:
                continue
            if (
                name in _INTERNAL_FIELDS
                or name.startswith("_")
                or (root_section == "scenarios" and name in ROOT_METADATA_FIELDS)
                or (
                    name not in _REPORT_FIELDS.union(_FIELD_LABELS)
                    and not (allowed is not None and name in allowed)
                    and not (
                        extensible_nested_expectations
                        and isinstance(child, (dict, list, tuple))
                    )
                )
                or (
                    allowed is not None
                    and name not in allowed
                    and not (
                        extensible_nested_expectations
                        and isinstance(child, (dict, list, tuple))
                    )
                )
            ):
                continue
            item = _project_value(
                child,
                parent_key=name,
                container_key=parent_key,
                root_section=root_section,
                available_evidence=available_evidence,
            )
            if item is not _MISSING:
                projected[name] = item
        return projected
    if isinstance(value, list):
        return [
            item
            for item in (
                _project_value(
                    item, parent_key=parent_key, container_key=container_key,
                    root_section=root_section,
                    available_evidence=available_evidence,
                )
                for item in value
            )
            if item is not _MISSING
        ]
    if isinstance(value, tuple):
        return tuple(
            item
            for item in (
                _project_value(
                    item, parent_key=parent_key, container_key=container_key,
                    root_section=root_section,
                    available_evidence=available_evidence,
                )
                for item in value
            )
            if item is not _MISSING
        )
    return _project_scalar(
        value, parent_key=parent_key, container_key=container_key
    )


def project_report_value(
    value: Any,
    *,
    include_technical: bool,
    section: str | None = None,
    available_evidence: set[str] | None = None,
) -> Any:
    """Return a presentation-safe view without mutating stored research artifacts."""
    if not include_technical:
        value = normalize_content_aliases(value, claim=section == "claims")

    if not include_technical:
        drift = project_report_diagnostics(value)
        if drift:
            _LOGGER.warning(
                "report_projection_schema_drift",
                extra={"unknown_paths": [item[:160] for item in drift[:128]], "path_count": len(drift)},
            )

    if include_technical:
        return value
    if section and isinstance(value, dict) and section in value:
        return {
            section: _project_value(
                value[section],
                parent_key=section,
                root_section=section,
                available_evidence=available_evidence,
            )
        }
    return _project_value(
        value, parent_key=section, root_section=section,
        available_evidence=available_evidence
    )


_PERCENT_FIELDS = frozenset(
    {
        "probability", "growth_rate", "revenue_growth", "revenue_cagr",
        "revenue_cagr_rate", "operating_margin", "operating_margin_rate",
        "discount_rate", "wacc", "terminal_growth_rate", "implied_growth",
        "implied_revenue_growth", "required_growth", "required_return",
        "expected_return", "margin_of_safety", "gross_margin", "net_margin",
        "reported_roe", "return_on_equity", "roe",
        "cagr", "fcf_growth", "implied_fcf_growth", "terminal_growth",
    }
)
_PERCENT_RANGE_FIELDS = frozenset(
    {"probability_range", "revenue_cagr_range", "operating_margin_range"}
)
MONEY_FIELDS = frozenset({"equity_value", "equity_market_value", "market_cap", "enterprise_value"})


def format_report_semantic_value(value: Any, field: str | None, currency: str | None = None) -> str | None:
    """Format declared fractional rates/ranges without exposing raw decimals."""
    normalized_field = str(field or "").casefold()

    def percentage(item: Any) -> str | None:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        numeric = float(item)
        if not math.isfinite(numeric):
            return None
        rendered = f"{numeric * 100:.1f}".rstrip("0").rstrip(".")
        return f"{rendered}%"

    if normalized_field in _PERCENT_RANGE_FIELDS and isinstance(value, (list, tuple)):
        if len(value) == 2:
            left, right = percentage(value[0]), percentage(value[1])
            if left is not None and right is not None:
                return f"{left}–{right}"
    if normalized_field in _PERCENT_FIELDS:
        return percentage(value)
    if (normalized_field in MONEY_FIELDS
            and isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency)
            and not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value)):
        return format_money(value, currency)
    return None


def normalize_report_sections(value: Any, language: str) -> dict[str, Any]:
    """Normalize legacy/partial synthesis into one section-aware view.

    This function does not invent qualitative conclusions. Missing sections
    receive an explicit localized capability/evidence notice so a partially
    valid synthesis cannot silently erase whole report areas.
    """

    report = normalize_content_aliases(value) if isinstance(value, dict) else {}
    if value not in (None, "") and not isinstance(value, dict):
        report["executive_summary"] = value
    narrative = report.pop("narrative", None)
    if narrative and not report.get("executive_summary"):
        report["executive_summary"] = narrative
    business = report.get("business_model")
    if isinstance(business, dict):
        business = dict(business)
        embedded_claims = business.pop("claims", None)
        if embedded_claims and not report.get("claims"):
            report["claims"] = embedded_claims
        report["business_model"] = business
    if report.get("unknowns") and not report.get("unresolved_questions"):
        report["unresolved_questions"] = report.get("unknowns")
    # Agent versions have used both a direct list and a typed object for the
    # opposing-views section. Canonicalise aliases once at the projection seam
    # so Markdown, HTML and the desktop renderer cannot silently disagree.
    counter = report.get("counterarguments")
    if isinstance(counter, dict):
        counter = dict(counter)
        aliases = {
            "counterarguments": "strongest_counterarguments",
            "strongest_arguments_against": "strongest_counterarguments",
            "unsupported": "unsupported_assumptions",
            "evidence_gaps": "missing_evidence",
        }
        for alias, canonical in aliases.items():
            if counter.get(canonical) in (None, "", [], {}) and counter.get(alias) not in (None, "", [], {}):
                counter[canonical] = counter[alias]
            counter.pop(alias, None)
        report["counterarguments"] = counter
    locale = normalize_language(language)
    missing = (
        "This section was not returned with verifiable content in the current research stage."
        if locale == EN
        else "本研究階段未返回可驗證的此章節內容。"
        if locale == ZH_HANT
        else "当前研究阶段未返回可验证的此章节内容。"
    )
    for key in _REQUIRED_QUALITATIVE_SECTIONS:
        if report.get(key) in (None, "", [], {}):
            report[key] = missing
    return report


def report_field_label(key: object, language: str) -> str:
    normalized = str(key)
    label = _FIELD_LABELS.get(normalized)
    if label:
        locale = normalize_language(language)
        return label[1] if locale == EN else _FIELD_LABELS_HANT.get(normalized, label[0]) if locale == ZH_HANT else label[0]
    # Never expose an unrecognized protocol key (for example ``severity`` in
    # an older payload) as a raw identifier in user-facing reports.  The
    # diagnostics helper below retains the path for technical inspection.
    return "Other" if normalize_language(language) == EN else "其他"


def project_report_diagnostics(value: Any, *, include_technical: bool = False) -> tuple[str, ...]:
    """Return unknown presentation-key paths without leaking them to users."""

    if include_technical:
        return ()
    unknown: list[str] = []

    def walk(
        item: Any,
        path: str,
        *,
        root_section: str = "",
        parent_key: str = "",
        section_depth: int = 0,
    ) -> None:
        if isinstance(item, dict):
            allowed = _NESTED_TYPED_FIELDS.get(
                parent_key, _TYPED_SECTION_FIELDS.get(parent_key)
            )
            for key, child in item.items():
                name = str(key)
                if name in _INTERNAL_FIELDS or name in ROOT_METADATA_FIELDS or name.startswith("_"):
                    continue
                child_path = f"{path}.{name}" if path else name
                section = root_section or (name if name in _TYPED_SECTION_FIELDS else "")
                if not root_section and section:
                    walk(
                        child,
                        child_path,
                        root_section=section,
                        parent_key=section,
                        section_depth=0,
                    )
                    continue
                nested_extension = bool(
                    root_section in _TYPED_SECTION_FIELDS
                    and root_section != "claims"
                    and name not in _INTERNAL_FIELDS
                    and name not in ROOT_METADATA_FIELDS
                    and not name.startswith("_")
                    and not _EXTENSION_SECRET_FIELD_RE.search(name)
                    and (
                        name not in _REPORT_FIELDS.union(_FIELD_LABELS)
                        or (allowed is not None and name not in allowed)
                    )
                    and not (allowed is not None and name in allowed)
                )
                if nested_extension:
                    if (
                        _safe_extension_field(name, allowed, root=True)
                        and isinstance(child, (str, dict, list, tuple))
                    ):
                        unknown.extend(_extension_omissions(
                            child,
                            child_path,
                            parent_key=name,
                            container_key=root_section,
                        ))
                    else:
                        unknown.append(child_path)
                    continue
                if (
                    name not in _INTERNAL_FIELDS
                    and name not in ROOT_METADATA_FIELDS
                    and not name.startswith("_")
                    and not (
                        root_section in _TYPED_SECTION_FIELDS
                        and _EXTENSION_SECRET_FIELD_RE.search(name)
                    )
                    and name not in _FIELD_LABELS
                    and name not in _REPORT_FIELDS
                ):
                    unknown.append(child_path)
                walk(
                    child,
                    child_path,
                    root_section=root_section,
                    parent_key=name,
                    section_depth=section_depth + 1 if root_section else section_depth,
                )
        elif isinstance(item, (list, tuple)):
            for index, child in enumerate(item):
                walk(
                    child,
                    f"{path}[{index}]",
                    root_section=root_section,
                    parent_key=parent_key,
                    section_depth=section_depth,
                )

    walk(value, "")
    return tuple(unknown)


def report_display_value(value: str, language: str) -> str:
    locale = normalize_language(language)
    # Translate only host protocol paths, not the financial sentence around
    # them. The original proof body remains immutable in its saved artifact.
    names = {"growth_opportunities": ("增长机会研究", "增長機會研究", "growth research"),
        "counter_analysis": ("反方分析", "反方分析", "counter-analysis"),
        "research_dossier": ("已完成的基础研究", "已完成的基礎研究", "completed base research"),
        "forecast": ("经营情景研究", "經營情景研究", "operating-scenario research")}
    offset = 2 if locale == EN else 1 if locale == ZH_HANT else 0
    value = re.sub(
        r"(?<![A-Za-z0-9_])prior_artifacts\.(growth_opportunities|counter_analysis|research_dossier|forecast)(?![A-Za-z0-9_])",
        lambda match: names[match[1]][offset],
        value,
    )
    labels = {"needs_action": ("需处理", "需處理", "action required"),
              "material_gap": ("证据缺口", "證據缺口", "evidence gap"),
              "financial-analyst": ("基础财务分析", "基礎財務分析", "financial analysis"),
              "accounting-risk-analyst": ("会计风险分析", "會計風險分析", "accounting risk analysis"),
              "business-analyst": ("商业模式分析", "商業模式分析", "business model analysis"),
              "source-risk-analysis": ("原始披露风险分析", "原始披露風險分析", "disclosure risk analysis"),
              "source-industry-analysis": ("原始披露行业分析", "原始披露行業分析", "disclosure-based industry analysis"),
              "growth-opportunities": ("增长机会研究", "增長機會研究", "growth opportunities research"),
              "counter-analysis": ("反方分析", "反方分析", "counteranalysis"),
              "forecast-scenarios": ("情景分析", "情景分析", "scenario analysis"),
              "READY_WITH_WARNINGS": ("已接纳部分财务数据", "已接納部分財務資料", "partial financial data available")}
    value = re.sub(r"(?<![A-Za-z0-9_-])(?:" + "|".join(map(re.escape, labels)) + r")(?![A-Za-z0-9_-])",
                   lambda match: labels[match[0]][offset], value)
    value = re.sub(
        r"(?<![A-Za-z0-9_])prior_artifacts\.base_analyses(?:\.[A-Za-z0-9_-]+)?(?![A-Za-z0-9_])",
        names["research_dossier"][offset],
        value,
    )
    value = re.sub(r"(?<![A-Za-z0-9_])@[EF]\d+(?![A-Za-z0-9_])", "", value)
    value = re.sub(r"(?i)\[\s*analysis:[0-9a-f]{8,64}\s*\]|\banalysis:[0-9a-f]{8,64}\b", "", value)
    value = re.sub(r"[\(（]\s*[,，;；、]*\s*[\)）]", "", value)
    value = re.sub(r"[ \t]{2,}", " ", value).strip()
    if locale == EN:
        return _DISPLAY_VALUES_EN.get(value.casefold().strip(), value)
    if locale == ZH_HANT:
        return _DISPLAY_VALUES_HANT.get(value.casefold().strip(), value)
    return _DISPLAY_VALUES_ZH.get(value.casefold().strip(), value)
