'use client'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Signal, SignalType, ReflectionSnapshot } from '@/types'
import { cn } from '@/lib/utils'
import { formatConfidence } from '@/utils/formatters'
import { SignalEntryMetricsBlock } from './SignalEntryMetrics'
import {
  isAlgorithmicPath,
  resolveConfidenceBand,
  resolveDecisionReasoning,
  resolveReasonCodes,
} from '@/utils/signalConfidence'
import { TradingIntelligencePanel } from './tcp/TradingIntelligencePanel'
import { resolveTcpDashboard, resolveTcpFromSignal } from '@/utils/tcpDashboard'
import { DataFreshnessIndicator } from './DataFreshnessIndicator'
import { TrendingUp, TrendingDown, Minus } from 'lucide-react'

interface SignalIndicatorProps {
  signal?: Signal
  lastReflection?: ReflectionSnapshot | null
  isConnected?: boolean
  livePrice?: number | null
}

const getSignalBadgeClasses = (signal: SignalType) => {
  switch (signal) {
    case 'STRONG_BUY':
      return 'bg-emerald-700 text-white hover:bg-emerald-800'
    case 'BUY':
      return 'bg-success text-white hover:bg-success/90'
    case 'HOLD':
      return 'bg-muted text-muted-foreground'
    case 'SELL':
      return 'bg-error text-white hover:bg-error/90'
    case 'STRONG_SELL':
      return 'bg-red-800 text-white hover:bg-red-900'
    default:
      return ''
  }
}

const getSignalIcon = (signal: SignalType) => {
  switch (signal) {
    case 'STRONG_BUY':
    case 'BUY':
      return <TrendingUp className="h-4 w-4" />
    case 'STRONG_SELL':
    case 'SELL':
      return <TrendingDown className="h-4 w-4" />
    default:
      return <Minus className="h-4 w-4" />
  }
}

const bandBadgeVariant = (band: string) => {
  if (band === 'full') return 'default' as const
  if (band === 'reduced') return 'secondary' as const
  return 'outline' as const
}

export function SignalIndicator({
  signal,
  lastReflection,
  isConnected,
  livePrice,
}: SignalIndicatorProps) {
  if (!signal) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Trading Signal</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">No signal available</p>
          <p className="text-xs text-muted-foreground mt-2">
            Signals appear after market data is analyzed. Press{' '}
            <kbd className="px-1 rounded border border-border">P</kbd> to refresh the decision.
          </p>
        </CardContent>
      </Card>
    )
  }

  const band = resolveConfidenceBand(signal)
  const reasonCodes = resolveReasonCodes(signal)
  const algorithmic = isAlgorithmicPath(signal)
  const tcpPayload = resolveTcpFromSignal(signal)
  const tcpDashboard = resolveTcpDashboard(signal, tcpPayload)
  const showStructuredTcp =
    tcpPayload?.strategy === 'TCP' && tcpDashboard != null

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>{showStructuredTcp ? 'Trading Intelligence' : 'Trading Signal'}</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            {algorithmic && (
              <Badge variant="outline" className="text-xs font-normal">
                {signal.trading_decision?.tcp?.strategy === 'TCP'
                  ? 'TCP'
                  : signal.trading_decision?.decision_path === 'trend_consolidation'
                    ? 'TC-BR'
                    : 'Algorithmic'}
              </Badge>
            )}
            {signal.primary_tf && (
              <Badge variant="outline" className="text-xs font-normal">
                {signal.primary_tf.replace(/^tf_/, '')}
              </Badge>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            {(() => {
              const isStrong =
                signal.signal === 'STRONG_BUY' || signal.signal === 'STRONG_SELL'
              return (
                <span className="relative inline-flex rounded-md">
                  {isStrong && (
                    <span
                      className="absolute inset-0 rounded-md animate-ping opacity-30 bg-current"
                      aria-hidden
                    />
                  )}
                  <Badge
                    className={cn(
                      'relative px-4 py-2 text-base flex items-center gap-1.5',
                      getSignalBadgeClasses(signal.signal)
                    )}
                    aria-label={`Trading signal: ${signal.signal}`}
                  >
                    {getSignalIcon(signal.signal)}
                    {signal.signal ? signal.signal.toString().replace('_', ' ') : 'Unknown'}
                  </Badge>
                </span>
              )
            })()}
            <Badge variant={bandBadgeVariant(band.band)} className="text-xs font-normal">
              {band.label}
            </Badge>
          </div>
          <SignalEntryMetricsBlock signal={signal} />
        </div>

        {algorithmic && (
          <TradingIntelligencePanel
            signal={signal}
            isConnected={isConnected}
            livePrice={livePrice}
            symbol={signal.symbol ?? 'BTCUSD'}
          />
        )}

        {reasonCodes.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {reasonCodes.map((code) => (
              <Badge key={code} variant="outline" className="text-[10px] font-normal">
                {code}
              </Badge>
            ))}
          </div>
        )}

        {signal.agent_introspection && (
          <div className="rounded-md border border-border/60 bg-muted/20 px-3 py-2 text-[10px] text-muted-foreground space-y-0.5">
            <p className="font-medium text-foreground text-xs">Agent context</p>
            <p>
              Agent state {signal.agent_introspection.agent_state} · memory{' '}
              {signal.agent_introspection.memory_context_count}
            </p>
          </div>
        )}

        {(lastReflection ?? signal.reflection_snapshot) && (
          <div className="rounded-md border border-border/60 bg-muted/20 px-3 py-2 text-[10px] text-muted-foreground space-y-0.5">
            <p className="font-medium text-foreground text-xs">Latest reflection</p>
            <p>
              quality{' '}
              {formatConfidence(
                (lastReflection ?? signal.reflection_snapshot)!.quality_score <= 1
                  ? (lastReflection ?? signal.reflection_snapshot)!.quality_score * 100
                  : (lastReflection ?? signal.reflection_snapshot)!.quality_score
              )}{' '}
              · {(lastReflection ?? signal.reflection_snapshot)!.calibration_bucket}
            </p>
          </div>
        )}

        {!showStructuredTcp &&
          (() => {
            const reasoning = resolveDecisionReasoning(signal)
            if (!reasoning) return null
            return (
              <div className="pt-2 border-t">
                <p className="text-sm font-medium mb-1">Decision Reasoning</p>
                <p className="text-xs text-muted-foreground">{reasoning}</p>
              </div>
            )
          })()}

        {(signal.timestamp || signal.server_timestamp_ms) && (
          <DataFreshnessIndicator
            timestamp={signal.timestamp}
            serverTimestampMs={signal.server_timestamp_ms}
          />
        )}
      </CardContent>
    </Card>
  )
}