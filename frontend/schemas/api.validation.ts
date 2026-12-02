/**
 * Zod validation schemas for API responses.
 * 
 * These schemas provide runtime type validation and ensure that
 * backend API responses match expected types before being used in the frontend.
 */

import { z, type ZodType, type ZodError } from 'zod'

// Shared schemas (Zod 4: use .describe() — do not pass { description } as a 2nd ctor arg to z.record/z.array)
const DecimalSchema = z.number().describe('Decimal value serialized as float')
const DateSchema = z
  .union([z.string().datetime(), z.date()])
  .describe('ISO 8601 datetime string')
const SignalTypeSchema = z
  .enum(['STRONG_BUY', 'BUY', 'HOLD', 'SELL', 'STRONG_SELL'])
  .describe('Trading signal type')
const PositionStatusSchema = z
  .enum(['OPEN', 'CLOSED', 'LIQUIDATED'])
  .describe('Position status')
const TradeStatusSchema = z
  .enum(['EXECUTED', 'PENDING', 'FAILED'])
  .describe('Trade status')
const SideSchema = z.enum(['BUY', 'SELL', 'LONG', 'SHORT']).describe('Trading side')

// Service status
export const HealthServiceStatusSchema = z
  .object({
    status: z.string().describe('Service status (up/down/degraded)'),
    latency_ms: z.number().describe('Service latency in milliseconds').optional(),
    error: z.string().describe('Error message if service is down').optional(),
    details: z
      .record(z.string(), z.unknown())
      .describe('Additional service details')
      .optional(),
  })
  .describe('Health service status')

// Health response
export const HealthResponseSchema = z
  .object({
    status: z.string().describe('Overall system status'),
    health_score: z
      .number()
      .min(0)
      .max(1)
      .describe('Health score (0.0 to 1.0)'),
    services: z
      .record(z.string(), HealthServiceStatusSchema)
      .describe('Status of individual services'),
    agent_state: z.string().describe('Current agent state').optional(),
    degradation_reasons: z
      .array(z.string())
      .describe('Reasons for degraded status')
      .default([]),
    trading_ready: z.boolean().optional(),
    models_scored: z.boolean().optional(),
    trading_mode: z.string().optional(),
    delta_environment: z.string().optional(),
    ml_models: z.record(z.string(), z.unknown()).optional(),
    timestamp: DateSchema,
  })
  .describe('Health response')

// Model prediction
export const ModelPredictionSchema = z.object({
  model_name: z.string().describe('Model name'),
  prediction: z.number().min(-1).max(1).describe('Prediction value (-1.0 to +1.0)'),
  confidence: z.number().min(0).max(1).describe('Confidence score (0.0 to 1.0)'),
  reasoning: z.string().describe('Human-readable reasoning'),
});

// Model consensus entry
export const ModelConsensusEntrySchema = z.object({
  model_name: z.string().describe('Model name'),
  signal: z.string().describe('Discrete trading signal derived from model prediction'),
  confidence: z.number().min(0).max(1).describe('Model confidence (0.0 to 1.0)'),
});

// Model reasoning entry
export const ModelReasoningEntrySchema = z.object({
  model_name: z.string().describe('Model name'),
  reasoning: z.string().describe("Natural language explanation of the model's prediction"),
  confidence: z.number().min(0).max(1).describe('Model confidence (0.0 to 1.0)'),
});

// Reasoning step
export const ReasoningStepSchema = z.object({
  step_number: z.number().describe('Step number in chain'),
  step_name: z.string().describe('Step name'),
  description: z.string().describe('Step description'),
  evidence: z.array(z.string()).default([]).describe('Evidence items'),
  confidence: z.number().min(0).max(1).describe('Step confidence (0.0 to 1.0)'),
  data_freshness_seconds: z.number().optional().describe('Seconds since market data was last updated'),
  similarity_score: z.number().min(0).max(1).optional().describe('Similarity score for historical context retrieval'),
  feature_quality_score: z.number().min(0).max(1).optional().describe('Feature quality score for situational assessment'),
});

// Reasoning chain
export const ReasoningChainSchema = z.object({
  chain_id: z.string().describe('Unique reasoning chain ID'),
  timestamp: DateSchema.describe('Chain creation timestamp'),
  steps: z.array(ReasoningStepSchema).describe('Reasoning steps'),
  conclusion: z.string().describe('Final conclusion'),
  final_confidence: z.number().min(0).max(1).describe('Final confidence score (0.0 to 1.0)'),
});

export const AgentIntrospectionSnapshotSchema = z.object({
  version: z.string(),
  timestamp: z.string(),
  symbol: z.string(),
  agent_state: z.string(),
  policy_mode: z.string(),
  policy_signal: z.string(),
  policy_confidence: z.number(),
  policy_reason_codes: z.array(z.string()).default([]),
  ml_candidate_signal: z.string().optional(),
  thesis_signal: z.string().optional(),
  trade_score: z.number().optional(),
  trade_score_pass: z.boolean().optional(),
  v43_regime: z.string().optional(),
  v43_gate_reject: z.string().optional(),
  portfolio_guard_action: z.string().optional(),
  portfolio_guard_reason_codes: z.array(z.string()).default([]),
  memory_enabled: z.boolean(),
  memory_context_count: z.number(),
  limits: z.record(z.string(), z.unknown()).optional(),
});

export const ExecutionPlanSchema = z
  .object({
    signal: z.string().optional(),
    confidence: z.number().optional(),
    size_scale: z.number().optional(),
    long_edge: z.number().optional(),
    short_edge: z.number().optional(),
    winning_edge: z.number().optional(),
    primary_tf: z.string().optional(),
    mfe: z.number().optional(),
    mae: z.number().optional(),
    favorable_pct: z.number().optional(),
    adverse_pct: z.number().optional(),
    future_volatility: z.number().optional(),
    vol_regime: z.string().optional(),
    stop_loss_pct: z.number().optional(),
    take_profit_pct: z.number().optional(),
    size_fraction: z.number().optional(),
    reason_codes: z.array(z.string()).optional(),
    rr_soft_action: z.string().optional(),
    threshold: z.number().optional(),
  })
  .passthrough()

export const TfStanceSchema = z
  .object({
    tf_key: z.string().optional(),
    resolution: z.string().optional(),
    local_signal: z.string().optional(),
    direction: z.string().optional(),
    path_edge: z.number().optional(),
    long_edge: z.number().optional(),
    short_edge: z.number().optional(),
    winning_edge: z.number().optional(),
    size_scale: z.number().optional(),
    threshold: z.number().optional(),
    vol_regime: z.string().optional(),
    regime: z.string().optional(),
    confidence: z.number().optional(),
    quality: z.string().optional(),
    risk: z.string().optional(),
    mfe: z.number().optional(),
    mae: z.number().optional(),
  })
  .passthrough()

export const ReflectionSnapshotSchema = z.object({
  version: z.string(),
  timestamp: z.string(),
  symbol: z.string(),
  position_id: z.string(),
  advisory_only: z.boolean(),
  predicted_signal: z.string(),
  exit_reason: z.string(),
  pnl: z.number(),
  was_profitable: z.boolean(),
  direction_correct: z.boolean().optional(),
  confidence_at_entry: z.number().optional(),
  calibration_bucket: z.string(),
  quality_score: z.number(),
  diagnostics: z.array(z.string()).default([]),
  reason_codes: z.array(z.string()).default([]),
});

// Predict response
export const PredictResponseSchema = z
  .object({
    signal: z.string().describe('Trading signal'),
    confidence: z
      .number()
      .min(0)
      .max(1)
      .describe('Confidence score (0.0 to 1.0)'),
    policy_confidence: z.number().min(0).max(1).optional(),
    display_confidence: z.number().min(0).max(1).optional(),
    final_confidence: z.number().min(0).max(1).optional(),
    calibrated_confidence: z.number().min(0).max(1).optional(),
    raw_confidence: z.number().min(0).max(1).optional(),
    is_actionable_entry: z.boolean().optional(),
    server_timestamp_ms: z.number().optional(),
    decision_event_id: z.string().optional(),
    position_size: DecimalSchema.optional(),
    reasoning_chain: ReasoningChainSchema,
    model_predictions: z
      .array(ModelPredictionSchema)
      .describe('Individual model predictions'),
    model_consensus: z
      .array(ModelConsensusEntrySchema)
      .describe('Per-model consensus-style signals used in the frontend')
      .default([]),
    individual_model_reasoning: z
      .array(ModelReasoningEntrySchema)
      .describe('Per-model natural language reasoning summaries')
      .default([]),
    market_context: z
      .record(z.string(), z.unknown())
      .describe('Market context used')
      .default({}),
    timestamp: DateSchema,
    agent_introspection: AgentIntrospectionSnapshotSchema.optional(),
    policy_verdict: z.record(z.string(), z.unknown()).optional(),
    trade_score: z.number().optional(),
    ml_evidence_snapshot: z.record(z.string(), z.unknown()).optional(),
    memory_context_id: z.string().optional(),
    reflection_snapshot: ReflectionSnapshotSchema.optional(),
    execution_plan: ExecutionPlanSchema.optional(),
    long_edge: z.number().optional(),
    short_edge: z.number().optional(),
    winning_edge: z.number().optional(),
    primary_tf: z.string().optional(),
    transformer_vol_regime: z.string().optional(),
    decision_path: z.string().optional(),
    multi_tf_predictions: z.record(z.string(), TfStanceSchema).optional(),
    cross_tf_summary: z.record(z.string(), z.unknown()).optional(),
    path_edge: z.number().optional(),
    threshold: z.number().optional(),
    policy_reason_codes: z.array(z.string()).optional(),
  })
  .describe('Predict response')

// Trade response
export const TradeResponseSchema = z.object({
  trade_id: z.string().describe('Unique trade ID'),
  symbol: z.string().describe('Trading symbol'),
  side: SideSchema.describe('Trade side'),
  quantity: DecimalSchema.describe('Trade quantity'),
  price: DecimalSchema.describe('Execution price'),
  status: TradeStatusSchema.describe('Trade status'),
  executed_at: DateSchema.describe('Execution timestamp'),
  reasoning_chain_id: z.string().optional().describe('Associated reasoning chain ID'),
  exchange_order_id: z.string().optional(),
  fill_id: z.string().optional(),
});

// Position response
export const PositionResponseSchema = z.object({
  position_id: z.string().describe('Unique position ID'),
  symbol: z.string().describe('Trading symbol'),
  side: z.string().describe('Position side'),
  quantity: DecimalSchema.describe('Position quantity'),
  entry_price: DecimalSchema.describe('Entry price'),
  current_price: DecimalSchema.optional().describe('Current market price'),
  unrealized_pnl: DecimalSchema.optional().describe('Unrealized profit/loss'),
  status: PositionStatusSchema.describe('Position status'),
  opened_at: DateSchema.describe('Position open timestamp'),
  stop_loss: DecimalSchema.optional().describe('Stop loss price'),
  take_profit: DecimalSchema.optional().describe('Take profit price'),
  exchange_position_id: z.string().optional(),
  product_id: z.number().optional(),
  lots: z.number().optional(),
  mark_price: DecimalSchema.optional(),
  liquidation_price: DecimalSchema.optional(),
  leverage: z.number().optional(),
});

// Portfolio summary response
export const PortfolioSummaryResponseSchema = z.object({
  total_value: DecimalSchema.describe('Total portfolio value in INR'),
  /** USD account value = wallet balance + unrealized PnL; matches Delta testnet "Account Value". */
  total_value_usd: DecimalSchema.optional().describe('Total portfolio value in USD'),
  /** USD wallet balance without unrealized PnL. */
  wallet_balance_usd: DecimalSchema.optional().describe('Wallet balance in USD (no unrealized)'),
  available_balance: DecimalSchema.describe('Available balance'),
  open_positions: z.number().describe('Number of open positions'),
  total_unrealized_pnl: DecimalSchema.describe('Total unrealized profit/loss in INR'),
  total_unrealized_pnl_usd: DecimalSchema.optional().describe('Total unrealized profit/loss in USD'),
  total_realized_pnl: DecimalSchema.describe('Total realized profit/loss'),
  total_realized_pnl_usd: DecimalSchema.optional().describe(
    'Total realized profit/loss in USD (agent ledger on testnet)'
  ),
  positions: z.array(PositionResponseSchema).default([]).describe('Open positions'),
  margin_used: DecimalSchema.optional(),
  usd_inr_rate: DecimalSchema.optional(),
  data_source: z.literal('delta_testnet').optional(),
  sync_status: z.enum(['live', 'stale', 'error']).optional(),
  exchange_synced_at: z.string().optional(),
  contract_value_btc: z.number().optional(),
  timestamp: DateSchema.optional().describe('Response timestamp'),
});

// Market data response
export const MarketDataResponseSchema = z
  .object({
    symbol: z.string().describe('Trading symbol'),
    interval: z.string().describe('Time interval'),
    candles: z
      .array(z.record(z.string(), z.unknown()))
      .describe('OHLCV candle data'),
    latest_price: DecimalSchema,
    timestamp: DateSchema,
  })
  .describe('Market data response')

export const StructureZoneSchema = z.object({
  timeframe: z.string(),
  price: z.number(),
  low: z.number(),
  high: z.number(),
})

export const ChartPatternMarkerSchema = z.object({
  time: z.number(),
  name: z.string(),
  label: z.string(),
  direction: z.string(),
  timeframe: z.string().default(''),
  kind: z.string().default('candlestick'),
  price: z.number().nullable().optional().default(null),
})

export const ChartTradePlanSchema = z.object({
  signal: z.string().default('HOLD'),
  entry: z.number().nullable().optional().default(null),
  stop_loss: z.number().nullable().optional().default(null),
  take_profit: z.number().nullable().optional().default(null),
  score: z.number().nullable().optional().default(null),
  risk_reward: z.number().nullable().optional().default(null),
  valid: z.boolean().default(false),
  candle_timestamp: z.string().nullable().optional().default(null),
  decision_id: z.string().nullable().optional().default(null),
})

export const MarketChartResponseSchema = z.object({
  symbol: z.string(),
  timeframe: z.string(),
  candles: z.array(
    z.object({
      time: z.number(),
      open: z.number(),
      high: z.number(),
      low: z.number(),
      close: z.number(),
    })
  ),
  volume: z.array(
    z.object({
      time: z.number(),
      value: z.number(),
    })
  ),
  current_price: z.number().nullable().optional().default(null),
  support_zones: z.array(StructureZoneSchema).default([]),
  resistance_zones: z.array(StructureZoneSchema).default([]),
  invalidation_price: z.number().nullable().optional().default(null),
  active_patterns: z.array(ChartPatternMarkerSchema).default([]),
  trade_plan: ChartTradePlanSchema,
  timestamp: z.string().optional(),
})

// Agent status response
export const AgentStatusResponseSchema = z.object({
  state: z.string().describe('Agent state'),
  last_update: DateSchema.optional().describe('Last update timestamp'),
  active_symbols: z.array(z.string()).default([]).describe('Active trading symbols'),
  model_count: z.number().describe('Number of active models'),
  health_status: z.string().describe('Agent health status'),
  message: z.string().optional().describe('Status message'),
});

// Simplified WebSocket message format (new)
const SimplifiedWebSocketEnvelopeSchema = z.object({
  type: z.enum(['data_update', 'agent_update', 'system_update', 'response', 'error']),
  resource: z.enum(['signal', 'portfolio', 'trade', 'market', 'performance', 'health', 'time', 'agent', 'model']).optional(),
  data: z.any().optional(),
  timestamp: z.string().optional(),
  sequence: z.number().optional(),
  source: z.string().optional(),
  request_id: z.string().optional(),
  server_timestamp_ms: z.number().optional(),
}).describe('Simplified WebSocket envelope format');

// Legacy WebSocket message types (for backward compatibility)
const LegacyWebSocketMessageSchema = z.union([
  z.object({
    type: z.literal('signal_update'),
    data: PredictResponseSchema,
  }),
  z.object({
    type: z.literal('trade_executed'),
    data: TradeResponseSchema,
  }),
  z.object({
    type: z.literal('portfolio_update'),
    data: PortfolioSummaryResponseSchema,
  }),
  z.object({
    type: z.literal('agent_state'),
    data: z.object({
      state: z.string(),
      timestamp: DateSchema.optional(),
      reason: z.string().optional(),
    }),
  }),
  z.object({
    type: z.literal('market_tick'),
    data: z.object({
      symbol: z.string(),
      price: DecimalSchema,
      volume: DecimalSchema.optional(),
      timestamp: DateSchema,
      change_24h_pct: z.number().optional(),
      high_24h: DecimalSchema.optional(),
      low_24h: DecimalSchema.optional(),
    }),
  }),
  z.object({
    type: z.literal('reasoning_chain_update'),
    data: z.object({
      reasoning_chain: z.array(ReasoningStepSchema).optional(),
      conclusion: z.string().optional(),
      final_confidence: z.number().optional(),
      timestamp: DateSchema.optional(),
    }),
  }),
  z.object({
    type: z.literal('model_prediction_update'),
    data: z.object({
      consensus_signal: z.union([SignalTypeSchema, z.number()]).optional(),
      consensus_confidence: z.number().optional(),
      individual_model_reasoning: z.array(z.unknown()).optional(),
      model_consensus: z.array(z.unknown()).optional(),
      model_predictions: z.array(z.unknown()).optional(),
      timestamp: DateSchema.optional(),
    }),
  }),
  z.object({
    type: z.literal('health_update'),
    data: HealthResponseSchema,
  }),
  z.object({
    type: z.literal('time_sync'),
    data: z.object({
      server_time: DateSchema,
      timestamp_ms: z.number(),
    }),
  }),
  z.object({
    type: z.literal('performance_update'),
    data: z.array(z.object({
      date: z.string(),
      value: z.number(),
    })),
  }),
  z.object({
    type: z.literal('subscribed'),
    channels: z.array(z.string()).optional(),
    data: z.object({
      channels: z.array(z.string()),
      message: z.string().optional(),
    }).optional(),
  }),
]);

// Combined WebSocket message schema (supports both formats)
export const WebSocketMessageSchema = z.union([
  SimplifiedWebSocketEnvelopeSchema,
  LegacyWebSocketMessageSchema,
]).describe('WebSocket message from backend (supports both simplified and legacy formats)');

// Type inference for runtime validation
export type HealthResponse = z.infer<typeof HealthResponseSchema>;
export type PredictResponse = z.infer<typeof PredictResponseSchema>;
export type TradeResponse = z.infer<typeof TradeResponseSchema>;
export type PositionResponse = z.infer<typeof PositionResponseSchema>;
export type PortfolioSummaryResponse = z.infer<typeof PortfolioSummaryResponseSchema>;
export type MarketDataResponse = z.infer<typeof MarketDataResponseSchema>;
export type AgentStatusResponse = z.infer<typeof AgentStatusResponseSchema>;
export type WebSocketMessage = z.infer<typeof WebSocketMessageSchema>;

/**
 * Validate API response against schema with error handling.
 * 
 * @param data - Data to validate
 * @param schema - Zod schema to validate against
 * @param context - Context for error messages
 * @returns Validated data or null if validation fails
 */
export function validateResponse<T>(
  data: unknown,
  schema: ZodType<T>,
  context: string = 'API response'
): T | null {
  try {
    return schema.parse(data);
  } catch (error) {
    const zodError = error as ZodError | undefined
    if (zodError && Array.isArray((zodError as any).issues)) {
      console.error(`Validation error in ${context}:`, {
        issues: (zodError as any).issues,
        data: data,
      });
    } else {
      console.error(`Unexpected error validating ${context}:`, error as Error);
    }
    return null;
  }
}
