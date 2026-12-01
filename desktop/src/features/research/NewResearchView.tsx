import { useEffect, useId, useMemo, useRef, useState } from "react";
import { getResearchTaskCopy } from "../tasks/researchTasksCopy";
import { Building2, ExternalLink } from "lucide-react";
import { MarketReadiness, FxDetails } from './MarketReadiness';
import { modelEligibility } from "../../modelEligibility";

import {
  installResearchPack,
  listConfiguredModels,
  openExternalUrl,
  captureMarketSnapshot,
  getResearchBudgetPreview,
  searchCompanies,
} from "../../backend";
import type {
  BootstrapResult,
  Company,
  CompanySearchResponse,
  Market,
  ConfiguredModelSummary,
  ModelReference,
  Preferences,
  ResearchPackSummary,
  ResearchBudgetPreview,
  AdaptiveResearchRunEnvelope,
  ResearchRequest,
  ResearchTaskSummary,
  ResearchIntensity,
  ResearchThinking,
} from "../../types";
import { parseVisionFallbackPolicy, visionFallbackSelectionFromPolicy } from "../../types";

type ResearchCopy = {
  setupTitle: string;
  setupBody: string;
  market: string;
  usMarket: string;
  aShareMarket: string;
  hkMarket: string;
  officialDisclosure: string;
  selectedCompany: string;
  secProfile: string;
  secHelp: string;
  secHelpBody: string;
  openSecDocs: string;
  personal: string;
  independent: string;
  organization: string;
  secEmail: string;
  companySearch: string;
  searchAction: string;
  searching: string;
  searchReady?: string;
  searchResults?: string;
  searchCachedIdentity?: string;
  searchUnverifiedIdentity?: string;
  searchErrorGeneric?: string;
  commonCompanies: string;
  coreUnavailable: string;
  marketSnapshotLoading: string;
  marketSnapshotVerified: string;
  marketSnapshotStale: string;
  marketSnapshotManual: string;
  marketSnapshotConflict: string;
  marketSnapshotUnavailable: string;
  secRequired: string;
  chooseCompany: string;
  primaryModel: string;
  modelCenter: string;
  compareModels: string;
  parallelAgents: string;
  parallelAgentsHint: string;
  requestTimeout: string;
  comparisonModel: string;
  researchPack: string;
  downloadFilings: string;
  importPack: string;
  packInstalled: string;
  packFailed: string;
  advancedValuation: string;
  marketCap: string;
  manualPrice: string;
  manualCurrency: string;
  manualAsOf: string;
  manualDataHint: string;
  financeBeta: string;
  discountRate: string;
  terminalGrowth: string;
  launchResearch: string;
  runBudgetTitle: string;
  runBudgetAdaptive: string;
  runBudgetAdaptiveSummary: string;
  runBudgetOptionalLimits: string;
  runBudgetOptionalHint: string;
  runBudgetDisclaimer: string;
  runBudgetInputTokens: string;
  runBudgetOutputTokens: string;
  runBudgetTotalTokens: string;
  runBudgetCalls: string;
  runBudgetSeconds: string;
  runBudgetCost: string;
  runBudgetQuoteRequired: string;
  runBudgetPreview: string;
  runBudgetPreviewing: string;
  runBudgetPriceUnknown: string;
  runBudgetCostLabel: string;
  runBudgetWorkloadPending: string;
  runBudgetPreviewFailed: string;
  runBudgetInvalid: string;
  modelProvider: string;
  offlineModel: string;
  modelName: string;
  customModel: string;
  modelsUpdated: string;
  modelsEmpty: string;
  kimiKeyHint: string;
  refreshModels: string;
  refreshing: string;
  testConnection: string;
  testingConnection: string;
  getKeyHelp: string;
  endpoint: string;
  apiKey: string;
  refreshFailed: string;
  visionMissing: string;
  visionSettingsTitle: string;
  visionSettingsSummary: string;
  visionSettingsDisabled: string;
  openVisionSettings: string;
  visionMineru: string;
  visionConfiguredModel: string;
  visionApprovalEach: string;
  visionApprovalResearch: string;
  searchEmpty?: string;
  searchDegraded?: string;
  searchUnavailable?: string;
  searchFailed?: string;
  searchRetry?: string;
  searchDiagnostic?: string;
  copyDiagnosticId?: string;
  diagnosticCopied?: string;
  openNetworkSettings?: string;
  searchErrorNetwork?: string;
  searchErrorDns?: string;
  searchErrorRateLimit?: string;
  searchErrorIdentity?: string;
  launchFailed?: string;
  launchingResearch?: string;
};

const SEC_DEVELOPER_DOCS = "https://www.sec.gov/search-filings/edgar-application-programming-interfaces";
type EditableRunLimits = Pick<AdaptiveResearchRunEnvelope,
  "max_input_tokens" | "max_output_tokens" | "max_total_tokens" | "max_calls" | "max_automatic_seconds" | "max_cost">;

const RUN_LIMIT_FIELDS: Array<{ key: keyof EditableRunLimits; copyKey: keyof ResearchCopy; integer: boolean }> = [
  { key: "max_input_tokens", copyKey: "runBudgetInputTokens", integer: true },
  { key: "max_output_tokens", copyKey: "runBudgetOutputTokens", integer: true },
  { key: "max_total_tokens", copyKey: "runBudgetTotalTokens", integer: true },
  { key: "max_calls", copyKey: "runBudgetCalls", integer: true },
  { key: "max_automatic_seconds", copyKey: "runBudgetSeconds", integer: true },
  { key: "max_cost", copyKey: "runBudgetCost", integer: false },
];

function buildRunEnvelope(
  editable: Record<keyof EditableRunLimits, string>,
  priceQuote: Record<string, unknown> | null,
): AdaptiveResearchRunEnvelope | null {
  const parsed = {} as EditableRunLimits;
  for (const { key, integer } of RUN_LIMIT_FIELDS) {
    const raw = editable[key].trim();
    if (!raw) {
      parsed[key] = null;
      continue;
    }
    const value = Number(raw);
    if (!Number.isFinite(value) || value <= 0 || (integer && !Number.isSafeInteger(value))) return null;
    if (key === "max_cost" && !priceQuote) return null;
    parsed[key] = value;
  }
  const hardLimits = { ...parsed };
  return {
    policy: "adaptive",
    mode: "adaptive",
    user_hard_limits: hardLimits,
    ...hardLimits,
    warning_seconds: 900,
    ...(priceQuote ? { price_quote: priceQuote } : {}),
  };
}

export function NewResearchView({ bootstrap, copy, onOpenModelCenter, onOpenVisionSettings, onSavePreferences, onStart, activeResearchTasks = [], onOpenTask }: {
  bootstrap: BootstrapResult;
  copy: ResearchCopy;
  onOpenModelCenter: () => void;
  onOpenVisionSettings?: () => void;
  onSavePreferences: (value: Partial<Preferences>) => Promise<Preferences>;
  onStart: (request: ResearchRequest) => Promise<void>;
  activeResearchTasks?: ResearchTaskSummary[];
  onOpenTask?: (id: string) => void;
}) {
  const parallelHintId = useId();
  const primaryModelPickerId = useId();
  const budgetTitleId = useId();
  const visionTitleId = useId();
  const [profile, setProfile] = useState(bootstrap.preferences.sec_contact_profile || "personal");
  const [email, setEmail] = useState(bootstrap.preferences.sec_contact_email || "");
  const [market, setMarket] = useState<Market>(bootstrap.preferences.research_market || "US");
  const [query, setQuery] = useState("");
  const [searchState, setSearchState] = useState<"idle" | "loading" | "ready" | "empty" | "degraded" | "unavailable" | "failed">("idle");
  const [searchResponse, setSearchResponse] = useState<CompanySearchResponse | null>(null);
  const [selected, setSelected] = useState<Company | null>(null);
  const [marketPreview, setMarketPreview] = useState<Awaited<ReturnType<typeof captureMarketSnapshot>> | null>(null);
  const [marketPreviewLoading, setMarketPreviewLoading] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [copiedDiagnosticId, setCopiedDiagnosticId] = useState("");
  const [launching, setLaunching] = useState(false);
  const launchInFlight = useRef(false);
  const [duplicateTask, setDuplicateTask] = useState<ResearchTaskSummary | null>(null);
  const searchSequence = useRef(0);
  const searchTimeout = useRef<number | undefined>(undefined);
  const clearSearchTimeout = () => {
    if (searchTimeout.current !== undefined) {
      window.clearTimeout(searchTimeout.current);
      searchTimeout.current = undefined;
    }
  };
  useEffect(() => {
    // A hidden draft preserves its values, but an invalidated search is
    // no longer in flight when the view becomes visible again.
    setSearchState((state) => state === "loading" ? "idle" : state);
    return () => {
      searchSequence.current += 1;
      clearSearchTimeout();
    };
  }, []);
  const [configuredModels, setConfiguredModels] = useState<ConfiguredModelSummary[]>([]);
  const [modelLoadError, setModelLoadError] = useState("");
  const [primaryModelId, setPrimaryModelId] = useState("");
  const [comparisonModelIds, setComparisonModelIds] = useState<string[]>([]);
  const [compareEnabled, setCompareEnabled] = useState(false);
  const [parallelAgents, setParallelAgents] = useState(
    bootstrap.preferences.parallel_agents === "true",
  );
  const [runBudgetLimits, setRunBudgetLimits] = useState<Record<keyof EditableRunLimits, string>>({
    max_input_tokens: "",
    max_output_tokens: "",
    max_total_tokens: "",
    max_calls: "",
    max_automatic_seconds: "",
    max_cost: "",
  });
  const [priceQuote, setPriceQuote] = useState<Record<string, unknown> | null>(null);
  const [runBudgetPreview, setRunBudgetPreview] = useState<ResearchBudgetPreview | null>(null);
  const [runBudgetPreviewLoading, setRunBudgetPreviewLoading] = useState(false);
  const budgetPreviewGeneration = useRef(0);
  const [runBudgetError, setRunBudgetError] = useState("");
  const [downloadFilings, setDownloadFilings] = useState(true);
  const [packId, setPackId] = useState(bootstrap.research_packs[0]?.pack_id ?? "");
  const [intensity, setIntensity] = useState<ResearchIntensity>("standard");
  const [thinking, setThinking] = useState<ResearchThinking>("auto");
  const [independentReview, setIndependentReview] = useState(false);
  const [packs, setPacks] = useState<ResearchPackSummary[]>(bootstrap.research_packs);
  useEffect(() => {
    if (bootstrap.research_packs.length === 0) return;
    // The user may open this view after minimal bootstrap, before packs arrive.
    // Merge the late defaults without losing an in-flight local installation
    // or resetting a selection the user has already made.
    setPacks((current) => {
      const known = new Set(current.map((pack) => pack.pack_id));
      const added = bootstrap.research_packs.filter((pack) => !known.has(pack.pack_id));
      return added.length ? [...current, ...added] : current;
    });
    setPackId((current) => current || bootstrap.research_packs[0]?.pack_id || "");
  }, [bootstrap.research_packs]);
  const [packMessage, setPackMessage] = useState("");
  const [marketCap, setMarketCap] = useState("");
  const [marketPrice, setMarketPrice] = useState("");
  const [marketCurrency, setMarketCurrency] = useState("USD");
  const [marketAsOf, setMarketAsOf] = useState(() => new Date().toISOString().slice(0, 10));
  const [discountRate, setDiscountRate] = useState("10");
  const [terminalGrowth, setTerminalGrowth] = useState("3");
  const marketCatalog = bootstrap.market_catalog ?? [
    { market: "US" as const, label_zh: "美股", label_en: "US equities", exchanges: ["NASDAQ", "NYSE"], default_currency: "USD", requires_sec_identity: true, disclosure_home: SEC_DEVELOPER_DOCS },
  ];
  const marketProfile = marketCatalog.find((item) => item.market === market);
  const requiresSecIdentity = marketProfile?.requires_sec_identity ?? market === "US";
  const visionPolicy = parseVisionFallbackPolicy(bootstrap.preferences.vision_fallback_policy);
  const visionFallbackSelection = visionFallbackSelectionFromPolicy(visionPolicy, market === "CN_A" ? "ch" : "en");
  const visionFallbackModel = configuredModels.find(
    (model) => model.configured_model_id === visionFallbackSelection?.model?.configured_model_id,
  );
  const visionFallback = visionFallbackSelection?.model && visionFallbackModel
    ? { ...visionFallbackSelection, model: { ...visionFallbackSelection.model, connection_id: visionFallbackModel.connection_id } }
    : visionFallbackSelection;
  const usableModels = useMemo(
    () => configuredModels.filter((model) => modelEligibility(model, "text_chat").selectable),
    [configuredModels],
  );
  const officialPack = packId === "official.long-term-fundamentals";
  const thinkingLevels = usableModels.find(model => model.configured_model_id === primaryModelId)?.thinking_levels ?? [];
  const selectedThinking = thinking === "auto" || thinkingLevels.includes(thinking) ? thinking : "auto";
  const language = bootstrap.preferences.ui_language;
  const optionCopy = language === "en"
    ? { depth: "Research intensity", brief: "Brief", standard: "Standard", deep: "Deep", advanced: "Advanced research options",
        thinking: "Model thinking", auto: "Automatic", defaultThinking: "Model default", off: "Off", low: "Low",
        medium: "Medium", high: "High", max: "Maximum", review: "Independent AI review",
        pack: "This research pack controls its required stages and checks." }
    : language === "zh-Hant"
      ? { depth: "研究強度", brief: "速覽", standard: "標準", deep: "深入", advanced: "進階研究選項",
          thinking: "模型思考", auto: "自動", defaultThinking: "由模型決定", off: "關閉", low: "低",
          medium: "中", high: "高", max: "最高", review: "獨立 AI 複核",
          pack: "此研究套件決定必需的階段與核驗。" }
      : { depth: "研究强度", brief: "速览", standard: "标准", deep: "深入", advanced: "高级研究选项",
          thinking: "模型思考", auto: "自动", defaultThinking: "由模型决定", off: "关闭", low: "低",
          medium: "中", high: "高", max: "最高", review: "独立 AI 复核",
          pack: "此研究包决定必需的阶段和核验。" };
  useEffect(() => {
    let cancelled = false;
    void listConfiguredModels()
      .then((items) => {
        if (cancelled) return;
        setConfiguredModels(items);
        const usable = items.filter((model) => modelEligibility(model, "text_chat").selectable);
        setPrimaryModelId((current) => current || usable[0]?.configured_model_id || "");
      })
      .catch((reason) => {
        if (!cancelled) setModelLoadError(reason instanceof Error ? reason.message : copy.coreUnavailable);
      });
    return () => { cancelled = true; };
  }, [copy.coreUnavailable]);

  useEffect(() => {
    if (!selected) {
      setMarketPreview(null);
      setMarketPreviewLoading(false);
      return;
    }
    let cancelled = false;
    setMarketPreviewLoading(true);
    setMarketPreview(null);
    const timer = window.setTimeout(() => {
      void captureMarketSnapshot(selected)
        .then((snapshot) => {
          if (!cancelled) setMarketPreview(snapshot);
        })
        .catch(() => {
          if (!cancelled) setMarketPreview({ status: "UNAVAILABLE", error_code: "QUOTE_UNAVAILABLE" });
        })
        .finally(() => {
          if (!cancelled) setMarketPreviewLoading(false);
        });
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [selected]);

  const modelReference = (configuredModelId: string, role: ModelReference["role"]): ModelReference | undefined => {
    const model = configuredModels.find((item) => item.configured_model_id === configuredModelId);
    return model ? {
      configured_model_id: model.configured_model_id,
      connection_id: model.connection_id,
      configuration_version: model.configuration_version ?? 1,
      context_window_hint: model.context_window_hint,
      role,
    } : undefined;
  };

  const invalidateSearch = () => {
    searchSequence.current += 1;
    clearSearchTimeout();
    setSearchState("idle");
    setSearchResponse(null);
    setSearchError("");
  };

  const chooseMarket = (next: Market) => {
    invalidateSearch();
    setMarket(next);
    setSelected(null);
    setMarketCurrency(marketCatalog.find((item) => item.market === next)?.default_currency ?? "USD");
  };

  const findCompanies = async () => {
    if (searchState === "loading") return;
    if (requiresSecIdentity && !email.includes("@")) {
      setSearchError(copy.secRequired);
      setSearchState("failed");
      return;
    }
    const sequence = ++searchSequence.current;
    const searchMarket = market;
    const searchQuery = query.trim();
    if (!searchQuery) return;
    const requestId = typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    let timedOut = false;
    let timeout: number | undefined;
    const isCurrent = () => sequence === searchSequence.current && market === searchMarket && query.trim() === searchQuery;
    setSelected(null);
    setSearchResponse(null);
    setCopiedDiagnosticId("");
    setSearchState("loading");
    setSearchError("");
    try {
      timeout = window.setTimeout(() => {
        timedOut = true;
        if (isCurrent()) {
          setSearchState("failed");
          setSearchError(copy.searchFailed ?? copy.coreUnavailable);
        }
      }, 15_000);
      searchTimeout.current = timeout;
      await onSavePreferences({
        research_market: searchMarket,
        ...(requiresSecIdentity ? { sec_contact_profile: profile, sec_contact_email: email } : {}),
      });
      if (!isCurrent() || timedOut) return;
      const responsePromise = searchCompanies(searchQuery, searchMarket, requestId);
      const response = await responsePromise;
      if (!isCurrent() || timedOut) return;
      setSearchResponse(response);
      setSearchState(response.state);
      if (response.state === "empty") setSelected(null);
    } catch (reason) {
      if (isCurrent() && !timedOut) {
        const errorCode = reason instanceof Error ? reason.message.split(/[\s:]/, 1)[0] : "";
        setSearchError(searchErrorMessage(errorCode, copy));
        setSearchState("failed");
      }
    } finally {
      if (timeout !== undefined) window.clearTimeout(timeout);
      if (searchTimeout.current === timeout) searchTimeout.current = undefined;
    }
  };

  const launch = async (createAnother = false) => {
    if (launchInFlight.current) return;
    if (!selected || (requiresSecIdentity && !email.includes("@"))) {
      setSearchError(selected ? copy.secRequired : copy.chooseCompany);
      return;
    }
    const existing = activeResearchTasks.find((task) => ["queued", "running", "cancelling", "waiting_input", "interrupted"].includes(task.state)
      && (task.company.security_id && selected.security_id ? task.company.security_id === selected.security_id
        : task.company.ticker === selected.ticker));
    if (existing && !createAnother) { setDuplicateTask(existing); return; }
    setDuplicateTask(null);
    const primary = modelReference(primaryModelId, "primary");
    if (!primary) {
      setSearchError(modelLoadError || copy.modelsEmpty);
      return;
    }
    const comparisons = compareEnabled
      ? comparisonModelIds
          .map((id) => modelReference(id, "comparison"))
          .filter((item): item is ModelReference => Boolean(item))
      : [];
    if (visionPolicy.enabled && !visionFallback) {
      setSearchError(copy.visionMissing);
      return;
    }
    const runEnvelope = buildRunEnvelope(runBudgetLimits, priceQuote);
    if (!runEnvelope) {
      setRunBudgetError(copy.runBudgetInvalid);
      return;
    }
    setRunBudgetError("");
    launchInFlight.current = true;
    setLaunching(true);
    setSearchError("");
    try {
      await onSavePreferences({
        sec_contact_profile: profile,
        sec_contact_email: email,
        parallel_agents: String(parallelAgents),
        research_market: market,
      });
      const hasManualMarketSnapshot = Boolean(marketCap.trim() || marketPrice.trim());
      const hasValuationOverride = Boolean(
        marketCap.trim()
        || discountRate !== "10"
        || terminalGrowth !== "3"
      );
      await onStart({
        mode: "company",
        company: selected,
        download_filings: downloadFilings,
        pack_id: packId,
        ...(officialPack ? { research_options: {
          intensity, thinking: selectedThinking, independent_review: independentReview,
        } } : {}),
        model: primary,
        compare_enabled: comparisons.length > 0,
        comparison_models: comparisons,
        parallel_agents: parallelAgents,
        run_envelope: runEnvelope,
        auto_market_snapshot: true,
        ...(hasValuationOverride ? { valuation: {
          market_cap_billions: Number(marketCap) || 0,
          discount_rate_percent: Number(discountRate) || 10,
          terminal_growth_percent: Number(terminalGrowth) || 3,
        } } : {}),
        ...(hasManualMarketSnapshot ? { market_snapshot: {
          price: Number(marketPrice) || 0,
          market_cap_billions: Number(marketCap) || 0,
          currency: marketCurrency,
          as_of: marketAsOf,
        } } : {}),
        ...(visionFallback ? { vision_fallback: visionFallback } : {}),
      });
    } catch (reason) {
      const errorCode = reason instanceof Error ? reason.message.split(/[\s:]/, 1)[0] : "";
      setSearchError(errorCode ? searchErrorMessage(errorCode, copy, copy.launchFailed ?? copy.coreUnavailable) : (copy.launchFailed ?? copy.coreUnavailable));
    } finally {
      launchInFlight.current = false;
      setLaunching(false);
    }
  };

  const clearDraft = () => {
    if (launchInFlight.current) return;
    invalidateSearch();
    budgetPreviewGeneration.current += 1;
    const savedMarket = bootstrap.preferences.research_market || "US";
    setMarket(savedMarket);
    setProfile(bootstrap.preferences.sec_contact_profile || "personal");
    setEmail(bootstrap.preferences.sec_contact_email || "");
    setSelected(null); setQuery(""); setSearchResponse(null); setSearchState("idle");
    setSearchError(""); setCopiedDiagnosticId(""); setDuplicateTask(null); setMarketPreview(null);
    setPrimaryModelId(usableModels[0]?.configured_model_id ?? "");
    setComparisonModelIds([]); setCompareEnabled(false);
    setParallelAgents(bootstrap.preferences.parallel_agents === "true");
    setPackId(packs[0]?.pack_id ?? ""); setPackMessage(""); setDownloadFilings(true);
    setRunBudgetLimits({ max_input_tokens: "", max_output_tokens: "", max_total_tokens: "", max_calls: "", max_automatic_seconds: "", max_cost: "" });
    setPriceQuote(null); setRunBudgetPreview(null); setRunBudgetError(""); setRunBudgetPreviewLoading(false);
    setMarketPrice(""); setMarketCap(""); setMarketAsOf(new Date().toISOString().slice(0, 10));
    setMarketCurrency(marketCatalog.find((item) => item.market === savedMarket)?.default_currency ?? "USD");
    setDiscountRate("10"); setTerminalGrowth("3");
  };

  const previewRunBudget = async () => {
    const runEnvelope = buildRunEnvelope(runBudgetLimits, priceQuote);
    if (!runEnvelope || runBudgetPreviewLoading) {
      if (!runEnvelope) setRunBudgetError(copy.runBudgetInvalid);
      return;
    }
    setRunBudgetError("");
    setRunBudgetPreviewLoading(true);
    setRunBudgetPreview(null);
    const generation = ++budgetPreviewGeneration.current;
    try {
      const preview = await getResearchBudgetPreview(runEnvelope);
      if (generation !== budgetPreviewGeneration.current) return;
      setRunBudgetPreview(preview);
      const quote = preview.price_quote;
      setPriceQuote(quote && typeof quote === "object" && !Array.isArray(quote)
        ? quote as Record<string, unknown> : null);
    } catch {
      if (generation === budgetPreviewGeneration.current) setRunBudgetError(copy.runBudgetPreviewFailed);
    } finally {
      if (generation === budgetPreviewGeneration.current) setRunBudgetPreviewLoading(false);
    }
  };

  const importPack = async (file: File | undefined) => {
    if (!file) return;
    setPackMessage("");
    try {
      const installed = await installResearchPack(file);
      setPacks((current) => [
        ...current.filter((item) => item.pack_id !== installed.pack_id),
        installed,
      ]);
      setPackId(installed.pack_id);
      setPackMessage(copy.packInstalled);
    } catch {
      setPackMessage(copy.packFailed);
    }
  };

  const openSecHelp = async () => {
    try {
      await openExternalUrl(SEC_DEVELOPER_DOCS);
    } catch {
      setSearchError(copy.coreUnavailable);
    }
  };

  const openDisclosureHome = async () => {
    if (!marketProfile?.disclosure_home) return;
    try {
      await openExternalUrl(marketProfile.disclosure_home);
    } catch {
      setSearchError(copy.coreUnavailable);
    }
  };

  const chooseSearchCompany = (company: Company) => {
    if (searchResponse?.state === "unavailable" || company.identity_state === "unresolved_code") return;
    setSelected(company);
    setMarketCurrency(company.listing_currency || marketProfile?.default_currency || "USD");
    setSearchError("");
  };

  const copyDiagnostic = async (diagnosticId: string) => {
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(diagnosticId);
        copied = true;
      }
    } catch {
      // Fall through to the local copy fallback when clipboard permission is unavailable.
    }
    if (!copied) {
      try {
        const input = document.createElement("textarea");
        input.value = diagnosticId;
        input.setAttribute("readonly", "");
        input.style.position = "fixed";
        input.style.opacity = "0";
        document.body.appendChild(input);
        input.select();
        copied = document.execCommand("copy");
        input.remove();
      } catch {
        copied = false;
      }
    }
    setCopiedDiagnosticId(copied ? diagnosticId : "");
  };

  const searchStatusText = searchState === "loading" ? copy.searching
    : searchState === "ready" ? (copy.searchReady ?? "Verified results are ready.")
      : searchState === "empty" ? (copy.searchEmpty ?? "No matching official company was found.")
        : searchState === "degraded" ? (copy.searchDegraded ?? "Official search is incomplete; cached verified results may be selected.")
          : searchState === "unavailable" ? (copy.searchUnavailable ?? "Official search is unavailable; displayed codes are not verified and cannot be selected.")
        : searchState === "failed" ? ""
              : "";

  return (
    <div className="research-setup">
      <header className="setup-heading"><span className="eyebrow">OpenThesis</span><h2>{copy.setupTitle}</h2><p>{copy.setupBody}</p></header>
      <div className="setup-grid">
        <section className="setup-card">
          <span className="step-label">01</span><h3>{copy.selectedCompany}</h3>
          <div className="market-source-row">
            <label className="market-field"><span>{copy.market}</span><select value={market} onChange={(event) => chooseMarket(event.target.value as Market)}>
              <option value="US">{copy.usMarket}</option><option value="CN_A">{copy.aShareMarket}</option><option value="HK">{copy.hkMarket}</option>
            </select></label>
            {marketProfile?.disclosure_home && <button className="disclosure-button" type="button" onClick={() => void openDisclosureHome()}><ExternalLink size={14} />{copy.officialDisclosure}</button>}
          </div>
          {requiresSecIdentity && <>
          <div className="field-grid two-column">
            <label>{copy.secProfile}<select value={profile} onChange={(event) => setProfile(event.target.value)}>
              <option value="personal">{copy.personal}</option><option value="independent">{copy.independent}</option><option value="organization">{copy.organization}</option>
            </select></label>
            <label>{copy.secEmail}<input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" /></label>
          </div>
          <details className="sec-help">
            <summary>{copy.secHelp}</summary>
            <p>{copy.secHelpBody}</p>
            <button className="refresh-button" type="button" onClick={() => void openSecHelp()}><ExternalLink size={15} />{copy.openSecDocs}</button>
          </details>
          </>}
          <div className="search-row"><input aria-label={copy.companySearch} value={query} onChange={(event) => { invalidateSearch(); setSelected(null); setQuery(event.target.value); }} onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); void findCompanies(); } }} placeholder={copy.companySearch} />
            <button type="button" onClick={() => void findCompanies()} disabled={searchState === "loading" || !query.trim()}>{searchState === "loading" ? copy.searching : searchState === "failed" || searchState === "unavailable" ? (copy.searchRetry ?? copy.searchAction) : copy.searchAction}</button></div>
          <div className={`company-search-status ${searchState === "degraded" ? "warning" : ""}`} role="status" aria-live="polite" aria-atomic="true">{searchStatusText}</div>
          <span className="field-caption">{copy.commonCompanies}</span>
          <div className="company-chips">{bootstrap.common_companies.filter((company) => (company.market ?? "US") === market).map((company) => <button key={company.security_id || company.cik} type="button" data-selected={selected?.cik === company.cik || undefined} onClick={() => { setSelected(company); setMarketCurrency(company.listing_currency || marketProfile?.default_currency || "USD"); }}>{company.ticker}</button>)}</div>
          {searchResponse && (searchResponse.state === "unavailable"
            ? searchResponse.companies.filter((company) => company.identity_state === "unresolved_code")
            : searchResponse.companies).length > 0 && <div className="company-results" aria-label={copy.searchResults ?? copy.companySearch}>{(searchResponse.state === "unavailable"
              ? searchResponse.companies.filter((company) => company.identity_state === "unresolved_code")
              : searchResponse.companies).map((company) => {
            const selectable = searchResponse.state !== "unavailable" && company.identity_state !== "unresolved_code";
            return <button key={company.security_id || company.cik} type="button" disabled={!selectable} aria-disabled={!selectable} onClick={() => chooseSearchCompany(company)}><Building2 size={16} /><span><strong>{company.ticker}</strong>{company.name}{company.identity_state === "cached_verified" && <small>{copy.searchCachedIdentity ?? "Cached identity; confirm the warning before research."}</small>}{company.identity_state === "unresolved_code" && <small>{copy.searchUnverifiedIdentity ?? "Unverified code; it cannot start research."}</small>}</span></button>;
          })}</div>}
          {searchResponse?.diagnostics.map((diagnostic) => <div className="company-search-diagnostic" key={diagnostic.diagnostic_id}>
            <span>{searchErrorMessage(diagnostic.code, copy)}</span>
            <code>{diagnostic.diagnostic_id}</code>
            <button type="button" className="secondary-button" onClick={() => void copyDiagnostic(diagnostic.diagnostic_id)} aria-label={`${copy.copyDiagnosticId ?? "Copy diagnostic ID"}: ${diagnostic.diagnostic_id}`}>{copiedDiagnosticId === diagnostic.diagnostic_id ? (copy.diagnosticCopied ?? "Copied") : (copy.copyDiagnosticId ?? "Copy ID")}</button>
          </div>)}
          {searchResponse?.state === "unavailable" && onOpenVisionSettings && <button className="secondary-button network-settings-link" type="button" onClick={onOpenVisionSettings}>{copy.openNetworkSettings ?? "Open network settings"}</button>}
          {selected && <div className="selected-company"><Building2 size={18} /><span><strong>{selected.ticker}</strong>{selected.name}</span></div>}
          {selected && <MarketReadiness company={selected} language={bootstrap.preferences.ui_language} onSwitch={(company) => {
            chooseMarket(company.market || 'CN_A');
            setSelected(company);
            setQuery(company.ticker);
            setMarketCurrency(company.listing_currency || 'CNY');
          }} />}
          {selected && <p className="provider-hint" data-testid="market-snapshot-preview">
            {marketPreviewLoading ? copy.marketSnapshotLoading : marketPreview
              ? `${({ VERIFIED: copy.marketSnapshotVerified, STALE: copy.marketSnapshotStale, MANUAL: copy.marketSnapshotManual, CONFLICT: copy.marketSnapshotConflict, UNAVAILABLE: copy.marketSnapshotUnavailable } as const)[marketPreview.status]}${marketPreview.as_of ? ` · ${marketPreview.as_of}` : ""}${marketPreview.quote_currency || marketPreview.currency ? ` · ${marketPreview.quote_currency || marketPreview.currency}` : ""}`
              : copy.marketSnapshotUnavailable}
          </p>}
          <FxDetails snapshot={marketPreview} language={bootstrap.preferences.ui_language} />
          {selected?.industry_support === "financial_beta" && <p className="provider-hint">{copy.financeBeta}</p>}
          {searchError && <p className="inline-error" role="alert">{searchError}</p>}
        </section>

        <section className="setup-card">
          <span className="step-label">02</span><h3>{copy.primaryModel}</h3>
          {usableModels.length ? <>
            <ConfiguredModelPicker
              id={primaryModelPickerId}
              label={copy.primaryModel}
              models={usableModels}
              value={primaryModelId}
              onChange={setPrimaryModelId}
            />
            <label className="check-row"><input type="checkbox" checked={compareEnabled} onChange={(event) => setCompareEnabled(event.target.checked)} />{copy.compareModels}</label>
            {compareEnabled && <fieldset className="comparison-model-picker">
              <legend>{copy.comparisonModel}</legend>
              {usableModels.filter((model) => model.configured_model_id !== primaryModelId).map((model) => <label key={model.configured_model_id}>
                <input
                  type="checkbox"
                  checked={comparisonModelIds.includes(model.configured_model_id)}
                  onChange={(event) => setComparisonModelIds((current) => event.target.checked
                    ? Array.from(new Set([...current, model.configured_model_id]))
                    : current.filter((id) => id !== model.configured_model_id))}
                />
                <span><strong>{model.alias}</strong><small>{model.model_id}{isFreeModel(model) ? " · Free" : ""}</small></span>
              </label>)}
            </fieldset>}
            <label className="check-row"><input type="checkbox" checked={parallelAgents} aria-describedby={parallelHintId} onChange={(event) => setParallelAgents(event.target.checked)} />{copy.parallelAgents}</label>
            <p className="field-caption" id={parallelHintId}>{copy.parallelAgentsHint}</p>
            <p className="field-caption" data-testid="research-call-plan">{bootstrap.preferences.ui_language === "en"
              ? "The plan adapts to remaining research work. It prevents unchanged requests from repeating; estimates are not supplier bills, and only limits you set can pause cumulative work."
              : bootstrap.preferences.ui_language === "zh-Hant"
                ? "計畫會依剩餘研究工作調整，並阻止沒有變化的請求重複執行；估算不等於供應商帳單，只有你設定的上限會暫停累計工作。"
                : "计划会按剩余研究工作调整，并阻止没有变化的请求重复执行；估算不等于供应商账单，只有你设置的上限会暂停累计工作。"}</p>
          </> : <div className="model-picker-empty" role="status">
            <p>{modelLoadError || copy.modelsEmpty}</p>
            <button className="secondary-button" type="button" onClick={onOpenModelCenter}>{copy.modelCenter}</button>
          </div>}
        </section>

        <section className="setup-card wide-card">
          <span className="step-label">03</span><h3>{copy.researchPack}</h3>
          <div className="field-grid two-column">
            <label>{copy.researchPack}<select value={packId} onChange={(event) => setPackId(event.target.value)}>{packs.map((pack) => <option value={pack.pack_id} key={pack.pack_id}>{pack.name} · {pack.version}</option>)}</select></label>
            <label className="check-row standalone"><input type="checkbox" checked={downloadFilings} onChange={(event) => setDownloadFilings(event.target.checked)} />{copy.downloadFilings}</label>
          </div>
          <label className="pack-import">{copy.importPack}<input type="file" accept=".ot" onChange={(event) => void importPack(event.target.files?.[0])} /></label>
          {packMessage && <p className="pack-message" role="status">{packMessage}</p>}
          {officialPack ? <>
            <label>{optionCopy.depth}<select value={intensity} onChange={event => setIntensity(event.target.value as ResearchIntensity)}>
              {(["brief", "standard", "deep"] as const).map(level => <option key={level} value={level}>{optionCopy[level]}</option>)}
            </select></label>
            <details className="setup-disclosure advanced-settings">
              <summary>{optionCopy.advanced}</summary>
              <label>{optionCopy.thinking}<select value={selectedThinking} disabled={!thinkingLevels.length}
                onChange={event => setThinking(event.target.value as ResearchThinking)}>
                <option value="auto">{thinkingLevels.length ? optionCopy.auto : optionCopy.defaultThinking}</option>
                {thinkingLevels.map(level => <option key={level} value={level}>{optionCopy[level]}</option>)}
              </select></label>
              <label className="check-row">
                <input type="checkbox" checked={independentReview} onChange={event => setIndependentReview(event.target.checked)} />
                {optionCopy.review}
              </label>
            </details>
          </> : <p className="field-caption">{optionCopy.pack}</p>}
          <section className="run-budget-settings" aria-labelledby={budgetTitleId}>
            <h4 id={budgetTitleId}>{copy.runBudgetTitle}</h4>
            <p className="field-caption" data-testid="run-budget-adaptive">{copy.runBudgetAdaptive}</p>
            <p className="field-caption">{copy.runBudgetAdaptiveSummary}</p>
            <details className="setup-disclosure run-budget-optional-limits">
              <summary>{copy.runBudgetOptionalLimits}</summary>
              <p className="field-caption">{copy.runBudgetOptionalHint}</p>
              <div className="run-budget-limits">
                {RUN_LIMIT_FIELDS.map(({ key, copyKey, integer }) => <label key={key}>
                  {copy[copyKey]}
                  <input aria-label={copy[copyKey]} type="number" min="0" step={integer ? "1" : "any"}
                    disabled={key === "max_cost" && !priceQuote}
                    value={runBudgetLimits[key]} onChange={(event) => {
                      setRunBudgetLimits((current) => ({ ...current, [key]: event.target.value }));
                      setRunBudgetPreview(null);
                      setRunBudgetError("");
                    }} />
                  {key === "max_cost" && !priceQuote && <small className="field-caption">{copy.runBudgetQuoteRequired}</small>}
                </label>)}
              </div>
            </details>
            <p className="field-caption" data-testid="run-budget-disclaimer">{copy.runBudgetDisclaimer}</p>
            <div className="action-row run-budget-preview-row">
              <button className="secondary-button" type="button" disabled={runBudgetPreviewLoading || !buildRunEnvelope(runBudgetLimits, priceQuote)} onClick={() => void previewRunBudget()}>
                {runBudgetPreviewLoading ? copy.runBudgetPreviewing : copy.runBudgetPreview}
              </button>
              {runBudgetPreview && <span className="run-budget-preview" data-testid="run-budget-preview-result" role="status">
                {copy.runBudgetCostLabel}: {runBudgetPreview.price_status !== "known" || runBudgetPreview.estimated_cost === null
                  ? copy.runBudgetPriceUnknown
                  : runBudgetPreview.estimated_cost.toLocaleString(bootstrap.preferences.ui_language === "en" ? "en-US" : "zh-CN")}
                {runBudgetPreview.workload_status === "pending_material_compilation" && ` · ${copy.runBudgetWorkloadPending}`}
              </span>}
            </div>
            {runBudgetError && <p className="inline-error" role="alert">{runBudgetError}</p>}
          </section>
          <section className="action-row vision-policy-summary" data-testid="vision-policy-summary" aria-labelledby={visionTitleId}>
            <div className="vision-policy-copy">
              <h4 id={visionTitleId}>{copy.visionSettingsTitle}</h4>
              <p className="field-caption">{copy.visionSettingsSummary}</p>
              <p className="provider-hint">{visionPolicy.enabled && visionFallback
                ? `${visionPolicy.provider === "mineru_flash"
                  ? copy.visionMineru
                  : usableModels.find((item) => item.configured_model_id === visionPolicy.model?.configured_model_id)?.alias
                    ?? copy.visionConfiguredModel} · ${visionPolicy.approval_mode === "review_each_plan"
                      ? copy.visionApprovalEach
                      : copy.visionApprovalResearch}`
                : visionPolicy.enabled ? copy.visionMissing : copy.visionSettingsDisabled}</p>
            </div>
            {onOpenVisionSettings && <button className="secondary-button" type="button" onClick={onOpenVisionSettings}>{copy.openVisionSettings}</button>}
          </section>
          <details className="setup-disclosure advanced-settings"><summary>{copy.advancedValuation}</summary><p className="field-caption">{copy.manualDataHint}</p><div className="field-grid three-column">
            <label>{copy.manualPrice}<input inputMode="decimal" value={marketPrice} onChange={(event) => setMarketPrice(event.target.value)} /></label>
            <label>{copy.manualCurrency}<select value={marketCurrency} onChange={(event) => setMarketCurrency(event.target.value)}>{[marketProfile?.default_currency, selected?.listing_currency, selected?.reporting_currency, "USD", "CNY", "HKD"].filter((item, index, all): item is string => Boolean(item) && all.indexOf(item) === index).map((currency) => <option key={currency} value={currency}>{currency}</option>)}</select></label>
            <label>{copy.manualAsOf}<input type="date" value={marketAsOf} onChange={(event) => setMarketAsOf(event.target.value)} /></label>
            <label>{copy.marketCap}<input inputMode="decimal" value={marketCap} onChange={(event) => setMarketCap(event.target.value)} /></label>
            <label>{copy.discountRate}<input inputMode="decimal" value={discountRate} onChange={(event) => setDiscountRate(event.target.value)} /></label>
            <label>{copy.terminalGrowth}<input inputMode="decimal" value={terminalGrowth} onChange={(event) => setTerminalGrowth(event.target.value)} /></label>
          </div></details>
          {duplicateTask && <div className="task-duplicate-notice" role="status">
            <p>{bootstrap.preferences.ui_language === "en" ? "This company already has an active task." : bootstrap.preferences.ui_language === "zh-Hant" ? "這家公司已有進行中的任務。" : "这家公司已有进行中的任务。"}</p>
            <div className="action-row">
              {onOpenTask && <button className="secondary-button" type="button" onClick={() => onOpenTask(duplicateTask.job_id)}>{bootstrap.preferences.ui_language === "en" ? "View existing task" : bootstrap.preferences.ui_language === "zh-Hant" ? "檢視現有任務" : "查看现有任务"}</button>}
              <button className="secondary-button" type="button" disabled={launching} onClick={() => void launch(true)}>{bootstrap.preferences.ui_language === "en" ? "Create another research" : bootstrap.preferences.ui_language === "zh-Hant" ? "仍建立新研究" : "仍创建新研究"}</button>
            </div>
          </div>}
          <div className="action-row research-draft-actions">
            <button className="secondary-button" type="button" disabled={launching} onClick={clearDraft}>
              {getResearchTaskCopy(bootstrap.preferences.ui_language).clearDraft}
            </button>
            <button className="primary-button" type="button" disabled={!selected || launching} aria-busy={launching}
              onClick={() => void launch()}>{launching ? (copy.launchingResearch ?? copy.searching) : selected ? copy.launchResearch : copy.chooseCompany}</button>
          </div>
        </section>
      </div>
    </div>
  );
}

function isFreeModel(model: ConfiguredModelSummary): boolean {
  return model.billing_class === "free_tier"
    || model.billing_class === "local_no_provider_fee"
    || model.free_tier;
}

function searchErrorMessage(code: string, copy: ResearchCopy, fallback = copy.searchErrorGeneric ?? copy.coreUnavailable): string {
  switch (code) {
    case "SOURCE_NETWORK_UNAVAILABLE": return copy.searchErrorNetwork ?? fallback;
    case "SOURCE_DNS_POLICY_BLOCKED": return copy.searchErrorDns ?? fallback;
    case "DNS_POLICY_BLOCKED": return copy.searchErrorDns ?? fallback;
    case "SOURCE_RATE_LIMITED": return copy.searchErrorRateLimit ?? fallback;
    case "RATE_LIMITED": return copy.searchErrorRateLimit ?? fallback;
    case "SOURCE_IDENTITY_INVALID": return copy.searchErrorIdentity ?? fallback;
    case "IDENTITY_INVALID": return copy.searchErrorIdentity ?? fallback;
    default: return fallback;
  }
}

function ConfiguredModelPicker({ id, label, models, value, onChange }: {
  id: string;
  label: string;
  models: ConfiguredModelSummary[];
  value: string;
  onChange: (value: string) => void;
}) {
  return <label className="configured-model-picker" htmlFor={id}>
    <span>{label}</span>
    <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
      {models.map((model) => <option key={model.configured_model_id} value={model.configured_model_id}>
        {model.alias} · {model.model_id}{isFreeModel(model) ? " · Free" : ""}
      </option>)}
    </select>
  </label>;
}
