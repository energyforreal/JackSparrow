'use client'

import { Badge } from '@/components/ui/badge'
import type { Signal } from '@/types'
import { isAlgorithmicPath } from '@/utils/signalConfidence'
import {
  formatTcpPrice,
  resolveNextEventLabel,
  resolveTcpDashboard,
  resolveTcpFromSignal,
  setupPhaseLabel,
} from '@/utils/tcpDashboard'
import { patternLabel } from '@/app/components/AlgorithmicVerdict'
import { TcpPipelineView } from './TcpPipelineView'
import { TcpDecisionExplanationView } from './TcpDecisionExplanation'
import { TcpDiagnosticsAccordion } from './TcpDiagnosticsAccordion'
import { AlgorithmicVerdict } from '@/app/components/AlgorithmicVerdict'

interface TradingIntelligencePanelProps {
  signal: Signal
  isConnected?: boolean
  symbol?: string
  livePrice?: number | null
}

function formatScore(points: number | undefined, maximum: number | undefined): string {
  if (points == null || !Number.isFinite(points)) return '—'
  const max = maximum != null && Number.isFinite(maximum) ? maximum : 100
  return `${Number.isInteger(points) ? points : points.toFixed(0)} / ${max}`
}

/**
 * TCP trading intelligence: pipeline diagnostics, score vs confidence, structured HOLD reasons.
 */
export function TradingIntelligencePanel({
  signal,
  isConnected,
  symbol = 'BTCUSD',
  livePrice,
}: TradingIntelligencePanelProps) {
  if (!isAlgorithmicPath(signal)) return null
  const tcp = resolveTcpFromSignal(signal)
  const isTcp = tcp?.strategy === 'TCP'
  if (!isTcp) {
    return <AlgorithmicVerdict signal={signal} />
  }

  const dashboard = resolveTcpDashboard(signal, tcp)
  if (!dashboard) {
    return <AlgorithmicVerdict signal={signal} />
  }

  const summary = dashboard.decision_summary ?? {}
  const setupScore = dashboard.setup_score ?? {}
  const signalConf = dashboard.signal_confidence ?? {}
  const displayPrice =
    livePrice ?? dashboard.market?.price ?? null
  const directional =
    summary.directional_context ||
    (tcp.primary_pattern?.name
      ? `${tcp.direction ?? ''} · ${patternLabel(
          `${tcp.primary_pattern.timeframe ?? '4h'}:${tcp.primary_pattern.name}`
        )}`.trim()
      : tcp.trend?.bias ?? '')

  const explanation =
    dashboard.explanation ??
    signal.decision_explanation ??
    signal.trading_decision?.decision_explanation

  return (
    <div className="rounded-md border border-border/60 bg-muted/20 px-3 py-3 space-y-3 text-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
            {symbol} · JackSparrow TCP
          </p>
          <p className="text-sm font-medium text-foreground tabular-nums">
            {formatTcpPrice(displayPrice)}
          </p>
          <p className="text-[10px] text-muted-foreground">
            {isConnected ? 'Market data connected' : 'Reconnecting…'}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 justify-end">
          <Badge variant="outline" className="text-[10px] font-normal">
            {setupPhaseLabel(summary.setup_phase)}
          </Badge>
          {!summary.execution_authorized && (
            <Badge variant="outline" className="text-[10px] font-normal">
              Orders disabled
            </Badge>
          )}
          {summary.execution_authorized && (
            <Badge className="text-[10px] font-normal">Orders authorized</Badge>
          )}
        </div>
      </div>

      {directional && (
        <p className="text-sm text-foreground font-medium">{directional}</p>
      )}
      <p className="text-muted-foreground">{resolveNextEventLabel(dashboard)}</p>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <div>
          <p className="text-muted-foreground">Setup score</p>
          <p className="font-medium tabular-nums text-foreground">
            {formatScore(setupScore.points, setupScore.maximum)}
          </p>
          <p className="text-[10px] text-muted-foreground">Lifecycle progress, not win probability</p>
        </div>
        <div>
          <p className="text-muted-foreground">Signal confidence</p>
          <p className="font-medium text-foreground">{signalConf.label ?? 'Not qualified'}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Entry eligibility</p>
          <p className="font-medium text-foreground">
            {summary.entry_eligible ? 'Eligible' : 'Not eligible'}
          </p>
        </div>
        <div>
          <p className="text-muted-foreground">Execution</p>
          <p className="font-medium text-foreground">
            {summary.execution_authorized ? 'Authorized' : 'Not authorized'}
          </p>
        </div>
      </div>

      <TcpDecisionExplanationView explanation={explanation} />
      <TcpPipelineView dashboard={dashboard} />
      <TcpDiagnosticsAccordion dashboard={dashboard} />
    </div>
  )
}