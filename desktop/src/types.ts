export type Language = "zh-CN" | "zh-Hant" | "en";

export type UiLanguageMode = "system" | "manual";

export type Preferences = {
  ui_language: Language;
  report_language: Language;
  ui_language_mode?: UiLanguageMode;
  sidebar_collapsed: string;
  parallel_agents: string;
  research_market?: Market;
  /** Serialized VisionFallbackPolicy returned by the settings store. */
  vision_fallback_policy?: string;
  /** Serialized official-network policy returned by the settings store. */
  official_network_policy?: string;
  /** Optional local PP-StructureV3 runtime; disabled unless explicitly opted in. */
  local_structure_enabled?: string;
  [key: string]: string | undefined;
};

export type OfficialNetworkPolicy = {
  version: "official-network-v1";
  connect_proxy: string;
  host_profiles: Record<string, string[]>;
};

export type Company = {
  cik: string;
  ticker: string;
  name: string;
  exchange: string;
  issuer_id?: string;
  market?: Market;
  security_id?: string;
  listing_currency?: string;
  reporting_currency?: string;
  accounting_standard?: string;
  industry?: string;
  industry_support?: "standard" | "financial_beta";
  identity_state?: "official_verified" | "cached_verified" | "unresolved_code";
  identity_source?: string;
  identity_verified_at?: string;
  source_url?: string;
  research_readiness?: {
    recommended: boolean;
    consecutive_years: number;
    reason: string;
    alternative?: Company;
  };
};

export type Market = "US" | "CN_A" | "HK";

export type CompanySearchState = "ready" | "empty" | "degraded" | "unavailable";

export type CompanySearchDiagnostic = {
  code: string;
  diagnostic_id: string;
};

export type CompanySearchResponse = {
  contract: "openthesis.company-search.v2";
  request_id: string;
  query: string;
  market: Market;
  state: CompanySearchState;
  companies: Company[];
  diagnostics: CompanySearchDiagnostic[];
};

export type MarketProfile = {
  market: Market;
  label_zh: string;
  label_zh_hant?: string;
  label_en: string;
  exchanges: string[];
  default_currency: string;
  requires_sec_identity: boolean;
  disclosure_home: string;
};

export type OtDiagnostic = {
  code: string;
  severity: "error" | "warning" | "info";
  path: string;
  message: string;
};

export type OtDraft = {
  package: {
    id: string;
    name: string;
    version: string;
    kind: string;
    description: string;
    license: string;
  };
  settings: {
    horizon_years: number;
    evidence_policy?: { annual_history_years: number };
    depth: number;
    risk_emphasis: number;
    report_language: Language;
    [key: string]: unknown;
  };
  workflow: {
    steps: Array<{
      id: string;
      role: string;
      depends_on: string[];
      prompt: string;
      output_schema: string;
    }>;
  };
  outputs: {
    formats: string[];
    include_evidence: boolean;
    deterministic_transforms: string[];
  };
  ui: Record<string, unknown>;
  model_requirements: {
    capabilities: string[];
    preferred_profile_alias: string | null;
  };
  dependencies: unknown[];
  relationships: unknown[];
  optional_extensions: Record<string, unknown>;
};

export type OtValidationResult = {
  valid: boolean;
  diagnostics: OtDiagnostic[];
};

export type OtCompileResult = OtValidationResult & {
  filename?: string;
  data_base64?: string;
  content_identity?: string;
  manifest?: Record<string, unknown>;
};

export type OtSuggestion = {
  accepted: boolean;
  path: string;
  before: unknown;
  after: unknown;
  diagnostics: OtDiagnostic[];
};
export type ResearchPackSummary = {
  pack_id: string;
  name: string;
  version: string;
  content_hash: string;
};

export type ModelRole = "primary" | "comparison" | "verification" | "vision" | "ot_assistant";

export type ModelReference = {
  configured_model_id: string;
  connection_id?: string;
  configuration_version: number;
  role: ModelRole;
  context_window_hint?: number | null;
};

export type ModelSelection = ModelReference;

export type RecoveryStageTarget =
  | "model-stages"
  | "growth"
  | "counter-analysis"
  | "forecast-scenarios"
  | "synthesis";

export type RecoveryActionRejection = {
  run_id: string;
  recovery_plan: NonNullable<ResearchReport["recovery_plan"]>;
  recovery_action_rejected: { code: string };
};

export type ProviderModelPreset = {
  model_id: string;
  alias: string;
  capabilities: string[];
  billing_class: string;
};

export type ProviderDefinition = {
  provider_id: string;
  display_name: string;
  category: "cloud" | "local" | "custom";
  region: string;
  base_url: string;
  help_url: string;
  requires_api_key: boolean;
  supports_discovery: boolean;
  free_hint: boolean;
  allowed_hosts: string[];
  recommended_models?: ProviderModelPreset[];
  models_path?: string | null;
  default_test_model_id?: string | null;
};

export type ProviderConnectionSummary = {
  protocol?: "chat_completions" | "ollama";
  capability_profile?: ConnectionCapabilityProfile | null;
  transport?: ConnectionTransportSettings;
  connection_id: string;
  provider_id: string;
  display_name: string;
  region: string;
  endpoint: string;
  credential_version: number;
  has_secret: boolean;
  enabled: boolean;
  status?: string;
  last_tested_at?: number | null;
  last_error_code?: string | null;
  configuration_version?: number;
};

export type ConnectionCapabilityProfile = {
  source?: "legacy" | "compatible_default" | "official" | "user";
  json_output: "prompt_json" | "json_object";
  stream: "none" | "sse" | "ndjson";
  include_usage: boolean;
  usage: "unknown" | "openai" | "deepseek" | "ollama";
  output_parameter: "unknown" | "max_tokens" | "max_completion_tokens" | "num_predict";
  output_semantics: "unknown" | "total_generated_tokens_including_reasoning" | "visible_output_tokens_only";
  output_limit: number | null;
  allow_unbounded_output: boolean;
  upstream: "unknown" | "direct" | "proxy";
  thinking_protocol?: "deepseek_chat" | "openai_effort" | null;
};

export type ConnectionTransportSettings = {
  endpoint_mode: "base" | "full_request";
  models_endpoint: string | null;
  network_mode: "system" | "direct" | "proxy";
  proxy_url: string | null;
};

export type ModelTestEvent = {
  protocol: "model-events-v1";
  context: {request_id: string; run_id: string; stage_id: string; generation: number; attempt_id: string};
  seq: number;
  kind: "activity" | "content" | "result" | "error";
  data: {state?: string; bytes?: number; code?: string; [key: string]: unknown};
};

export type ModelDirectory = {
  source: string; retrieved_at: string; license: string;
  models: {provider_id: string; model_id: string; name: string; context: number | null; output: number | null;
    input_price: number | null; output_price: number | null; cache_read_price: number | null;
    image_input: boolean | null; structured_output: boolean | null;}[];
};

export type ConfiguredModelSummary = {
  configured_model_id: string;
  connection_id: string;
  model_id: string;
  alias: string;
  free_tier: boolean;
  billing_class: "local_no_provider_fee" | "free_tier" | "paid" | "unknown";
  free_source_url: string | null;
  free_verified_at: number | null;
  enabled: boolean;
  capabilities: string[];
  health_status: "unverified" | "ready" | "error" | string;
  last_discovered_at: number | null;
  context_window_hint: number | null;
  temperature: number | null;
  timeout_seconds: number;
  configuration_version: number;
  thinking_levels?: Array<Exclude<ResearchThinking, "auto">>;
  connection_enabled?: boolean;
  credential_available?: boolean;
  capability_checks?: {
    capability: "text_chat" | "structured_json" | "vision";
    status: "ready" | "error" | "unverified";
    checked_at: number;
    error_code: string | null;
    retry_after_seconds: number | null;
    model_configuration_version: number;
    connection_configuration_version: number;
    credential_version: number;
  }[];
};

export type DiscoveredModel = {
  model_id: string;
  alias: string;
  billing_class: string;
  capabilities: string[];
};

export type VisionFallbackSelection = {
  enabled: boolean;
  consent: boolean;
  provider: "mineru_flash" | "configured_model";
  model?: ModelReference;
  language?: "auto" | "ch" | "en";
  require_page_approval: true;
  approval_mode: "review_each_plan" | "approve_current_research";
};

/**
 * Persisted, user-controlled policy for the financial-page visual fallback.
 *
 * This is deliberately separate from VisionFallbackSelection: the latter is
 * a per-run immutable snapshot, while this policy is a revocable setting.
 * Keeping the versions in the payload lets the core require fresh consent
 * when provider terms or the authorization scope changes.
 */
export type VisionFallbackPolicy = {
  schema_version: 1;
  policy_version: 1;
  scope_version: 1;
  enabled: boolean;
  provider: "mineru_flash" | "configured_model";
  model?: ModelReference;
  approval_mode: "review_each_plan" | "approve_current_research";
  standing_authorization: boolean;
  authorization_scope: "financial_failed_pages";
  provider_terms_version: 1;
  authorized_at?: string;
  revoked_at?: string;
};

export const VISION_FALLBACK_POLICY_VERSION = 1 as const;
export const VISION_FALLBACK_SCOPE_VERSION = 1 as const;
export const VISION_FALLBACK_PROVIDER_TERMS_VERSION = 1 as const;

export function defaultVisionFallbackPolicy(): VisionFallbackPolicy {
  return {
    schema_version: VISION_FALLBACK_POLICY_VERSION,
    policy_version: VISION_FALLBACK_POLICY_VERSION,
    scope_version: VISION_FALLBACK_SCOPE_VERSION,
    enabled: false,
    provider: "mineru_flash",
    approval_mode: "review_each_plan",
    standing_authorization: false,
    authorization_scope: "financial_failed_pages",
    provider_terms_version: VISION_FALLBACK_PROVIDER_TERMS_VERSION,
  };
}

/** Parse only the persisted policy; old per-run consent is never migrated. */
export function parseVisionFallbackPolicy(value: string | undefined): VisionFallbackPolicy {
  const fallback = defaultVisionFallbackPolicy();
  if (!value) return fallback;
  try {
    const parsed = JSON.parse(value) as Partial<VisionFallbackPolicy>;
    if (parsed.schema_version !== VISION_FALLBACK_POLICY_VERSION
      || parsed.policy_version !== VISION_FALLBACK_POLICY_VERSION
      || parsed.scope_version !== VISION_FALLBACK_SCOPE_VERSION
      || parsed.provider_terms_version !== VISION_FALLBACK_PROVIDER_TERMS_VERSION
      || (parsed.provider !== "mineru_flash" && parsed.provider !== "configured_model")
      || (parsed.approval_mode !== "review_each_plan" && parsed.approval_mode !== "approve_current_research")
      || parsed.authorization_scope !== "financial_failed_pages") {
      return { ...fallback, enabled: parsed.enabled === true, provider: parsed.provider === "configured_model" ? "configured_model" : "mineru_flash" };
    }
    return {
      ...fallback,
      ...parsed,
      standing_authorization: parsed.standing_authorization === true,
      enabled: parsed.enabled === true,
      ...(parsed.provider === "configured_model" && parsed.model ? { model: parsed.model } : {}),
    } as VisionFallbackPolicy;
  } catch {
    return fallback;
  }
}

export function isCurrentVisionFallbackPolicy(policy: VisionFallbackPolicy): boolean {
  return policy.schema_version === VISION_FALLBACK_POLICY_VERSION
    && policy.policy_version === VISION_FALLBACK_POLICY_VERSION
    && policy.scope_version === VISION_FALLBACK_SCOPE_VERSION
    && policy.provider_terms_version === VISION_FALLBACK_PROVIDER_TERMS_VERSION;
}

/** Convert the current policy to an immutable per-run request snapshot. */
export function visionFallbackSelectionFromPolicy(
  policy: VisionFallbackPolicy,
  language: "auto" | "ch" | "en",
): VisionFallbackSelection | undefined {
  if (!policy.enabled || !policy.standing_authorization || !isCurrentVisionFallbackPolicy(policy)) return undefined;
  if (policy.provider === "configured_model" && !policy.model) return undefined;
  return {
    enabled: true,
    consent: true,
    provider: policy.provider,
    ...(policy.model ? { model: policy.model } : {}),
    language,
    require_page_approval: true,
    approval_mode: policy.approval_mode,
  };
}

export type ResearchIntensity = "brief" | "standard" | "deep";
export type ResearchThinking = "auto" | "off" | "low" | "medium" | "high" | "max";

export type ResearchRequest = {
  research_options?: { intensity: ResearchIntensity; thinking: ResearchThinking; independent_review: boolean };
  client_request_id?: string;
  allow_partial_research?: boolean;
  mode: "demo" | "company";
  company?: Company;
  download_filings?: boolean;
  pack_id?: string;
  model?: ModelSelection;
  compare_enabled?: boolean;
  comparison_models?: ModelSelection[];
  parallel_agents?: boolean;
  valuation?: {
    market_cap_billions: number;
    discount_rate_percent: number;
    terminal_growth_percent: number;
    horizon_years?: number;
  };
  auto_market_snapshot?: boolean;
  market_snapshot?: {
    price: number;
    market_cap_billions: number;
    currency: string;
    as_of: string;
  };
  vision_fallback?: VisionFallbackSelection;
  run_envelope?: AdaptiveResearchRunEnvelope;
};

export type AdaptiveResearchRunEnvelope = {
  policy: "adaptive";
  mode: "adaptive";
  user_hard_limits: UserHardLimits;
  max_input_tokens: number | null;
  max_output_tokens: number | null;
  max_total_tokens: number | null;
  max_calls: number | null;
  max_automatic_seconds: number | null;
  max_cost: number | null;
  warning_seconds: number;
  price_quote?: Record<string, unknown> | null;
};

export type LegacyResearchRunEnvelope = {
  policy?: "standard" | "deep";
  mode: "standard" | "deep";
  max_input_tokens: number;
  max_output_tokens: number;
  max_total_tokens: number;
  max_calls: number;
  max_automatic_seconds: number;
  warning_seconds: number;
};

export type ResearchRunEnvelope = AdaptiveResearchRunEnvelope | LegacyResearchRunEnvelope;

export type UserHardLimits = {
  max_calls: number | null;
  max_input_tokens: number | null;
  max_output_tokens: number | null;
  max_total_tokens: number | null;
  max_automatic_seconds: number | null;
  max_cost: number | null;
};

export type ResearchBudgetPreview = {
  schema: "openthesis.research-budget-preview.v1";
  user_envelope: ResearchRunEnvelope;
  estimated_cost: number | null;
  price_status: string;
  workload_status: string;
  [key: string]: unknown;
};

export type ResearchDiagnostics = {
  schema: "openthesis.research-diagnostics.v1";
  run: {
    run_id: string;
    status: string;
    started_at?: string | null;
    completed_at?: string | null;
    wall_elapsed_seconds?: number | null;
  };
  calls?: Array<Record<string, unknown>>;
  totals?: Record<string, { value: number | null; known_sum: number; unknown_attempts: number }>;
  attempt_count?: number;
  physical_requests?: number;
  unknown_outcomes?: number;
  cache_hit_rate?: number | null;
  cache_evidence?: string;
  actual_cost: { amount: number | null; currency: string | null; status: string };
  critical_path?: Record<string, unknown>;
  budget?: Record<string, unknown> | null;
  financial?: Record<string, unknown>;
  quality?: Record<string, unknown>;
  [key: string]: unknown;
};

export type MarketSnapshotPreview = {
  status: "VERIFIED" | "STALE" | "MANUAL" | "UNAVAILABLE" | "CONFLICT";
  price?: number | null;
  market_cap?: number | null;
  quote_currency?: string;
  valuation_currency?: string;
  currency?: string;
  as_of?: string;
  provider?: string;
  cache?: string;
  error_code?: string;
  fx_rate?: number | null;
  fx_as_of?: string;
  fx_source?: string;
  warnings?: string[];
};

export type ResearchRunSummary = {
  report_revision_id?: string;
  report_readiness?: { state: string; complete: boolean; missing_stages: string[] };
  run_id: string;
  ticker: string;
  company_name: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  report_language: Language;
  market?: Market;
  exchange: string;
  listing_currency?: string;
  reporting_currency?: string;
  industry_support?: "standard" | "financial_beta";
};

export type BootstrapResult = {
  contract_version: string;
  app_version: string;
  build_info?: {
    version: string;
    commit: string;
    build_time_utc: string;
    contract_version: string;
    build_id: string;
  };
  capabilities: string[];
  preferences: Preferences;
  recent_runs: ResearchRunSummary[];
  common_companies: Company[];
  market_catalog?: MarketProfile[];
  research_packs: ResearchPackSummary[];
  interrupted_runs: number;
};

export type FinancialRetryResult = {
  mode: "retry" | "rebuild" | string;
  targets: string[];
  downloaded: string[];
  accepted: string[];
  rejected: string[];
  status: "succeeded" | "partial" | "failed" | string;
  error: string;
  updated_artifacts: string[];
  terminal_state?: string;
  diagnostics?: string[];
  freshness?: string;
  next_action?: string;
  research_can_continue?: boolean;
  capabilities?: Record<string, boolean>;
  scoped_issues?: Array<{
    source_accession: string;
    period_end: string;
    fiscal_period: string;
    concepts: string[];
    fact_ids: string[];
    issues: string[];
    capability_scope: string;
  }>;
};

export type FinancialDiagnostics = {
  schema: string;
  app: { version: string; contract_version: string };
  run: { run_id: string; status: string };
  company: Record<string, string> & { ticker?: string };
  financial_status: {
    state: string;
    annual_state?: string;
    interim_state?: string;
    overall_state?: string;
    interim_pending_periods?: string[];
    expected_periods: string[];
    available_periods: string[];
    missing_periods: string[];
    unverified_periods: string[];
    attempt_count: number;
    last_stage: string;
    updated_at: string;
    next_action: string;
    snapshot_stale: boolean;
    failure_layer?: "runtime" | "source" | "ocr" | "extraction" | "validation" | "ready";
    runtime_repair_required?: boolean;
    has_research_output?: boolean;
    quality_summary?: Record<string, number>;
  };
  recovery_cases: Array<{
    accession_number: string;
    period: string;
    pages: number[];
    fields: string[];
    stage: string;
    error_code: string;
    raw_error_code?: string;
    attempts: number;
    status: string;
    next_action: string;
    freshness: string;
  }>;
  issues: Array<Record<string, string>>;
  active_compatibility_pack: Record<string, string> | null;
};

export type ResearchReport = {
  run_id: string;
  report_task?: Pick<ResearchJob, "job_id" | "state"> | null;
  research_intensity?: ResearchIntensity;
  can_review_saved?: boolean;
  independent_review?: { state: "disabled" | "pending" | "completed" | "unknown";
    reviewed_claims: number; contradictions: number; unresolved_claims?: number } | null;
  reading_details?: string;
  reading_body?: string;
  call_plan?: ModelCallPlan | null;
  report_contract_version?: string;
  report_revision_id?: string | null;
  report_input_generation?: string;
  report_read_state?: "ready" | "partial" | "diagnostic_only";
  is_substantive?: boolean;
  visible_sections?: Array<{
    section_id: string;
    title: string;
    source_artifact_ids: string[];
    verification_state: "verified" | "partial" | "unverified" | "needs_review" | string;
    is_substantive: boolean;
    diagnostic_code?: string;
  }>;
  report_read_diagnostics?: Array<{ code: string; location: string }>;
  ticker: string;
  company_name: string;
  status: string;
  report_language: Language;
  market?: Market;
  exchange?: string;
  listing_currency?: string;
  reporting_currency?: string;
  industry_support?: "standard" | "financial_beta";
  market_snapshot?: ResearchRequest["market_snapshot"] | null;
  retryable_synthesis?: boolean;
  retryable_model_stages?: boolean;
  synthesis_error_code?: string;
  retryable_growth?: boolean;
  recovery_plan?: {
    target: RecoveryStageTarget;
    stages: string[];
    reason: string;
    error_code?: string;
    input_artifact_ids: string[];
    plan_hash: string;
    available: boolean;
    requires_new_attempt_authorization?: boolean;
    unknown_stages?: string[];
    request_in_progress?: boolean;
    operations?: { code: string; stages: string[]; requires_provider: boolean;
      requires_confirmation: boolean; possible_duplicate_charge?: boolean }[];
    actions?: { code: "revalidate_local" | "retry_generation" | "repair_sources" | "wait_remote" | "change_configuration";
      stage_id: string; reason: string; expected_version: string; requires_provider: boolean; requires_confirmation: boolean }[];
    stage_statuses?: Record<string, { stage_id: string; generation: number; generation_state: string;
      verification_state: string; candidate_ref: string; error_code: string; input_digest: string }>;
  };
  recovery_action_rejected?: { code: string; reason?: string; latest_plan_hash?: string };
  attempt_complete?: boolean;
  research_complete?: boolean;
  action_required?: boolean;
  report_readiness?: {
    state: "complete" | "substantive_partial" | "action_required" | "failed" | string;
    complete: boolean;
    substantive_sections?: string[];
    missing_sections?: string[];
    missing_stages?: string[];
    issues?: string[];
    recovery_action?: string;
  };
  financial_retry?: FinancialRetryResult;
  financial_report_refresh?: {
    status: "succeeded" | "failed" | string;
    updated_artifacts?: string[];
  };
  financial_status?: {
    state: "complete" | "incomplete" | "warning" | "unavailable";
    annual_state?: string;
    interim_state?: string;
    overall_state?: string;
    interim_pending_periods?: string[];
    retryable: boolean;
    history_years: number;
    expected_periods: string[];
    available_periods: string[];
    missing_periods: string[];
    unverified_periods?: string[];
    nodes: Array<{ period: string; state: string; comparison_only: boolean }>;
    issues: Array<{ period: string; stage: string; code: string; status: string }>;
    attempt_count: number;
    last_stage: string;
    last_error: string;
    updated_at: string;
    next_action: string;
    model_calls: number;
    token_delta: number;
    snapshot_stale?: boolean;
    failure_layer?: "runtime" | "source" | "ocr" | "extraction" | "validation" | "ready";
    runtime_repair_required?: boolean;
    has_research_output?: boolean;
    local_structure?: {
      available: boolean;
      enabled: boolean;
      error_code: string;
    };
    recovery_cases?: Array<{
      accession_number: string;
      period?: string;
      pages?: number[];
      fields?: string[];
      stage: string;
      error_code: string;
      raw_error_code?: string;
      attempts: number;
      status: string;
      next_action: string;
      diagnostics?: Record<string, string>;
    }>;
  };
  reproducibility?: {
    model_configuration: Record<string, unknown>;
    research_configuration: Record<string, unknown>;
    data_snapshot: Record<string, unknown>;
  };  markdown: string;
  html: string;
};

export type FilingProgressStatus =
  | "queued"
  | "cache-check"
  | "cache-hit"
  | "indexing"
  | "local-parsing"
  | "local-validating"
  | "cloud-awaiting-approval"
  | "cloud-processing"
  | "canonical-compiling"
  | "validated"
  | "blocked"
  | "failed"
  | "cancelled"
  | "parsed"
  | "usable"
  | "partial"
  | "historical"
  | "not-applicable"
  | "needs-action"
  | (string & {});

export type FilingAvailability =
  | "complete"
  | "usable"
  | "partial"
  | "none"
  | "historical"
  | "not-applicable"
  | "needs-action"
  | "needs_action"
  | (string & {});

export type ModelCallStatus = {
  usage_source?: string;
  usage_contract?: string;
  physical_attempt?: boolean;
  reuse_summary?: { local_result_reuses: number; saved_judgments: number };
  call_plan?: Partial<ModelCallPlan> | null;
  configured_model_id?: string;
  model_id?: string;
  alias?: string;
  provider_id?: string;
  request_id: string;
  attempt_id: string;
  stage_id: string;
  generation: number;
  state: string;
  elapsed_seconds: number;
  idle_seconds?: number | null;
  first_content_seconds?: number | null;
  phase_seconds?: Record<string, number>;
  content_bytes?: number;
  reasoning_bytes?: number;
  remote_status_unconfirmed?: boolean;
  cancel_requested?: boolean;
  purpose?: string;
  diagnostics?: {
    input_bytes?: number | null;
    thinking_requested?: ResearchThinking;
    thinking_sent?: Exclude<ResearchThinking, "auto">;
    input_tokens_estimate?: number | null;
    token_counting_method?: string | null;
    tokenizer?: string | null;
    context_tokens_hint?: number | null;
    usage?: Partial<Record<"reasoning_tokens" | "answer_tokens", number | null>>;
  } | null;
  usage?: Partial<Record<"input_tokens" | "output_tokens" | "cache_read_input_tokens" | "cache_write_input_tokens", number | null>>;
};

export type PendingBudgetGap = {
  gap_id: string;
  stage_id: string;
  purpose: string;
  input_estimate: number;
  output_limit: number;
  diagnostic_code: string;
};

export type ModelCallPlan = {
  schema?: string;
  plan_digest: string;
  policy?: "adaptive" | "legacy_default" | "user_explicit" | string;
  forecast?: ModelCallForecast | null;
  initial_forecast?: ModelCallForecast | null;
  user_hard_limits?: UserHardLimits | null;
  limit_source?: "adaptive" | "legacy_default" | "user_explicit" | "unknown" | string;
  forecast_exceeded?: string[];
  adaptive_resume_available?: boolean;
  migration_choice_required?: boolean;
  max_calls: number | null;
  max_input_estimate: number | null;
  max_output_tokens: number | null;
  time_warning?: boolean;
  remaining_calls?: number | null;
  remaining_input_tokens?: number | null;
  remaining_output_tokens?: number | null;
  pending_budget_gaps: PendingBudgetGap[];
  user_extensions?: Array<{ gap_ids: string[]; approved_at: number }>;
};

export type ModelCallForecast = {
  max_calls?: number | null;
  max_input_estimate?: number | null;
  max_output_tokens?: number | null;
  expected_seconds?: number | null;
  estimated_cost?: number | null;
};

export type ModelCallHistoryPage = {
  revision: string | number;
  calls: ModelCallStatus[];
  next_cursor: string | null;
};

export type ResearchTaskState = "queued" | "running" | "waiting_input" | "interrupted" | "cancelling" | "completed" | "failed" | "cancelled";
export type ResearchResultAccess = "none" | "saved" | "recovery";

export type ResearchTaskSummary = {
  job_id: string;
  run_id: string;
  state: ResearchTaskState;
  revision: number;
  operation_type: string;
  company: { name: string; ticker: string; security_id?: string };
  model: string;
  stage: string;
  message: string;
  elapsed_seconds: number;
  queue_position?: number | null;
  ahead_count?: number | null;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  blocked_reason?: string;
  action_required?: boolean;
  execution_draining?: boolean;
  research_complete?: boolean;
  result_access?: ResearchResultAccess;
};

export type ResearchTaskCounts = Record<"running" | "queued" | "waiting_input" | "interrupted" | "cancelling", number>;
export type ResearchTaskList = {
  items: ResearchTaskSummary[];
  revision: number;
  not_modified: boolean;
  counts: ResearchTaskCounts;
  queue_paused: boolean;
  has_more: boolean;
  next_offset: number | null;
};

export type ResearchJob = {
  revision?: number;
  status_revision?: string;
  job_id: string;
  state: ResearchTaskState;
  operation_type?: string;
  company?: ResearchTaskSummary["company"];
  model?: string;
  queue_position?: number | null;
  ahead_count?: number | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  blocked_reason?: string;
  message: string;
  percent: number;
  run_id: string | null;
  stage?: string;
  agent_states?: Record<string, string>;
  model_calls?: ModelCallStatus[];
  call_plan?: ModelCallPlan | null;
  completed_agents?: number;
  total_agents?: number;
  cancel_requested?: boolean;
  execution_draining?: boolean;
  elapsed_seconds?: number;
  engine_active_seconds?: number;
  external_wait_seconds?: number;
  stage_elapsed_seconds?: number;
  stage_timings?: Record<string, number>;
  stage_current?: number | null;
  stage_total?: number | null;
  filing_states?: Record<string, {
    filing_id: string;
    label: string;
    status: FilingProgressStatus;
    processing_state?: string;
    availability?: FilingAvailability;
    roles?: string[];
    admitted_count?: number;
    candidate_count?: number;
    issue_codes?: string[];
    source_hash?: string;
    page_count?: number;
    native_text_page_count?: number;
    indexed_page_count?: number;
    completed_page_count?: number;
    candidate_page_count?: number;
    parsed_page_count?: number;
    parsing_active_seconds?: number;
    parser_backend?: string | null;
    last_product_at?: string | null;
    waiting_type?: "native_parse" | "local_validation" | "cache_reuse" | "external" | (string & {}) | null;
    current_page?: number | null;
    fiscal_period?: string;
    window_total?: number;
    completed_window_count?: number;
    parse_elapsed_seconds?: number;
    failure_stage?: string;
    root_error_code?: string;
    attempt_count?: number;
    cache_reused?: boolean;
    recognized_statements?: string[];
    extracted_pages?: number[];
    error_code?: string;
    elapsed_seconds?: number;
    window_index?: number | null;
    page_index?: number | null;
    page_total?: number | null;
    last_activity_at?: string;
  }>;
  error_code?: string | null;
  market?: Market | null;
  disclosure_url?: string | null;
  vision_upload_preview?: {
    plan_id?: string;
    provider: string;
    pages: number[];
    total_bytes: number;
    max_pages?: number;
    max_bytes?: number;
    source_document?: string;
    filing_hash?: string;
    document_hashes?: string[];
  } | null;
  vision_approval_pending?: boolean;
  vision_approval?: boolean | null;
  operation_result?: FinancialRetryResult | null;
  recovery_outcome?: {
    state: string;
    diagnostic_code: string;
    next_actions: string[];
    [key: string]: unknown;
  } | null;
  attempt_complete?: boolean;
  research_complete?: boolean;
  action_required?: boolean;
  result_access?: ResearchResultAccess;
};

export type StructureRuntimeStatus = {
  available: boolean;
  versions: Record<string, string>;
  error_code: string;
};

export type ThesisVersion = {
  thesis_version_id: string;
  company_cik: string;
  run_id: string | null;
  version: number;
  content: Record<string, unknown>;
  sources?: Array<Record<string, unknown>>;
  created_at: string;
  created_by: string;
  ticker: string;
  name: string;
};
