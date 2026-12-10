import { useEffect, useRef, useState, type CSSProperties } from "react";
import {
  Braces,
  Clock3,
  Download,
  Maximize2,
  Minimize2,
  RefreshCw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { exportFinancialDiagnostics, exportResearchDiagnostics, exportResearchReport, getFinancialDiagnostics, getResearchDiagnostics, getResearchReport, listConfiguredModels } from "../../backend";
import type { ConfiguredModelSummary, ModelSelection, RecoveryStageTarget, ResearchReport } from "../../types";
import { modelEligibility } from "../../modelEligibility";
import { BudgetGapApproval } from "../research/BudgetGapApproval";

type ReportCopy = {
  report: string;
  researchRun: string;
  reportDisclaimer: string;
  reportTools: string;
  enterFocus: string;
  exitFocus: string;
  zoomIn: string;
  zoomOut: string;
  showTechnical: string;
  hideTechnical: string;
  loadingTechnical: string;
  technicalFailed: string;
  exportReport: string;
  exportingReport: string;
  exportedReport: string;
  exportFailed: string;
  retryModelStages: string;
  retryingModelStages: string;
  retryModelStagesSucceeded: string;
  retryModelStagesFailed: string;
  retrySynthesis: string;
  retryingSynthesis: string;
  retrySynthesisSucceeded: string;
  retrySynthesisFailed: string;
  synthesisCapacityTitle: string;
  synthesisCapacityBody: string;
  synthesisCapacityModel: string;
  synthesisCapacityRetry: string;
  synthesisCapacityNoModels: string;
  synthesisCapacityConfigure: string;
  recoveryTitle: string;
  recoveryBody: string;
  recoveryResumeTitle: string;
  recoveryResumeBody: string;
  recoveryResumeAction: string;
  recoveryModel: string;
  recoveryRetry: string;
  recoveryUnknownWarning: string;
  recoveryConfirmNewAttempt: string;
  recoveryCooldown: string;
  recoveryNoModels: string;
  retryRecovery: string;
  retryRecoverySucceeded: string;
  retryRecoveryFailed: string;
  retryGrowth: string;
  retryingGrowth: string;
  retryGrowthSucceeded: string;
  retryGrowthFailed: string;
  financialEvidenceStatus: string;
  financialComplete: string;
  financialAnnualEvidence: string;
  financialInterimEvidence: string;
  financialInterimPending: string;
  financialIncomplete: string;
  financialMissingPeriods: string;
  financialAttempts: string;
  financialModelBoundary: string;
  financialRuntimeRepairGuidance: string;
  financialPeriodAnnual: string;
  financialPeriodHalfYear: string;
  financialPeriodSecondHalf: string;
  financialPeriodQuarter: string;
  financialUnknownPeriod: string;
  financialAccessionDetails: string;
  revalidateSaved: string;
  revalidateSavedBody: string;
  retryFinancials: string;
  retryingFinancials: string;
  retryFinancialsSucceeded: string;
  retryFinancialsFailed: string;
  financialRetryPartial: string;
  financialPartialResearchAvailable: string;
  financialMetricLabels: Record<string, string>;
  financialReportRefreshFailed: string;
  refreshFinancialReport: string;
  refreshingFinancialReport: string;
  refreshFinancialReportSucceeded: string;
  refreshFinancialReportFailed: string;
  financialStageStatus: string;
  financialStageDownload: string;
  financialStageLocalReading: string;
  financialStageValidation: string;
  financialStageProjection: string;
  financialStageRefresh: string;
  financialStageDone: string;
  financialStagePartial: string;
  financialStageFailed: string;
  financialStagePending: string;
  rebuildFinancials: string;
  rebuildFinancialsConfirm: string;
  financialSnapshotStale: string;
  financialRecoveryDiagnostics: string;
  financialNextAction: string;
  financialExportDiagnostics: string;
  financialDiagnosticsExported: string;
  financialDiagnosticsFailed: string;
  researchExportDiagnostics: string;
  researchDiagnosticsExported: string;
  researchDiagnosticsFailed: string;
  financialFailedReports: string;
  financialFailedFields: string;
  financialFailedStage: string;
  financialConfigureCloud: string;
  localStructureConfigure: string;
  localStructureConfigureBody: string;
  financialConsentRequired: string;
  financialErrorGeneric: string;
  financialErrorIntegrity: string;
  financialErrorConfiguration: string;
  partialReport: string;
  reportReadinessComplete: string;
  reportReadinessPartial: string;
  reportReadinessActionRequired: string;
  reportReadinessFailed: string;
  reportReadinessMissingSections: string;
  reportReadinessMissingStages: string;
  reportReadinessRecovery: string;
  reportRecoveryReviewDiagnostics: string;
  reportRecoveryResumeStages: string;
  reportRecoveryCompleteSections: string;
  reportNoSubstantiveContent: string;
  reportResearchInProgress: string;
  reportMaterialsReadyContinue: string;
  reportSectionLabels: Record<string, string>;
  reportStageLabels: Record<string, string>;
  listingCurrency: string;
  reportingCurrency: string;
  currencyUnconfirmed: string;
  sameCurrency: string;
};

type FocusState = "normal" | "focused" | "closing";
type ExportState = "idle" | "exporting" | "exported" | "failed";
type RetryState = "idle" | "retrying" | "succeeded" | "failed";
type RetryTarget = RecoveryStageTarget | "financials" | "rebuild-financials" | "financial-report";

const MIN_ZOOM = 0.9;
const MAX_ZOOM = 1.3;
const ZOOM_STEP = 0.1;
const FOCUS_EXIT_MS = 140;

function nextZoom(current: number, delta: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Number((current + delta).toFixed(1))));
}

export function stripReportPreamble(markdown: string, company?: string, ticker?: string): string {
  const lines = markdown.split(/\r?\n/);
  if (company && (lines[0] === `# ${company}` || (ticker && lines[0] === `# ${company} · ${ticker}`))) {
    return lines.slice(1).join("\n").trimStart();
  }
  if (!["# OpenThesis 长期公司研究", "# OpenThesis Long-term Company Research"].includes(lines[0]?.trim())) {
    return markdown;
  }
  let cursor = 1;
  while (lines[cursor]?.trim() === "") cursor += 1;
  if (/^(研究运行|Research run)[：:]/.test(lines[cursor]?.trim() ?? "")) cursor += 1;
  while (lines[cursor]?.trim() === "") cursor += 1;
  if (/^> (本报告用于研究辅助|This report is research assistance)/.test(lines[cursor]?.trim() ?? "")) cursor += 1;
  while (lines[cursor]?.trim() === "") cursor += 1;
  return lines.slice(cursor).join("\n");
}

export function ReportWorkspace({ report, copy, onRetryModelStages, onRetrySynthesis, onRetryGrowth, onRetryRecoveryStage, onRevalidateSaved, onReviewSaved, onRetryFinancials, onRebuildFinancials, onRefreshFinancialReport, onConfigureCloud, onApproveBudgetGaps, suppressResearchActions = false, taskAction }: { report: ResearchReport; copy: ReportCopy; onRetryModelStages?: () => Promise<void>; onRetrySynthesis?: (model?: ModelSelection) => Promise<void>; onRetryGrowth?: () => Promise<void>; onRetryRecoveryStage?: (target: RecoveryStageTarget, model: ModelSelection, planHash: string, confirmNewAttempt?: boolean) => Promise<void>; onRevalidateSaved?: () => Promise<void>; onReviewSaved?: () => Promise<void>; onRetryFinancials?: () => Promise<void>; onRebuildFinancials?: () => Promise<void>; onRefreshFinancialReport?: () => Promise<void>; onConfigureCloud?: () => void; onApproveBudgetGaps?: (runId: string, planDigest: string, gapIds: string[], adaptiveChoice?: "keep" | "remove") => Promise<void>; suppressResearchActions?: boolean; taskAction?: { label: string; open: () => void; inProgress?: boolean } }) {
  const [displayedReport, setDisplayedReport] = useState(report);
  const [zoom, setZoom] = useState(1);
  const [technical, setTechnical] = useState(false);
  const [technicalLoading, setTechnicalLoading] = useState(false);
  const [technicalError, setTechnicalError] = useState("");
  const [exportState, setExportState] = useState<ExportState>("idle");
  const [diagnosticsState, setDiagnosticsState] = useState<ExportState>("idle");
  const [researchDiagnosticsState, setResearchDiagnosticsState] = useState<ExportState>("idle");
  const [focusState, setFocusState] = useState<FocusState>("normal");
  const [retryState, setRetryState] = useState<RetryState>("idle");
  const [retryTarget, setRetryTarget] = useState<RetryTarget>("synthesis");
  const [capacityModels, setCapacityModels] = useState<ConfiguredModelSummary[]>([]);
  const [capacityModelsLoading, setCapacityModelsLoading] = useState(false);
  const [selectedCapacityModelId, setSelectedCapacityModelId] = useState("");
  const [eligibilityTime, setEligibilityTime] = useState(() => Date.now() / 1000);
  const [confirmNewAttempt, setConfirmNewAttempt] = useState(false);
  const [skipFocusMotion, setSkipFocusMotion] = useState(false);
  const closeTimer = useRef<number | null>(null);
  const reportReadGeneration = useRef(0);
  const displayedRunId = useRef(report.run_id);
  const [reviewRequest, setReviewRequest] = useState<"requesting" | "queued" | "error" | "">("");
  const reportBody = stripReportPreamble(displayedReport.reading_body ?? displayedReport.markdown,
    displayedReport.company_name, displayedReport.ticker);
  const reviewLanguage = displayedReport.report_language;
  const reviewCopy = reviewLanguage === "en"
    ? { action: "Run independent AI review", queued: "Independent review queued", error: "Could not queue the review", details: "Sources and corrections" }
    : reviewLanguage === "zh-Hant"
      ? { action: "追加獨立 AI 複核", queued: "獨立複核已排程", error: "無法排程複核", details: "來源與更正記錄" }
      : { action: "追加独立 AI 复核", queued: "独立复核已排队", error: "未能排队复核", details: "来源与更正记录" };
  useEffect(() => setReviewRequest(""), [displayedReport.run_id, displayedReport.report_revision_id]);
  const retryCopy = retryTarget === "model-stages"
    ? {
        retrying: copy.retryingModelStages,
        succeeded: copy.retryModelStagesSucceeded,
        failed: copy.retryModelStagesFailed,
      }
    : retryTarget === "financial-report"
    ? {
        retrying: copy.refreshingFinancialReport,
        succeeded: copy.refreshFinancialReportSucceeded,
        failed: copy.refreshFinancialReportFailed,
      }
    : retryTarget === "financials" || retryTarget === "rebuild-financials"
    ? {
        retrying: copy.retryingFinancials,
        succeeded: copy.retryFinancialsSucceeded,
        failed: copy.retryFinancialsFailed,
      }
    : retryTarget === "growth"
    ? {
        retrying: copy.retryingGrowth,
        succeeded: copy.retryGrowthSucceeded,
        failed: copy.retryGrowthFailed,
      }
    : retryTarget === "counter-analysis" || retryTarget === "forecast-scenarios"
    ? {
        retrying: copy.retryRecovery,
        succeeded: copy.retryRecoverySucceeded,
        failed: copy.retryRecoveryFailed,
      }
    : {
      retrying: copy.retryingSynthesis,
        succeeded: copy.retrySynthesisSucceeded,
      failed: copy.retrySynthesisFailed,
    };
  const financialOperation = displayedReport.financial_retry;
  const financialRefreshFailed = Boolean(
    financialOperation?.error?.includes("FILING_REPORT_REFRESH_FAILED"),
  );
  const financialRetryPartial = financialOperation?.status === "partial";
  const financialStage = displayedReport.financial_status?.last_stage ?? "";
  const recoveryCases = displayedReport.financial_status?.recovery_cases ?? [];
  const unresolvedRecoveryCases = recoveryCases.filter((item) => item.status !== "resolved");
  const financialRuntimeRepairRequired = Boolean(
    displayedReport.financial_status?.runtime_repair_required
      ?? displayedReport.financial_status?.failure_layer === "runtime",
  );
  const localStructureConfigurationAvailable = Boolean(
    onConfigureCloud
    && displayedReport.financial_status
    && displayedReport.financial_status.state !== "complete"
    && displayedReport.financial_status.local_structure?.enabled === false,
  );
  const displayFinancialPeriod = (period?: string): string => {
    const value = period?.trim() ?? "";
    if (!value) return copy.financialUnknownPeriod;
    const match = value.match(/^(\d{4})(?:\s+(FY|H1|H2|Q[1-4]))?$/i);
    if (!match) return value;
    const [, year, rawPeriod] = match;
    const periodCode = (rawPeriod ?? "FY").toUpperCase();
    if (periodCode === "FY") return `${year} ${copy.financialPeriodAnnual}`;
    if (periodCode === "H1") return `${year} ${copy.financialPeriodHalfYear}`;
    if (periodCode === "H2") return `${year} ${copy.financialPeriodSecondHalf}`;
    return copy.financialPeriodQuarter.replace("{year}", year).replace("{quarter}", periodCode.slice(1));
  };
  const financialPeriodKey = (period?: string): string => {
    const value = period?.trim().toUpperCase().replace(/\s+/g, " ") ?? "";
    if (!value) return "unknown";
    const match = value.match(/^(\d{4})(?:\s+(FY|H1|H2|Q[1-4]))?$/);
    return match ? `${match[1]} ${match[2] ?? "FY"}` : value;
  };
  const failedPeriodLabels = new Map<string, string>();
  const addFailedPeriod = (period?: string) => {
    failedPeriodLabels.set(financialPeriodKey(period), displayFinancialPeriod(period));
  };
  unresolvedRecoveryCases.forEach((item) => addFailedPeriod(item.period));
  (displayedReport.financial_status?.missing_periods ?? []).forEach(addFailedPeriod);
  const failedReports = [...failedPeriodLabels.values()];
  const missingPeriodLabels = (displayedReport.financial_status?.missing_periods ?? [])
    .map(displayFinancialPeriod);
  const failedFields = Array.from(new Set([
    ...recoveryCases.flatMap((item) => item.fields ?? []),
    ...(financialOperation?.scoped_issues ?? []).flatMap((item) => item.concepts),
  ])).filter(Boolean).map((field) => copy.financialMetricLabels[field] ?? field);
  const stableError = (value: string): string => {
    const code = value.toUpperCase();
    if (code.includes("VISION_MODEL_REQUIRED") || code.includes("VISION_UNAUTHORIZED") || code.includes("NEEDS_CONFIGURATION")) return copy.financialErrorConfiguration;
    if (code.includes("INTEGRITY") || code.includes("CONTENT_UNSAFE")) return copy.financialErrorIntegrity;
    if (code.includes("NO_FILINGS") || code.includes("FETCH") || code.includes("DOWNLOAD") || code.includes("TIMEOUT")) return copy.financialErrorGeneric;
    return value ? copy.financialErrorGeneric : "";
  };
  const stageDescription = (stage: string): string => ({
    "filing-download": copy.financialStageDownload,
    "filing-discovery": copy.financialStageDownload,
    "filing-parse": copy.financialStageLocalReading,
    "filing-validation": copy.financialStageValidation,
    "artifact-rebuild": copy.financialStageProjection,
    "report-refresh": copy.financialStageRefresh,
  }[stage] ?? copy.financialStageValidation);
  const nextActionDescription = (action: string): string => ({
    retry_local_parse: copy.retryFinancials,
    retry_discovery: copy.retryFinancials,
    retry_missing_periods: copy.retryFinancials,
    retry_failed_nodes: copy.retryFinancials,
    continue_local_validation: copy.financialComplete,
    repair_local_runtime: copy.financialRuntimeRepairGuidance,
    repair_local_pdf_runtime: copy.financialRuntimeRepairGuidance,
    update_local_runtime: copy.financialRuntimeRepairGuidance,
  }[action] ?? copy.financialIncomplete);
  const needsConfiguration = !financialRuntimeRepairRequired && (
    unresolvedRecoveryCases.some((item) => [
      "VISION_MODEL_REQUIRED", "VISION_UNAUTHORIZED", "DOCUMENT_CONTEXT_OCR_REQUIRED",
      "PDF_TEXT_EXTRACTION_FAILED", "PDF_WINDOW_NO_PROGRESS_NEEDS_ACTION",
    ].includes(item.error_code))
    || stableError(displayedReport.financial_status?.last_error ?? "") === copy.financialErrorConfiguration
  );
  const needsConsent = !financialRuntimeRepairRequired
    && unresolvedRecoveryCases.some((item) => item.error_code === "VISION_CONSENT_REQUIRED");
  const stageRank = (stage: string): number => ({
    "filing-download": 1,
    "filing-parse": 2,
    "filing-validation": 3,
    "artifact-rebuild": 4,
    "report-refresh": 5,
    completed: 5,
  }[stage] ?? 0);
  const stageText = (rank: number): string => {
    if (financialRefreshFailed && rank === 5) return copy.financialStageFailed;
    if (financialRetryPartial && financialOperation?.research_can_continue && rank === 3) return copy.financialStagePartial;
    if ((financialOperation?.updated_artifacts?.length ?? 0) > 0 && rank >= 4) return copy.financialStageDone;
    if (financialOperation?.status === "succeeded" || stageRank(financialStage) >= rank) return copy.financialStageDone;
    if (retryState === "retrying" && stageRank(financialStage) === rank) return copy.financialStagePending;
    return copy.financialStagePending;
  };
  const financialFailureText = financialRefreshFailed
    ? copy.financialReportRefreshFailed
    : financialRetryPartial
      ? copy.financialRetryPartial
      : retryCopy.failed;
  const readiness = displayedReport.report_readiness;
  const readinessVerifiedComplete = Boolean(
    readiness?.state === "complete"
    && readiness.complete
    && Array.isArray(readiness.substantive_sections)
    && readiness.substantive_sections.length > 0
    && displayedReport.research_complete !== false
    && !displayedReport.action_required
    && displayedReport.status !== "partial",
  );
  // Readability comes from the read contract's section projection. Overall
  // research readiness describes completeness and must never hide saved work.
  const noSubstantiveReport = displayedReport.is_substantive === false;
  const financialRunCanBeRepaired = !["created", "running"].includes(displayedReport.status.toLowerCase());
  const financialRetryAvailable = Boolean(
    !suppressResearchActions
    && financialRunCanBeRepaired
    && displayedReport.financial_status?.retryable
    && !financialRuntimeRepairRequired
    && onRetryFinancials,
  );
  const financialRebuildAvailable = Boolean(
    !suppressResearchActions
    && financialRunCanBeRepaired
    && !financialRuntimeRepairRequired
    && onRebuildFinancials,
  );
  const financialReportRefreshAvailable = Boolean(
    !suppressResearchActions
    && financialRunCanBeRepaired
    && !financialRuntimeRepairRequired
    && financialRefreshFailed
    && onRefreshFinancialReport,
  );
  const emptyReportFinancialAction = financialReportRefreshAvailable
    ? { target: "financial-report" as const, label: copy.refreshFinancialReport }
    : financialRetryAvailable
      ? { target: "financials" as const, label: copy.retryFinancials }
      : null;
  const readinessSections = (readiness?.missing_sections ?? [])
    .map((section) => copy.reportSectionLabels[section])
    .filter((label): label is string => Boolean(label));
  const readinessStages = (readiness?.missing_stages ?? [])
    .map((stage) => copy.reportStageLabels[stage])
    .filter((label): label is string => Boolean(label));
  const readinessRecovery = ({
    review_run_diagnostics: copy.reportRecoveryReviewDiagnostics,
    resume_or_repair_missing_research_stages: copy.reportRecoveryResumeStages,
    complete_missing_or_unverified_sections: copy.reportRecoveryCompleteSections,
  } as Record<string, string>)[readiness?.recovery_action ?? ""];
  const readinessDetails = readiness && (
    readinessSections.length > 0 || readinessStages.length > 0 || readinessRecovery
  ) ? (
    <div className="report-readiness-details">
      {readinessSections.length > 0 && <div><strong>{copy.reportReadinessMissingSections}:</strong> {readinessSections.join(", ")}</div>}
      {readinessStages.length > 0 && <div>{copy.reportReadinessMissingStages}: <strong>{readinessStages[0]}</strong>{readinessStages.slice(1).map((label) => `, ${label}`)}</div>}
      {readinessRecovery && <div><strong>{copy.reportReadinessRecovery}:</strong> {readinessRecovery}</div>}
    </div>
  ) : null;
  const readinessStatus = readinessVerifiedComplete
    ? { text: copy.reportReadinessComplete, tone: "complete", role: "status" as const }
    : readiness?.state === "failed"
      ? { text: copy.reportReadinessFailed, tone: "error", role: "alert" as const }
      : readiness?.state === "action_required"
        ? { text: copy.reportReadinessActionRequired, tone: "partial", role: "alert" as const }
        : readiness?.state === "substantive_partial"
          ? { text: copy.reportReadinessPartial, tone: "partial", role: "alert" as const }
          : readiness && (displayedReport.action_required || displayedReport.research_complete === false)
            ? { text: copy.reportReadinessActionRequired, tone: "partial", role: "alert" as const }
            : readiness && displayedReport.status === "partial"
              ? { text: copy.reportReadinessPartial, tone: "partial", role: "alert" as const }
              : null;
  const reportStatus = retryState === "retrying"
    ? { text: retryCopy.retrying, tone: "normal", role: "status" as const }
    : retryState === "succeeded"
      ? { text: retryCopy.succeeded, tone: "normal", role: "status" as const }
      : retryState === "failed"
        ? { text: financialFailureText, tone: "error", role: "alert" as const }
        : technicalError
          ? { text: technicalError, tone: "error", role: "alert" as const }
          : technicalLoading
            ? { text: copy.loadingTechnical, tone: "normal", role: "status" as const }
            : exportState === "exporting"
              ? { text: copy.exportingReport, tone: "normal", role: "status" as const }
              : exportState === "exported"
                ? { text: copy.exportedReport, tone: "normal", role: "status" as const }
                : exportState === "failed"
                  ? { text: copy.exportFailed, tone: "error", role: "alert" as const }
                  : readinessStatus
                    ?? (displayedReport.action_required || displayedReport.status === "partial"
                      ? { text: copy.partialReport, tone: "partial", role: "alert" as const }
                      : null);
  const compactRunId = displayedReport.run_id.length > 12
    ? `${displayedReport.run_id.slice(0, 12)}…`
    : displayedReport.run_id;
  const recoveryPlan = displayedReport.recovery_plan;
  const newAttemptRequired = Boolean(recoveryPlan?.requires_new_attempt_authorization);
  useEffect(() => { setConfirmNewAttempt(false); }, [recoveryPlan?.plan_hash, selectedCapacityModelId]);
  const recoveryAvailable = Boolean(
    recoveryPlan?.available && onRetryRecoveryStage && !financialRuntimeRepairRequired,
  );
  const resumeRestoredResearch = Boolean(
    !suppressResearchActions
    && (displayedReport.financial_status?.has_research_output === false
      || (displayedReport.financial_status?.has_research_output === undefined && noSubstantiveReport))
    && displayedReport.financial_status?.failure_layer === "ready"
    && !financialRuntimeRepairRequired
    && recoveryAvailable,
  );
  const selectedRecoveryModel = capacityModels.find((item) => item.configured_model_id === selectedCapacityModelId);
  const selectedRecoveryEligibility = selectedRecoveryModel
    ? modelEligibility(selectedRecoveryModel, "text_chat", { explicitRetry: true, now: eligibilityTime }) : null;
  const recoveryCheck = selectedRecoveryModel?.capability_checks?.find((item) => item.capability === "text_chat"
    && item.model_configuration_version === selectedRecoveryModel.configuration_version);
  const cooldownSeconds = recoveryCheck ? Math.max(0, Math.ceil(recoveryCheck.checked_at
    + (recoveryCheck.retry_after_seconds ?? 0) - eligibilityTime)) : 0;
  useEffect(() => {
    if (!recoveryAvailable || selectedRecoveryEligibility?.state !== "cooldown") return;
    const timer = window.setInterval(() => setEligibilityTime(Date.now() / 1000), 1000);
    return () => window.clearInterval(timer);
  }, [recoveryAvailable, selectedCapacityModelId, selectedRecoveryEligibility?.state]);
  const contextCapacityExceeded = recoveryPlan?.error_code === "MODEL_CONTEXT_CAPACITY"
    || displayedReport.synthesis_error_code === "MODEL_CONTEXT_CAPACITY";

  const cancelPendingClose = () => {
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  useEffect(() => {
    reportReadGeneration.current += 1;
    displayedRunId.current = report.run_id;
    setDisplayedReport(report);
    setTechnical(false);
    setTechnicalError("");
    setExportState("idle");
    setDiagnosticsState("idle");
    setRetryState("idle");
    setRetryTarget("synthesis");
  }, [report]);

  useEffect(() => {
    if (!recoveryAvailable && !contextCapacityExceeded) {
      setCapacityModels([]);
      setSelectedCapacityModelId("");
      return;
    }
    let cancelled = false;
    setCapacityModelsLoading(true);
    void listConfiguredModels()
      .then((items) => {
        if (cancelled) return;
        const currentModelId = String(displayedReport.reproducibility?.model_configuration?.configured_model_id ?? "");
        const usable = items
          .filter((item) => modelEligibility(item, "text_chat", { explicitRetry: true }).selectable && (!contextCapacityExceeded || item.configured_model_id !== currentModelId))
          .sort((left, right) => (right.context_window_hint ?? -1) - (left.context_window_hint ?? -1));
        setCapacityModels(usable);
        setSelectedCapacityModelId(usable[0]?.configured_model_id ?? "");
      })
      .catch(() => {
        if (!cancelled) {
          setCapacityModels([]);
          setSelectedCapacityModelId("");
        }
      })
      .finally(() => {
        if (!cancelled) setCapacityModelsLoading(false);
      });
    return () => { cancelled = true; };
  }, [contextCapacityExceeded, recoveryAvailable, displayedReport.recovery_plan?.plan_hash, displayedReport.reproducibility?.model_configuration?.configured_model_id]);

  const enterFocus = (withoutMotion = false) => {
    cancelPendingClose();
    setSkipFocusMotion(withoutMotion);
    setFocusState("focused");
  };

  const exitFocus = (withoutMotion = false) => {
    if (focusState === "normal") return;
    cancelPendingClose();
    setSkipFocusMotion(withoutMotion);
    if (withoutMotion) {
      setFocusState("normal");
      return;
    }
    setFocusState("closing");
    closeTimer.current = window.setTimeout(() => {
      setFocusState("normal");
      closeTimer.current = null;
    }, FOCUS_EXIT_MS);
  };

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === "F11") {
        event.preventDefault();
        cancelPendingClose();
        setSkipFocusMotion(true);
        setFocusState((current) => current === "normal" ? "focused" : "normal");
      } else if (event.key === "Escape" && focusState !== "normal") {
        event.preventDefault();
        cancelPendingClose();
        setSkipFocusMotion(true);
        setFocusState("normal");
      } else if (event.ctrlKey && (event.key === "+" || event.key === "=")) {
        event.preventDefault();
        setZoom((value) => nextZoom(value, ZOOM_STEP));
      } else if (event.ctrlKey && event.key === "-") {
        event.preventDefault();
        setZoom((value) => nextZoom(value, -ZOOM_STEP));
      } else if (event.ctrlKey && event.key === "0") {
        event.preventDefault();
        setZoom(1);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [focusState]);

  useEffect(() => () => cancelPendingClose(), []);

  const toggleTechnical = async () => {
    const next = !technical;
    const generation = ++reportReadGeneration.current;
    const requestedRunId = report.run_id;
    setTechnicalLoading(true);
    setTechnicalError("");
    try {
      const nextReport = await getResearchReport(report.run_id, report.report_language, next);
      if (
        generation !== reportReadGeneration.current
        || displayedRunId.current !== requestedRunId
        || nextReport.run_id !== requestedRunId
      ) return;
      setDisplayedReport(nextReport);
      setTechnical(next);
    } catch {
      if (generation === reportReadGeneration.current && displayedRunId.current === requestedRunId) {
        setTechnicalError(copy.technicalFailed);
      }
    } finally {
      if (generation === reportReadGeneration.current && displayedRunId.current === requestedRunId) {
        setTechnicalLoading(false);
      }
    }
  };

  const exportReport = async () => {
    setExportState("exporting");
    try {
      const saved = await exportResearchReport(displayedReport);
      setExportState(saved ? "exported" : "idle");
    } catch {
      setExportState("failed");
    }
  };

  const exportDiagnostics = async () => {
    setDiagnosticsState("exporting");
    try {
      const diagnostics = await getFinancialDiagnostics(displayedReport.run_id);
      const saved = await exportFinancialDiagnostics(diagnostics);
      setDiagnosticsState(saved ? "exported" : "idle");
    } catch {
      setDiagnosticsState("failed");
    }
  };

  const exportResearchRunDiagnostics = async () => {
    setResearchDiagnosticsState("exporting");
    try {
      const diagnostics = await getResearchDiagnostics(displayedReport.run_id);
      const saved = await exportResearchDiagnostics(diagnostics);
      setResearchDiagnosticsState(saved ? "exported" : "idle");
    } catch {
      setResearchDiagnosticsState("failed");
    }
  };

  const retryStage = async (target: RetryTarget, synthesisModel?: ModelSelection) => {
    const action = target === "model-stages"
      ? onRetryModelStages
      : target === "rebuild-financials"
      ? onRebuildFinancials
      : target === "financial-report"
      ? onRefreshFinancialReport
      : target === "financials"
      ? onRetryFinancials
      : target === "growth" ? onRetryGrowth : onRetrySynthesis;
    if (!action) return;
    setRetryTarget(target);
    setRetryState("retrying");
    try {
      if (target === "synthesis") await onRetrySynthesis?.(synthesisModel);
      else await action();
      setRetryState("succeeded");
    } catch {
      setRetryState("failed");
    }
  };

  const retryPlannedRecovery = async () => {
    if (!recoveryPlan?.available || !onRetryRecoveryStage || recoveryPlan.request_in_progress
        || (newAttemptRequired && !confirmNewAttempt)) return;
    const target = recoveryPlan.target;
    const configured = capacityModels.find((item) => item.configured_model_id === selectedCapacityModelId);
    if (!configured) return;
    if (!modelEligibility(configured, "text_chat", { explicitRetry: true }).canRequest) return;
    const model: ModelSelection = {
      configured_model_id: configured.configured_model_id,
      connection_id: configured.connection_id,
      configuration_version: configured.configuration_version,
      context_window_hint: configured.context_window_hint,
      role: "primary",
    };
    setRetryTarget(target);
    setRetryState("retrying");
    try {
      if (newAttemptRequired) await onRetryRecoveryStage(target, model, recoveryPlan.plan_hash, confirmNewAttempt);
      else await onRetryRecoveryStage(target, model, recoveryPlan.plan_hash);
      setRetryState("succeeded");
    } catch {
      setRetryState("failed");
    }
  };

  const showFinancialHealth = Boolean(
    displayedReport.financial_status && (
      displayedReport.financial_status.retryable
      || displayedReport.financial_status.state !== "complete"
      || financialOperation?.status === "partial"
      || financialOperation?.status === "failed"
      || retryState === "retrying"
    ),
  );

  return (
    <article
      className="report-document"
      data-report-status={displayedReport.status}
      data-focus={focusState === "normal" ? undefined : focusState}
      data-focus-motion={skipFocusMotion ? "skip" : undefined}
      style={{ "--report-scale": String(zoom) } as CSSProperties}
    >
      <header className="report-meta">
        <div className="report-identity">
          <span className="eyebrow">{displayedReport.ticker}</span>
          <h2>{displayedReport.company_name}</h2>
          <div className="report-context">
            <span><Clock3 size={13} />{copy.report}</span>
            <span>{displayedReport.market || "US"}{displayedReport.exchange ? ` · ${displayedReport.exchange}` : ""}</span>
            {displayedReport.listing_currency && displayedReport.reporting_currency && displayedReport.listing_currency === displayedReport.reporting_currency ? <span>{copy.sameCurrency}: {displayedReport.reporting_currency}</span> : <><span>{copy.listingCurrency}: {displayedReport.listing_currency || "—"}</span><span>{copy.reportingCurrency}: {displayedReport.reporting_currency || copy.currencyUnconfirmed}</span></>}
            <span className="report-run" title={displayedReport.run_id}>{copy.researchRun}: <code>{compactRunId}</code></span>
            <span>{copy.reportDisclaimer}</span>
          </div>
        </div>
        <div className="report-toolbar" role="toolbar" aria-label={copy.reportTools}>
          {taskAction && <button type="button" className="report-task-action" onClick={taskAction.open}>{taskAction.label}</button>}
          {!noSubstantiveReport && !financialRuntimeRepairRequired && !recoveryAvailable && displayedReport.retryable_model_stages && onRetryModelStages && <button type="button" className="report-retry-button" aria-label={copy.retryModelStages} title={copy.retryModelStages} style={{ width: "auto", minWidth: 34, padding: "0 10px", display: "inline-flex", alignItems: "center", gap: 6 }} disabled={retryState === "retrying"} onClick={() => void retryStage("model-stages")}><RefreshCw size={16} /><span>{copy.retryModelStages}</span></button>}
          {!noSubstantiveReport && !financialRuntimeRepairRequired && !recoveryAvailable && displayedReport.retryable_growth && onRetryGrowth && <button type="button" className="report-retry-button" aria-label={copy.retryGrowth} title={copy.retryGrowth} style={{ width: "auto", minWidth: 34, padding: "0 10px", display: "inline-flex", alignItems: "center", gap: 6 }} disabled={retryState === "retrying"} onClick={() => void retryStage("growth")}><RefreshCw size={16} /><span>{copy.retryGrowth}</span></button>}
          {!noSubstantiveReport && !financialRuntimeRepairRequired && !recoveryAvailable && displayedReport.retryable_synthesis && onRetrySynthesis && !contextCapacityExceeded && <button type="button" className="report-retry-button" aria-label={copy.retrySynthesis} title={copy.retrySynthesis} style={{ width: "auto", minWidth: 34, padding: "0 10px", display: "inline-flex", alignItems: "center", gap: 6 }} disabled={retryState === "retrying"} onClick={() => void retryStage("synthesis")}><RefreshCw size={16} /><span>{copy.retrySynthesis}</span></button>}
          <button type="button" aria-label={copy.researchExportDiagnostics} title={copy.researchExportDiagnostics} disabled={researchDiagnosticsState === "exporting"}
            onClick={() => void exportResearchRunDiagnostics()}><Braces size={16} /></button>
          {researchDiagnosticsState !== "idle" && <span role="status" aria-live="polite">{researchDiagnosticsState === "exporting" ? copy.researchExportDiagnostics : researchDiagnosticsState === "exported" ? copy.researchDiagnosticsExported : copy.researchDiagnosticsFailed}</span>}
          {!noSubstantiveReport && <>
            <button type="button" aria-label={copy.zoomOut} title={copy.zoomOut} disabled={zoom <= MIN_ZOOM} onClick={() => setZoom((value) => nextZoom(value, -ZOOM_STEP))}><ZoomOut size={16} /></button>
            <span className="zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
            <button type="button" aria-label={copy.zoomIn} title={copy.zoomIn} disabled={zoom >= MAX_ZOOM} onClick={() => setZoom((value) => nextZoom(value, ZOOM_STEP))}><ZoomIn size={16} /></button>
            <button type="button" aria-label={technical ? copy.hideTechnical : copy.showTechnical} aria-pressed={technical}
              data-active={technical || undefined} title={technical ? copy.hideTechnical : copy.showTechnical}
              disabled={technicalLoading} onClick={() => void toggleTechnical()}>
              <Braces size={16} strokeWidth={technical ? 2.5 : 1.8} />
            </button>
            <button type="button" aria-label={copy.exportReport} title={copy.exportReport} disabled={exportState === "exporting"} onClick={() => void exportReport()}><Download size={16} /></button>
            <button type="button" aria-label={focusState === "normal" ? copy.enterFocus : copy.exitFocus} title={focusState === "normal" ? copy.enterFocus : copy.exitFocus} onClick={focusState === "normal" ? () => enterFocus() : () => exitFocus()}>{focusState === "normal" ? <Maximize2 size={16} /> : <Minimize2 size={16} />}</button>
          </>}
        </div>
      </header>
      {!suppressResearchActions && !taskAction && <BudgetGapApproval runId={displayedReport.run_id} callPlan={displayedReport.call_plan}
        language={displayedReport.report_language}
        onApprove={onApproveBudgetGaps ? (planDigest, gapIds, adaptiveChoice) => adaptiveChoice
          ? onApproveBudgetGaps(displayedReport.run_id, planDigest, gapIds, adaptiveChoice)
          : onApproveBudgetGaps(displayedReport.run_id, planDigest, gapIds) : undefined}
        disabled={retryState === "retrying"} />}
      {noSubstantiveReport && taskAction?.inProgress ? (
        <section className="report-no-content" role="status"><p>{copy.reportResearchInProgress}</p></section>
      ) : noSubstantiveReport ? (
        <section className="report-no-content" role="alert">
          <h3>{reportStatus?.text ?? copy.reportReadinessActionRequired}</h3>
          <p>{resumeRestoredResearch ? copy.reportMaterialsReadyContinue : copy.reportNoSubstantiveContent}</p>
          {readinessDetails}
          {emptyReportFinancialAction && <button type="button" className="report-retry-button" disabled={retryState === "retrying"}
            onClick={() => void retryStage(emptyReportFinancialAction.target)}>
            <RefreshCw size={16} /><span>{emptyReportFinancialAction.label}</span>
          </button>}
        </section>
      ) : reportStatus && <div className={`report-status report-status-${reportStatus.tone}`} role={reportStatus.role}>
        <span>{reportStatus.text}</span>
        {readinessDetails}
      </div>}
      {!suppressResearchActions && (recoveryAvailable || (onRevalidateSaved && recoveryPlan?.operations?.some((item) => item.code === "revalidate_saved_content"))) && (
        <section className="synthesis-capacity-recovery" aria-label={copy.recoveryTitle}>
          <div className="synthesis-capacity-explanation">
            <strong>{contextCapacityExceeded ? copy.synthesisCapacityTitle : resumeRestoredResearch ? copy.recoveryResumeTitle : recoveryAvailable ? copy.recoveryTitle : copy.revalidateSaved}</strong>
            <p>{contextCapacityExceeded ? copy.synthesisCapacityBody : resumeRestoredResearch ? copy.recoveryResumeBody : recoveryAvailable ? copy.recoveryBody : copy.revalidateSavedBody}</p>
          </div>
          {onRevalidateSaved && recoveryPlan?.operations?.some((item) => item.code === "revalidate_saved_content") &&
            <div className="synthesis-capacity-actions"><p className="synthesis-capacity-action-copy">{copy.revalidateSavedBody}</p>
              <button type="button" className="synthesis-capacity-action-button report-retry-button" disabled={retryState === "retrying" || recoveryPlan.request_in_progress}
                onClick={async () => {
                  setRetryTarget("model-stages"); setRetryState("retrying");
                  try { await onRevalidateSaved(); setRetryState("succeeded"); }
                  catch { setRetryState("failed"); }
                }}><RefreshCw size={16} /><span>{copy.revalidateSaved}</span></button></div>}
          {recoveryAvailable && capacityModels.length > 0 ? (
            <div className="synthesis-capacity-actions">
              <div className="synthesis-capacity-control">
                <label htmlFor="recovery-stage-model">{copy.recoveryModel}</label>
                <select id="recovery-stage-model" value={selectedCapacityModelId} onChange={(event) => setSelectedCapacityModelId(event.target.value)} disabled={capacityModelsLoading || retryState === "retrying"}>
                  {capacityModels.map((model) => <option key={model.configured_model_id} value={model.configured_model_id}>{model.alias || model.model_id}{model.context_window_hint ? ` · ${model.context_window_hint.toLocaleString()} tokens` : ""}</option>)}
                </select>
              </div>
              {(newAttemptRequired || selectedRecoveryEligibility?.state === "cooldown") && <div className="synthesis-capacity-authorization">
                {newAttemptRequired && <div className="recovery-new-attempt-consent">
                  <p id="recovery-unknown-warning" role="note">{copy.recoveryUnknownWarning}</p>
                  <label className="checkbox-label"><input type="checkbox" checked={confirmNewAttempt}
                    onChange={(event) => setConfirmNewAttempt(event.target.checked)}
                    aria-describedby="recovery-unknown-warning" disabled={retryState === "retrying"} />
                    <span>{copy.recoveryConfirmNewAttempt}</span></label>
                </div>}
                {selectedRecoveryEligibility?.state === "cooldown" && <p role="status">{copy.recoveryCooldown.replace("{seconds}", String(cooldownSeconds))}</p>}
              </div>}
              <button type="button" className="synthesis-capacity-action-button report-retry-button" disabled={!selectedRecoveryEligibility?.canRequest || retryState === "retrying" || recoveryPlan?.request_in_progress || (newAttemptRequired && !confirmNewAttempt)} onClick={() => void retryPlannedRecovery()}><RefreshCw size={16} /><span>{resumeRestoredResearch ? copy.recoveryResumeAction : copy.recoveryRetry}</span></button>
            </div>
          ) : recoveryAvailable && !capacityModelsLoading ? (
            <div className="synthesis-capacity-actions">
              <span className="synthesis-capacity-action-copy">{copy.recoveryNoModels}</span>
              {onConfigureCloud && !financialRuntimeRepairRequired && <button type="button" className="synthesis-capacity-action-button report-retry-button" onClick={onConfigureCloud}>{copy.synthesisCapacityConfigure}</button>}
            </div>
          ) : null}
        </section>
      )}
      {!suppressResearchActions && !financialRuntimeRepairRequired && !recoveryAvailable && contextCapacityExceeded && onRetrySynthesis && (
        <section className="synthesis-capacity-recovery" aria-label={copy.synthesisCapacityTitle}>
          <div className="synthesis-capacity-explanation">
            <strong>{copy.synthesisCapacityTitle}</strong>
            <p>{copy.synthesisCapacityBody}</p>
          </div>
          {capacityModels.length > 0 ? (
            <div className="synthesis-capacity-actions">
              <div className="synthesis-capacity-control">
                <label htmlFor="synthesis-capacity-model">{copy.synthesisCapacityModel}</label>
                <select id="synthesis-capacity-model" value={selectedCapacityModelId} onChange={(event) => setSelectedCapacityModelId(event.target.value)} disabled={capacityModelsLoading || retryState === "retrying"}>
                  {capacityModels.map((model) => <option key={model.configured_model_id} value={model.configured_model_id}>{model.alias || model.model_id}{model.context_window_hint ? ` · ${model.context_window_hint.toLocaleString()} tokens` : ""}</option>)}
                </select>
              </div>
              <button type="button" className="synthesis-capacity-action-button report-retry-button" disabled={!selectedCapacityModelId || retryState === "retrying"} onClick={() => {
                const model = capacityModels.find((item) => item.configured_model_id === selectedCapacityModelId);
                if (model) void retryStage("synthesis", { configured_model_id: model.configured_model_id, connection_id: model.connection_id, configuration_version: model.configuration_version, context_window_hint: model.context_window_hint, role: "primary" });
              }}><RefreshCw size={16} /><span>{copy.synthesisCapacityRetry}</span></button>
            </div>
          ) : !capacityModelsLoading ? (
            <div className="synthesis-capacity-actions">
              <span className="synthesis-capacity-action-copy">{copy.synthesisCapacityNoModels}</span>
              {onConfigureCloud && !financialRuntimeRepairRequired && <button type="button" className="synthesis-capacity-action-button report-retry-button" onClick={onConfigureCloud}>{copy.synthesisCapacityConfigure}</button>}
            </div>
          ) : null}
        </section>
      )}
      {displayedReport.financial_status && (
        <section className="financial-health" data-state={displayedReport.financial_status.overall_state ?? displayedReport.financial_status.state} aria-label={copy.financialEvidenceStatus}>
          <div className="financial-health-copy">
            <strong>{copy.financialEvidenceStatus}</strong>
            <span>{copy.financialAnnualEvidence}: {displayedReport.financial_status.state === "complete" ? copy.financialComplete : copy.financialIncomplete}</span>
            {displayedReport.financial_status.interim_state && displayedReport.financial_status.interim_state !== "unavailable" && (
              <span>{copy.financialInterimEvidence}: {displayedReport.financial_status.interim_state === "complete"
                ? copy.financialComplete
                : copy.financialInterimPending.replace("{periods}", (displayedReport.financial_status.interim_pending_periods ?? []).join(", "))}</span>
            )}
            {missingPeriodLabels.length > 0 && (
              <span>{copy.financialMissingPeriods.replace("{periods}", missingPeriodLabels.join(", "))}</span>
            )}
            {displayedReport.financial_status.attempt_count > 0 && (
              <span>{copy.financialAttempts.replace("{count}", String(displayedReport.financial_status.attempt_count))}{displayedReport.financial_status.last_stage ? ` · ${stageDescription(displayedReport.financial_status.last_stage)}` : ""}</span>
            )}
            <small>{copy.financialModelBoundary}</small>
            {localStructureConfigurationAvailable && (
              <small className="financial-recovery-diagnostics">{copy.localStructureConfigureBody}</small>
            )}
            {financialRuntimeRepairRequired && <small className="financial-recovery-diagnostics">{copy.financialRuntimeRepairGuidance}</small>}
            {financialRetryPartial && financialOperation?.research_can_continue && (
              <small>{copy.financialPartialResearchAvailable}</small>
            )}
            {displayedReport.financial_status.snapshot_stale
              && displayedReport.is_substantive === true
              && displayedReport.financial_status.has_research_output === true && (
              <small className="financial-snapshot-warning">{copy.financialSnapshotStale}</small>
            )}
            {displayedReport.financial_status.last_error && (
              <small className="financial-recovery-diagnostics">
                {copy.financialRecoveryDiagnostics}: {stableError(displayedReport.financial_status.last_error)}
              </small>
            )}
            {displayedReport.financial_status.next_action && displayedReport.financial_status.next_action !== "none" && (
              <small className="financial-recovery-diagnostics">
                {copy.financialNextAction}: {nextActionDescription(displayedReport.financial_status.next_action)}
              </small>
            )}
            {failedReports.length > 0 && <small className="financial-recovery-diagnostics">{copy.financialFailedReports}: {failedReports.join(", ")}</small>}
            {unresolvedRecoveryCases.some((item) => item.accession_number) && (
              <details className="financial-recovery-diagnostics">
                <summary>{copy.financialAccessionDetails.replace("{count}", String(unresolvedRecoveryCases.filter((item) => item.accession_number).length))}</summary>
                <ul>{unresolvedRecoveryCases.filter((item) => item.accession_number).map((item) => (
                  <li key={`${item.accession_number}-${item.stage}`}>
                    <span>{displayFinancialPeriod(item.period)}</span> · <code>{item.accession_number}</code>
                  </li>
                ))}</ul>
              </details>
            )}
            {failedFields.length > 0 && <small className="financial-recovery-diagnostics">{copy.financialFailedFields}: {failedFields.join(", ")}</small>}
            {recoveryCases.some((item) => item.status !== "resolved" && item.stage) && <small className="financial-recovery-diagnostics">{copy.financialFailedStage}: {stageDescription(recoveryCases.find((item) => item.status !== "resolved" && item.stage)?.stage ?? "")}</small>}
            {needsConsent && <small className="financial-recovery-diagnostics">{copy.financialConsentRequired}</small>}
            {showFinancialHealth && (financialOperation || displayedReport.financial_status.attempt_count > 0) && (
              <div className="financial-stage-status" aria-label={copy.financialStageStatus}>
                <span>{copy.financialStageDownload}: {stageText(1)}</span>
                <span>{copy.financialStageLocalReading}: {stageText(2)}</span>
                <span>{copy.financialStageValidation}: {stageText(3)}</span>
                <span>{copy.financialStageProjection}: {stageText(4)}</span>
                <span>{copy.financialStageRefresh}: {stageText(5)}</span>
              </div>
            )}
          </div>
          <div className="financial-health-actions">
              <button type="button" className="report-retry-button" aria-label={copy.financialExportDiagnostics} disabled={diagnosticsState === "exporting"} onClick={() => void exportDiagnostics()}>
                <Download size={16} /><span>{diagnosticsState === "exported" ? copy.financialDiagnosticsExported : diagnosticsState === "failed" ? copy.financialDiagnosticsFailed : copy.financialExportDiagnostics}</span>
              </button>
              {localStructureConfigurationAvailable && (
                <button type="button" className="report-retry-button" aria-label={copy.localStructureConfigure} onClick={onConfigureCloud}>
                  {copy.localStructureConfigure}
                </button>
              )}
              {needsConfiguration && onConfigureCloud && <button type="button" className="report-retry-button" aria-label={copy.financialConfigureCloud} onClick={onConfigureCloud}>{copy.financialConfigureCloud}</button>}
              {displayedReport.financial_status.retryable && <>
              {financialRefreshFailed && onRefreshFinancialReport && !financialRuntimeRepairRequired && !noSubstantiveReport && (
                <button type="button" className="report-retry-button" aria-label={copy.refreshFinancialReport} disabled={retryState === "retrying"} onClick={() => void retryStage("financial-report")}>
                  <RefreshCw size={16} /><span>{copy.refreshFinancialReport}</span>
                </button>
              )}
              {financialRetryAvailable && !financialRefreshFailed && !noSubstantiveReport && (
                <button type="button" className="report-retry-button" aria-label={copy.retryFinancials} disabled={retryState === "retrying"} onClick={() => void retryStage("financials")}>
                  <RefreshCw size={16} /><span>{copy.retryFinancials}</span>
                </button>
              )}
              {financialRebuildAvailable && !noSubstantiveReport && (
                <details className="financial-rebuild-advanced">
                  <summary>{copy.rebuildFinancials}</summary>
                  <p>{copy.rebuildFinancialsConfirm}</p>
                  <button type="button" className="report-retry-button report-rebuild-button" aria-label={copy.rebuildFinancials} disabled={retryState === "retrying"} onClick={() => {
                    if (window.confirm(copy.rebuildFinancialsConfirm)) void retryStage("rebuild-financials");
                  }}>
                    <RefreshCw size={16} /><span>{copy.rebuildFinancials}</span>
                  </button>
                </details>
              )}
              </>}
          </div>
        </section>
      )}
      {!noSubstantiveReport && <div className="report-markdown">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{reportBody}</ReactMarkdown>
        {displayedReport.reading_details && <details>
          <summary>{reviewCopy.details}</summary>
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{displayedReport.reading_details}</ReactMarkdown>
        </details>}
        {!suppressResearchActions && onReviewSaved && displayedReport.can_review_saved && <div>
            <button type="button" className="secondary-button"
              disabled={reviewRequest === "requesting" || reviewRequest === "queued"}
              onClick={() => {
                setReviewRequest("requesting");
                void onReviewSaved().then(() => setReviewRequest("queued"), () => setReviewRequest("error"));
              }}>{reviewCopy.action}</button>
            {reviewRequest === "queued" && <p role="status">{reviewCopy.queued}</p>}
            {reviewRequest === "error" && <p role="alert">{reviewCopy.error}</p>}
          </div>}
      </div>}
    </article>
  );
}
