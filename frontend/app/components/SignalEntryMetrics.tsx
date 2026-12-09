'use client'

import { ConfidenceProgress } from './ConfidenceProgress'
import { SignalScoreMeter } from './SignalScoreMeter'
import type { Signal } from '@/types'
import { formatConfidence } from '@/utils/formatters'
import {
  isAlgorithmicPath,
  isHoldNonActionableDisplay,
  resolveSignalEntryMetrics,
} from '@/utils/signalConfidence'
import { resolveSignalScore } from '@/utils/signalScore'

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
  const scoreDisplay = resolveSignalScore(signal)
  const reasoningLabel = 'Setup strength'

  if (compact) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <p>
          <span className="font-medium text-foreground">{reasoningLabel}:</span>{' '}
          {formatConfidence(metrics.reasoningPercent)}
        </p>
        {scoreDisplay && <SignalScoreMeter display={scoreDisplay} compact />}
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {holdDim && algorithmic && (
        <p className="text-[10px] text-muted-foreground">HOLD — no entry at current setup.</p>
      )}
      <div className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="flex-1 min-w-[12rem]">
          <div className="flex justify-between text-sm mb-1">
            <span className="text-muted-foreground">{reasoningLabel}</span>
            <span className="font-medium tabular-nums">
              {formatConfidence(metrics.reasoningPercent)}
            </span>
          </div>
          <ConfidenceProgress value={metrics.reasoningPercent} className="h-2" />
          <p className="text-[10px] text-muted-foreground mt-0.5 leading-tight">
            How complete the setup is. Separate from signal confidence.
          </p>
        </div>
        {scoreDisplay && (
          <div className="pl-3 border-l border-border/60">
            <SignalScoreMeter display={scoreDisplay} />
          </div>
        )}
      </div>
    </div>
  )
}
