'use client'

import { Badge } from '@/components/ui/badge'
import type { Signal, TcpDecisionPayload } from '@/types'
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

export const TCP_MONITOR_STEPS: Array<{ key: string; label: string }> = [
  { key: 'TREND_IDENTIFIED', label: 'Trend identified' },
  { key: 'ZONE_APPROACHED', label: 'Zone approached' },
  { key: 'CONSOLIDATION_DETECTED', label: '15M consolidation' },
  { key: 'BREAKOUT_CONFIRMED', label: '5M breakout' },
  { key: 'ENTRY_APPROVED', label: 'Entry approval' },
]

export function buildTcpMonitorSteps(
  _entryMode?: string,
  retestEnabled?: boolean
): Array<{ key: string; label: string }> {
  const steps: Array<{ key: string; label: string }> = [
    { key: 'TREND_IDENTIFIED', label: 'Trend identified' },
    { key: 'ZONE_APPROACHED', label: 'Zone approached' },
    { key: 'CONSOLIDATION_DETECTED', label: '15M consolidation' },
    { key: 'CANDLE_CONFIRMED', label: '5M candle confirm' },
    { key: 'BREAKOUT_CONFIRMED', label: '5M breakout' },
  ]
  if (retestEnabled) {
    steps.push({ key: 'RETEST_CONFIRMED', label: 'Breakout retest' })
  }
  steps.push({ key: 'ENTRY_APPROVED', label: 'Entry approval' })
  return steps
}

const TCP_TERMINAL_FAIL = new Set([
  'INVALIDATED',
  'EXPIRED',
  'BREAKOUT_FAILED',
  'REJECTED',
])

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

/** Readable chart or candlestick name, keeping the timeframe when present. */
export function patternLabel(name: string): string {
  const [prefix, raw] = name.includes(':') ? name.split(/:(.+)/) : ['', name]
  const text = (raw || name)
    .replace(/^cdl_/, '')
    .replace(/^chp_/, '')
    .replace(/^tl_/, '')
    .replace(/_/g, ' ')
  return prefix ? `${text} ${prefix}` : text
}

/** Step status for the TCP setup monitor. */
export function tcpStepStatus(
  state: string,
  stepIndex: number,
  entryMode?: string
): string {
  const steps = buildTcpMonitorSteps(entryMode)
  if (state === 'NO_SETUP' || !state) {
    return stepIndex === 0 ? 'Not found' : 'Pending'
  }
  const currentIndex = steps.findIndex((s) => s.key === state)
  if (TCP_TERMINAL_FAIL.has(state)) {
    return stepIndex <= Math.max(currentIndex, 2) ? 'Failed' : 'Pending'
  }
  if (currentIndex === -1) return 'Pending'
  if (currentIndex > stepIndex) return 'Passed'
  if (currentIndex === stepIndex) return 'Current'
  return 'Pending'
}

/** Trend step shows the bias once a trend exists. Other steps keep lifecycle words. */
export function tcpMonitorStatus(
  state: string,
  stepIndex: number,
  entryMode?: string,
  trendBias?: string
): string {
  const status = tcpStepStatus(state, stepIndex, entryMode)
  if (stepIndex === 0 && status === 'Current' && trendBias) return trendBias
  return status
}

function formatTcpTrend(tcp: TcpDecisionPayload): string {
  const bias = tcp.trend?.bias
  if (bias && tcp.trend?.valid !== false) {
    const labels = (tcp.trend?.patterns ?? []).slice(0, 3).map(patternLabel)
    return labels.length ? `${bias} · ${labels.join(', ')}` : bias
  }
  if (tcp.trend?.reason) return tcp.trend.reason.replace(/_/g, ' ')
  return 'Not found'
}

function formatConsolidation(tcp: TcpDecisionPayload): string {
  if (!tcp.consolidation?.qualified) return 'Not formed'
  const labels = (tcp.consolidation.patterns ?? []).slice(0, 2).map(patternLabel)
  return labels.length ? `Qualified · ${labels.join(', ')}` : 'Qualified'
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

function resolveTcp(signal: Signal): TcpDecisionPayload | undefined {
  const fromDecision = signal.trading_decision?.tcp
  if (fromDecision?.strategy === 'TCP') return fromDecision
  const excerpt = signal.market_context_excerpt?.tcp
  if (excerpt && typeof excerpt === 'object' && (excerpt as TcpDecisionPayload).strategy === 'TCP') {
    return excerpt as TcpDecisionPayload
  }
  return fromDecision
}

interface AlgorithmicVerdictProps {
  signal: Signal
}

/** Score, timeframe points, and authorization for the algorithmic path. */
export function AlgorithmicVerdict({ signal }: AlgorithmicVerdictProps) {
  if (!isAlgorithmicPath(signal)) return null
  const decision = signal.trading_decision
  const tcp = resolveTcp(signal)
  const isTcp = tcp?.strategy === 'TCP'
  const isTcbr = decision?.decision_path === 'trend_consolidation'
  const frames = decision?.market_context
  const breakdown = decision?.score_breakdown
  const score = decision?.score
  const authorized = decision?.execution_authorized === true
  const watchState = decision?.state ?? tcp?.state
  const pipelineState = String(tcp?.state ?? watchState ?? 'NO_SETUP')

  return (
    <div className="rounded-md border border-border/60 bg-muted/20 px-3 py-2 space-y-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-foreground text-sm">
          {isTcp ? 'TCP setup' : isTcbr ? 'TC-BR setup score' : 'Algorithmic score'}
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
      {isTcp && (
        <div className="space-y-2">
          <div className="space-y-1">
            <p className="text-muted-foreground font-medium">TCP setup monitor</p>
            {tcp?.invalidation_reason && TCP_TERMINAL_FAIL.has(pipelineState) && (
              <p className="text-destructive font-medium">
                {String(tcp.invalidation_reason).replace(/_/g, ' ')}
              </p>
            )}
            <ol className="space-y-1 list-none">
              {buildTcpMonitorSteps(tcp.entry_mode).map((step, index) => (
                <li key={step.key} className="flex justify-between gap-2">
                  <span className="text-muted-foreground">
                    {index + 1}. {step.label}
                  </span>
                  <span className="font-medium text-foreground">
                    {tcpMonitorStatus(
                      pipelineState,
                      index,
                      tcp.entry_mode,
                      tcp.trend?.bias
                    )}
                  </span>
                </li>
              ))}
            </ol>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <div>
              <p className="text-muted-foreground">Trend</p>
              <p className="font-medium text-foreground">
                {formatTcpTrend(tcp)}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Zone</p>
              <p className="font-medium text-foreground tabular-nums">
                {tcp.zone?.type
                  ? `${tcp.zone.type} ${formatPrice(tcp.zone.low)}–${formatPrice(tcp.zone.high)}`
                  : 'Not approached'}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Chart pattern</p>
              <p className="font-medium text-foreground">
                {tcp.primary_pattern?.name
                  ? patternLabel(
                      `${tcp.primary_pattern.timeframe ?? '15m'}:${tcp.primary_pattern.name}`
                    )
                  : '—'}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Consolidation</p>
              <p className="font-medium text-foreground">
                {formatConsolidation(tcp)}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Candle confirm</p>
              <p className="font-medium text-foreground">
                {tcp.candle_confirmed
                  ? (tcp.confirmation_candles ?? []).slice(0, 2).map(patternLabel).join(', ') ||
                    'Confirmed'
                  : tcp.require_candle_confirm === false
                    ? 'Optional'
                    : 'Waiting'}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Breakout</p>
              <p className="font-medium text-foreground">
                {tcp.breakout?.bar_timestamp
                  ? tcp.approved
                    ? 'Confirmed'
                    : 'Seen'
                  : 'Waiting'}
              </p>
            </div>
            <div>
              <p className="text-muted-foreground">Direction</p>
              <p className="font-medium text-foreground">{tcp.direction ?? '—'}</p>
            </div>
            {tcp.expiry_timestamp && (
              <div>
                <p className="text-muted-foreground">Setup expiry</p>
                <p className="font-medium text-foreground truncate">{tcp.expiry_timestamp}</p>
              </div>
            )}
          </div>
        </div>
      )}
      {isTcbr && watchState && !isTcp && (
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
      {!isTcbr && frames && !isTcp && (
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