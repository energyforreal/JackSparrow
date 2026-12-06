'use client'

import { ConfidenceProgress } from './ConfidenceProgress'
import type { Signal } from '@/types'
import { formatConfidence } from '@/utils/formatters'
import {
  isAlgorithmicPath,
  isHoldNonActionableDisplay,
  resolveSignalEntryMetrics,
} from '@/utils/signalConfidence'

interface SignalEntryMetricsProps {
  signal: Signal
  /** Compact layout for Trading Decision flow card */
  compact?: boolean
}

export function SignalEntryMetricsBlock({
  signal,
  compact = false,
}: SignalEntryMetricsProps) {
  const metrics = resolveSignalEntryMetrics(signal)
  if (!metrics) return null

  const algorithmic = isAlgorithmicPath(signal)
  const holdDim = isHoldNonActionableDisplay(signal)
  const score = signal.trading_decision?.score
  const reasoningLabel = 'Setup strength'

  if (compact) {
    return (
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>
          <span className="font-medium text-foreground">{reasoningLabel}:</span>{' '}
          {formatConfidence(metrics.reasoningPercent)}
        </p>
        {score != null && Number.isFinite(Number(score)) && (
          <p className="tabular-nums">
            <span className="font-medium text-foreground">Score:</span> {Number(score).toFixed(1)}
          </p>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {holdDim && algorithmic && (
        <p className="text-[10px] text-muted-foreground">HOLD — no entry at current setup.</p>
      )}
      <div>
        <div className="flex justify-between text-sm mb-1">
          <span className="text-muted-foreground">{reasoningLabel}</span>
          <span className="font-medium tabular-nums">
            {score != null && Number.isFinite(Number(score))
              ? `${Number(score).toFixed(1)} · ${formatConfidence(metrics.reasoningPercent)}`
              : formatConfidence(metrics.reasoningPercent)}
          </span>
        </div>
        <ConfidenceProgress value={metrics.reasoningPercent} className="h-2" />
        <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">
          Setup strength is the score divided by 100. It is not a probability of profit.
        </p>
      </div>
    </div>
  )
}