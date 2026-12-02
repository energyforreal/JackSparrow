'use client'

import { Badge } from '@/components/ui/badge'
import type { Signal } from '@/types'
import { isAlgorithmicPath } from '@/utils/signalConfidence'

const ALGO_TIMEFRAME_ROWS: Array<{
  frame: '4h' | '1h' | '15m' | '5m'
  label: string
  field: string
}> = [
  { frame: '4h', label: 'Trend', field: 'trend' },
  { frame: '1h', label: 'Structure', field: 'structure' },
  { frame: '1h', label: 'Zone', field: 'zone' },
  { frame: '15m', label: 'Pattern', field: 'pattern' },
  { frame: '5m', label: 'Confirmation', field: 'confirmation' },
  { frame: '5m', label: 'Volume', field: 'volume' },
  { frame: '5m', label: 'Momentum', field: 'momentum' },
]

const TCBR_BREAKDOWN_ROWS: Array<{ label: string; field: string }> = [
  { label: '4h trend', field: 'trend_4h' },
  { label: '1h structure', field: 'structure_1h' },
  { label: '15m range', field: 'consolidation_15m' },
  { label: '15m pattern', field: 'pattern_consolidation_15m' },
  { label: 'Volatility', field: 'volatility_contraction' },
  { label: 'Volume', field: 'volume_contraction' },
  { label: 'Breakout', field: 'breakout_strength' },
  { label: 'Retest', field: 'retest_quality' },
  { label: '5m confirm', field: 'confirm_5m' },
]

function formatPoint(value: number | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—'
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

/** Show a scored number, a dash when the row was not supplied, or a stage note. */
export function tcbrBreakdownText(
  field: string,
  breakdown: Record<string, number> | undefined
): string {
  const raw = breakdown?.[field]
  if (raw != null && Number.isFinite(Number(raw))) return formatPoint(Number(raw))
  if (
    field === 'pattern_consolidation_15m' &&
    breakdown?.consolidation_15m != null &&
    Number.isFinite(Number(breakdown.consolidation_15m))
  ) {
    return 'In range'
  }
  if (field === 'trend_4h' || field === 'structure_1h' || field === 'consolidation_15m') {
    return '—'
  }
  return 'Not yet'
}

function formatPrice(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(Number(value)) || Number(value) <= 0) return '—'
  return Number(value).toLocaleString('en-US', { maximumFractionDigits: 2 })
}

interface AlgorithmicVerdictProps {
  signal: Signal
}

/** Score, timeframe points, and authorization for the algorithmic path. */
export function AlgorithmicVerdict({ signal }: AlgorithmicVerdictProps) {
  if (!isAlgorithmicPath(signal)) return null
  const decision = signal.trading_decision
  const isTcbr = decision?.decision_path === 'trend_consolidation'
  const frames = decision?.market_context
  const breakdown = decision?.score_breakdown
  const score = decision?.score
  const authorized = decision?.execution_authorized === true
  const watchState = (decision as { state?: string } | undefined)?.state

  return (
    <div className="rounded-md border border-border/60 bg-muted/20 px-3 py-2 space-y-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-foreground text-sm">
          {isTcbr ? 'TC-BR setup score' : 'Algorithmic score'}
        </p>
        <Badge variant={authorized ? 'default' : 'outline'} className="text-[10px] font-normal">
          {authorized ? 'Orders authorized' : 'Orders not authorized'}
        </Badge>
      </div>
      <p className="text-muted-foreground">
        Setup strength{' '}
        <span className="font-medium text-foreground tabular-nums">
          {score == null || !Number.isFinite(Number(score)) ? '—' : formatPoint(Number(score))}
          {decision?.score_maximum != null && Number.isFinite(Number(decision.score_maximum))
            ? ` / ${formatPoint(Number(decision.score_maximum))}`
            : ''}
        </span>
        . This is the strategy score, not a probability. Position size is set by risk.
      </p>
      {isTcbr && watchState && (
        <p className="text-muted-foreground">
          Pipeline state{' '}
          <span className="font-medium text-foreground">{watchState.replace(/_/g, ' ')}</span>
        </p>
      )}
      {isTcbr && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {TCBR_BREAKDOWN_ROWS.map((row) => {
            return (
              <div key={row.field}>
                <p className="text-muted-foreground">{row.label}</p>
                <p className="font-medium tabular-nums text-foreground">
                  {tcbrBreakdownText(row.field, breakdown)}
                </p>
              </div>
            )
          })}
        </div>
      )}
      {!isTcbr && frames && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {ALGO_TIMEFRAME_ROWS.map((row) => {
            const point = frames[row.frame]?.[row.field]
            return (
              <div key={`${row.frame}-${row.field}`}>
                <p className="text-muted-foreground">
                  {row.frame} {row.label}
                </p>
                <p className="font-medium tabular-nums text-foreground">{formatPoint(point)}</p>
              </div>
            )
          })}
        </div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <div>
          <p className="text-muted-foreground">Proposed stop</p>
          <p className="font-medium tabular-nums text-foreground">
            {formatPrice(decision?.risk?.stop_loss)}
          </p>
        </div>
        <div>
          <p className="text-muted-foreground">Proposed target</p>
          <p className="font-medium tabular-nums text-foreground">
            {formatPrice(decision?.risk?.take_profit)}
          </p>
        </div>
      </div>
      {(decision?.decision_id || decision?.candle_timestamp) && (
        <p className="text-[10px] text-muted-foreground break-all">
          {decision.decision_id ? `Decision ${decision.decision_id}` : ''}
          {decision.decision_id && decision.candle_timestamp ? ' · ' : ''}
          {decision.candle_timestamp ? `Candle ${decision.candle_timestamp}` : ''}
        </p>
      )}
    </div>
  )
}
