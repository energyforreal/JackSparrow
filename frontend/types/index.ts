export interface AgentState {
  state: string
  lastUpdate: Date
  message?: string
}

export interface Portfolio {
  total_value: number | string
  /** USD account value (wallet balance + unrealized PnL) — matches Delta testnet "Account Value". */
  total_value_usd?: number | string
  /** USD wallet balance without unrealized PnL. */
  wallet_balance_usd?: number | string
  available_balance: number | string
  margin_used?: number | string
  usd_inr_rate?: number | string
  open_positions: number
  total_unrealized_pnl: number | string
  total_unrealized_pnl_usd?: number | string
  total_realized_pnl: number | string
  total_realized_pnl_usd?: number | string
  positions?: Position[]
  data_source?: 'delta_testnet'
  sync_status?: 'live' | 'stale' | 'error'
  connection_error?: string
  delta_client_ip?: string
  testnet_connected?: boolean
  exchange_synced_at?: string
  contract_value_btc?: number
  timestamp?: string
}

export interface Position {
  position_id: string
  symbol: string
  side: string
  quantity: number | string
  entry_price: number | string
  entry_price_usd?: number | string
  current_price?: number | string
  current_price_usd?: number | string
  unrealized_pnl?: number | string
  unrealized_pnl_usd?: number | string
  unrealized_pnl_inr?: number | string
  status: string
  opened_at: Date | string
  stop_loss?: number | string
  take_profit?: number | string
  bracket_trail_amount?: number | string
  bracket_sl_tp_updated_at?: string
  exchange_bracket_sl_tp?: boolean
  exchange_position_id?: string
  product_id?: number
  lots?: number
  mark_price?: number | string
  liquidation_price?: number | string
  liquidation_price_usd?: number | string
  mark_price_usd?: number | string
  leverage?: number
}

export interface Trade {
  trade_id: string
  position_id?: string
  symbol: string
  side: string
  quantity: number | string
  price: number | string
  entry_price?: number | string
  exit_price?: number | string
  pnl?: number | string
  pnl_usd?: number | string
  entry_time?: Date | string
  exit_time?: Date | string
  duration_seconds?: number
  price_inr?: number | string
  trade_value_inr?: number | string
  status: string
  executed_at: Date | string
  /** Present on some WebSocket / API payloads */
  timestamp?: Date | string
  fill_price?: number | string
  usd_inr_rate?: number | string
  exchange_order_id?: string
  fill_id?: string
  /** round_trip (agent ledger) or fill (Delta execution) */
  record_kind?: 'round_trip' | 'fill' | string
  /** agent or exchange_fill */
  data_source?: string
  role?: string
  commission_usd?: number | string
  fill_type?: string
  order_type?: string
  exit_reason?: string
}

export interface ModelPrediction {
  model_name: string
  prediction: number
  confidence: number
  reasoning?: string
}

export interface ReasoningStep {
  step_number: number
  step_name: string
  description: string
  confidence: number
  evidence?: string[]
  // Optional metadata fields
  data_freshness_seconds?: number
  similarity_score?: number
  feature_quality_score?: number
}

export interface ReasoningChain {
  chain_id: string
  timestamp: string | Date
  steps: ReasoningStep[]
  conclusion: string
  final_confidence: number
}

export interface Prediction {
  signal: string
  confidence: number
  position_size?: number
  reasoning_chain: ReasoningChain
  model_predictions: ModelPrediction[]
  timestamp: Date
}

export type SignalType = 'STRONG_BUY' | 'BUY' | 'HOLD' | 'SELL' | 'STRONG_SELL'

/** Path-prediction execution plan from transformer_mtf (v0.2). */
export interface ExecutionPlan {
  signal?: string
  confidence?: number
  size_scale?: number
  long_edge?: number
  short_edge?: number
  winning_edge?: number
  primary_tf?: string
  mfe?: number
  mae?: number
  favorable_pct?: number
  adverse_pct?: number
  future_volatility?: number
  vol_regime?: string
  stop_loss_pct?: number
  take_profit_pct?: number
  size_fraction?: number
  reason_codes?: string[]
  rr_soft_action?: string
  threshold?: number
}

/** Per-timeframe stance from MTF policy. */
export interface TfStance {
  tf_key?: string
  resolution?: string
  local_signal?: string
  direction?: string
  path_edge?: number
  long_edge?: number
  short_edge?: number
  winning_edge?: number
  size_scale?: number
  threshold?: number
  vol_regime?: string
  regime?: string
  confidence?: number
  quality?: string
  risk?: string
  mfe?: number
  mae?: number
}

export interface ModelConsensus {
  model_name: string
  signal: SignalType
  confidence: number
  prediction?: number
  /** v15 pipeline (optional) */
  p_buy?: number
  p_sell?: number
  p_hold?: number
  edge?: number
  /** Transformer path asymmetry (mfe - mae); preferred over legacy expected_return */
  path_edge?: number
  /** Legacy v43 expected return (deprecated for transformer bundles) */
  expected_return?: number
  threshold?: number
  regime?: string
  /** v43 MCP legacy normalized score (-1..1); ancillary to expected_return */
  mcp_tanh_prediction?: number
  timeframe?: string
}

export interface ModelReasoning {
  model_name: string
  reasoning: string
  confidence: number
}

/** Inference path: model_service (primary) or agent (fallback); degraded when model service unreachable but agent used. */
export type InferenceSource = 'model_service' | 'agent'
export type InferenceMode = 'primary' | 'fallback' | 'degraded'

/** Structure zone from the algorithmic scorer (1h / 4h). */
export interface StructureZone {
  timeframe: string
  price: number
  low: number
  high: number
}

/** In-house candlestick or chart-pattern hit from the algo scorer. */
export interface ChartPatternMarker {
  time: number
  name: string
  label: string
  direction: 'bullish' | 'bearish' | string
  timeframe: string
  kind: 'candlestick' | 'chart' | string
  price?: number | null
}

export type TcpStageStatus =
  | 'PASSED'
  | 'WAITING'
  | 'BLOCKED'
  | 'NOT_STARTED'
  | 'INVALIDATED'

export interface TcpPipelineStage {
  key?: string
  label?: string
  status?: TcpStageStatus | string
  reason_code?: string
  message?: string
  observed?: Record<string, unknown>
  required?: Record<string, unknown>
  next_action?: string
  evaluated_at?: string
}

export interface TcpDecisionExplanation {
  title?: string
  signal?: string
  evidence?: string[]
  outstanding_requirements?: string[]
  decision?: string
  human_summary?: string
}

export interface TcpDashboard {
  market?: {
    symbol?: string
    price?: number | null
    evaluated_at?: string
  }
  decision_summary?: {
    signal?: string
    setup_phase?: string
    directional_context?: string
    entry_eligible?: boolean
    execution_authorized?: boolean
  }
  setup_score?: {
    points?: number
    maximum?: number
    source?: string
    milestones?: Record<string, number>
    state?: string
  }
  signal_confidence?: {
    value?: number | null
    qualified?: boolean
    label?: string
  }
  pipeline?: TcpPipelineStage[]
  next_expected_event?: {
    code?: string
    message?: string
  }
  explanation?: TcpDecisionExplanation
  diagnostics?: {
    setup_id?: string | null
    decision_id?: string | null
    spec_version?: string
    invalidation_reason?: string | null
    last_events?: Array<{ name?: string; fields?: Record<string, unknown> }>
  }
}

/** Shared verdict for algorithmic and model paths. Size stays with risk. */
export interface TcpDecisionPayload {
  strategy?: string
  spec_version?: string
  entry_mode?: string
  state?: string
  direction?: string
  approved?: boolean
  setup_id?: string
  pattern_quality?: number
  candle_confirmed?: boolean
  confirmation_candles?: string[]
  require_candle_confirm?: boolean
  primary_pattern?: {
    name?: string
    direction?: string
    timeframe?: string
    quality?: number
    boundary_high?: number
    boundary_low?: number
    invalidation_price?: number | null
    start_time?: string | null
    end_time?: string | null
    neckline?: number | null
    metadata?: Record<string, unknown>
  } | null
  dashboard?: TcpDashboard
  trend?: {
    bias?: string
    valid?: boolean
    timeframe?: string
    source?: string
    patterns?: string[]
    reason?: string
    continuation_ema_aligned?: boolean
  }
  zone?: {
    type?: string
    low?: number | null
    high?: number | null
    timeframe?: string
    zone_id?: string | null
  }
  consolidation?: {
    qualified?: boolean
    high?: number
    low?: number
    timeframe?: string
    patterns?: string[]
    primary_pattern_name?: string
  }
  breakout?: {
    bar_timestamp?: string | null
    extension_atr?: number
    bar_closed?: boolean
  }
  expiry_timestamp?: string | null
  invalidation_reason?: string | null
}

export interface TradingDecisionContract {
  decision_id?: string
  decision_path?: string
  symbol?: string
  signal?: string
  confidence?: number
  score?: number
  state?: string
  tcp?: TcpDecisionPayload
  candle_timestamp?: string | null
  market_context?: Record<string, Record<string, number>>
  risk?: {
    stop_loss?: number | null
    take_profit?: number | null
    position_size?: number
  }
  entry?: number | null
  support_zones?: StructureZone[]
  resistance_zones?: StructureZone[]
  active_patterns?: ChartPatternMarker[]
  risk_reward?: number | null
  valid?: boolean
  reasons?: string[]
  invalidation?: string[]
  execution_authorized?: boolean
  score_breakdown?: Record<string, number>
  score_maximum?: number | null
  score_stage?: string | null
  decision_explanation?: TcpDecisionExplanation
}

export type ChartTimeframe = '5m' | '15m' | '1h' | '4h'

export interface ChartCandle {
  time: number
  open: number
  high: number
  low: number
  close: number
}

export interface ChartVolumeBar {
  time: number
  value: number
}

export interface ChartTradePlan {
  signal: string
  entry: number | null
  stop_loss: number | null
  take_profit: number | null
  score: number | null
  risk_reward: number | null
  valid: boolean
  candle_timestamp: string | null
  decision_id?: string | null
}

export interface MarketChartResponse {
  symbol: string
  timeframe: ChartTimeframe | string
  candles: ChartCandle[]
  volume: ChartVolumeBar[]
  current_price: number | null
  support_zones: StructureZone[]
  resistance_zones: StructureZone[]
  invalidation_price?: number | null
  active_patterns: ChartPatternMarker[]
  trade_plan: ChartTradePlan
  timestamp?: string
}

export interface Signal {
  signal: SignalType
  // Confidence is stored as percentage (0-100) for display,
  // but normalization helpers accept both 0-1 and 0-100.
  confidence: number
  model_consensus?: ModelConsensus[]
  // WebSocket currently sends an array of reasoning steps only,
  // while HTTP predictions can provide full ReasoningChain metadata.
  reasoning_chain?: ReasoningStep[]
  reasoning_chain_full?: ReasoningChain
  individual_model_reasoning?: ModelReasoning[]
  model_predictions?: ModelPrediction[]
  agent_decision_reasoning?: string
  decision_explanation?: TcpDecisionExplanation
  symbol?: string
  timestamp?: string | Date
  // Model-serving metadata (when available from API/WS)
  inference_latency_ms?: number
  inference_source?: InferenceSource
  inference_mode?: InferenceMode
  model_version?: string
  /** Reasoning chain id from agent (WebSocket). */
  chain_id?: string
  /** Final conclusion text when surfaced at top level (WebSocket). */
  conclusion?: string
  /** Reasoning engine final confidence, 0-1 (may differ from calibrated UI confidence). */
  final_confidence?: number
  /** Which confidence field is authoritative for the AI card display. */
  confidence_source?: 'policy' | 'reasoning'
  /** Policy/ML candidate confidence (0-1 or 0-100). */
  policy_confidence?: number
  /** Calibrated display confidence for UI when split from policy. */
  display_confidence?: number
  calibrated_confidence?: number
  raw_confidence?: number
  /** Entry-proba margin strength (0–1), distinct from calibrated confidence. */
  signal_strength?: number
  /** False when signal is HOLD / non-entry. */
  is_actionable_entry?: boolean
  server_timestamp_ms?: number
  decision_event_id?: string
  /** v43 JackSparrow: regime label from model context when surfaced on signal. */
  regime?: string
  /** Transformer path asymmetry (mfe - mae). */
  path_edge?: number
  /** Direction-aware edges from MTF / execution_plan. */
  long_edge?: number
  short_edge?: number
  winning_edge?: number
  primary_tf?: string
  transformer_vol_regime?: string
  decision_path?: string
  /** Shared verdict. Present on the algorithmic path and wrapped model paths. */
  trading_decision?: TradingDecisionContract
  /** Path SL/TP + sizing plan from transformer_mtf. */
  execution_plan?: ExecutionPlan
  /** Per-horizon or per-TF stances (fusion uses h10m/h30m/h1h/h2h). */
  multi_tf_predictions?: Record<string, TfStance>
  cross_tf_summary?: Record<string, unknown>
  /** Validated multi-horizon forecast from the fused model. */
  horizon_forecast?: Record<string, unknown>
  tf_fusion_weights?: Record<string, number>
  /** v43: decision threshold. */
  threshold?: number
  /** v43: orchestrator/post-threshold gate reason when HOLD. */
  v43_gate_reject?: string
  /** v43 MCP tanh-normalized prediction (avoid as primary economics signal). */
  mcp_tanh_prediction?: number
  /** v15: model edge p_buy − p_sell (optional); v43 WS may reuse for tanh ancillary */
  edge?: number
  p_buy?: number
  p_sell?: number
  p_hold?: number
  v15_timeframe?: string
  edge_threshold?: number
  v15_filters?: Record<string, unknown>
  policy_verdict?: Record<string, unknown>
  policy_reason_codes?: string[]
  strategy_origin?: boolean
  trade_score?: number
  thesis_signal?: string
  ml_evidence_snapshot?: Record<string, unknown>
  market_context_excerpt?: Record<string, unknown>
  agent_introspection?: AgentIntrospectionSnapshot
  memory_context_id?: string
  reflection_snapshot?: ReflectionSnapshot
}

export interface AgentIntrospectionSnapshot {
  version: string
  timestamp: string
  symbol: string
  agent_state: string
  policy_mode: string
  policy_signal: string
  policy_confidence: number
  policy_reason_codes: string[]
  ml_candidate_signal?: string
  thesis_signal?: string
  trade_score?: number
  trade_score_pass?: boolean
  v43_regime?: string
  v43_gate_reject?: string
  portfolio_guard_action?: string
  portfolio_guard_reason_codes?: string[]
  memory_enabled: boolean
  memory_context_count: number
  limits?: Record<string, unknown>
}

export interface ReflectionSnapshot {
  version: string
  timestamp: string
  symbol: string
  position_id: string
  advisory_only: boolean
  predicted_signal: string
  exit_reason: string
  pnl: number
  was_profitable: boolean
  direction_correct?: boolean
  confidence_at_entry?: number
  calibration_bucket: string
  quality_score: number
  diagnostics: string[]
  reason_codes: string[]
}

export interface HealthStatus {
  score?: number
  health_score?: number
  services: Record<string, ServiceStatus>
  degradation_reasons?: string[]
  /** Overall rollup: healthy | degraded | unhealthy (from backend). */
  status?: string
  agent_state?: string
  /** When false, automated trading per health rules may be unavailable. */
  trading_ready?: boolean
  /** False when model serving and model nodes are left out of the score. */
  models_scored?: boolean
  /** Backend trading_mode setting (testnet). */
  trading_mode?: string
  /** Delta cluster label from backend health. */
  delta_environment?: string
  /** Optional model inventory summary from backend health (v15/v43 bundles). */
  ml_models?: Record<string, unknown>
  timestamp?: string | Date
}

export interface ServiceDetails {
  note?: string
  healthy_models?: number
  total_models?: number
  [key: string]: unknown
}

export interface ServiceStatus {
  status: 'up' | 'degraded' | 'down' | 'unknown'
  latency_ms?: number
  error?: string
  details?: ServiceDetails
}

export interface LearningUpdate {
  key_lessons: string[]
  model_weight_changes: ModelWeightChange[]
  strategy_adaptations: string[]
  updated_at: Date
}

export interface ModelWeightChange {
  model_name: string
  change: number
  old_weight: number
  new_weight: number
}

// Position Impact Analysis
export interface PositionImpact {
  positionId: string
  symbol: string
  pnlChange: number
  pnlPercent: number
  riskLevel: 'low' | 'medium' | 'high' | 'critical'
  liquidationRisk: boolean
  currentValue: number
  entryValue: number
}

// Enhanced Ticker Data with Position Impact
export interface EnhancedTickerData {
  symbol: string
  price: number
  volume: number
  timestamp: string | Date
  change_24h?: number
  change_24h_pct?: number
  high_24h?: number
  low_24h?: number
  open_24h?: number
  close_24h?: number
  turnover_usd?: number
  oi?: number
  spot_price?: number
  mark_price?: number
  bid_price?: number
  ask_price?: number
  bid_size?: number
  ask_size?: number
  // Enhanced fields for position impact
  positionImpacts?: PositionImpact[]
}
