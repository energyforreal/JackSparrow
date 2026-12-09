'use client'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import {
  ALGO_HIGH_QUALITY_SCORE,
  ALGO_QUALIFIED_SCORE,
  formatSignalScore,
  type SignalScoreDisplay,
} from '@/utils/signalScore'

interface SignalScoreMeterProps {
  display: SignalScoreDisplay
  /** Inline chip used in the Trading Decision compact row. */
  compact?: boolean
}

const RING_RADIUS = 34
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS

const QUALITY_TONE: Record<
  SignalScoreDisplay['quality'],
  { ring: string; text: string; badge: 'default' | 'secondary' | 'outline' }
> = {
  none: {
    ring: 'text-muted-foreground',
    text: 'text-muted-foreground',
    badge: 'outline',
  },
  low: {
    ring: 'text-red-500',
    text: 'text-red-600 dark:text-red-400',
    badge: 'outline',
  },
  moderate: {
    ring: 'text-amber-500',
    text: 'text-amber-600 dark:text-amber-400',
    badge: 'secondary',
  },
  high: {
    ring: 'text-emerald-500',
    text: 'text-emerald-600 dark:text-emerald-400',
    badge: 'default',
  },
}

function tickPoint(percent: number, radius: number): { x: number; y: number } {
  const angle = (percent / 100) * 2 * Math.PI - Math.PI / 2
  return {
    x: 50 + radius * Math.cos(angle),
    y: 50 + radius * Math.sin(angle),
  }
}

function ringCenterText(percent: number): string {
  return Number.isInteger(percent) ? String(percent) : percent.toFixed(1)
}

/**
 * Circular confidence meter for the produced BUY / SELL / HOLD signal.
 */
export function SignalScoreMeter({ display, compact = false }: SignalScoreMeterProps) {
  const tone = QUALITY_TONE[display.quality]
  const fill = Math.max(0, Math.min(1, display.percent / 100))
  const dashOffset = RING_CIRCUMFERENCE * (1 - fill)
  const qualifiedTick = tickPoint(ALGO_QUALIFIED_SCORE, 41)
  const highTick = tickPoint(ALGO_HIGH_QUALITY_SCORE, 41)
  const percentText = formatSignalScore(display.percent)
  const inSignal = display.signalLabel ? ` in ${display.signalLabel}` : ''
  const label = `Signal confidence ${percentText}${inSignal}, ${display.qualityLabel}`

  if (compact) {
    return (
      <div
        className="flex items-center gap-2 min-w-0"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={display.percent}
      >
        <p className="text-muted-foreground shrink-0">Signal confidence</p>
        <p className={cn('font-semibold tabular-nums text-foreground', tone.text)}>
          {percentText}
        </p>
        <Badge variant={tone.badge} className="text-[10px] font-normal shrink-0">
          {display.qualityLabel}
        </Badge>
      </div>
    )
  }

  return (
    <div
      className="flex items-center gap-3 shrink-0"
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={display.percent}
    >
      <div className="relative h-[4.5rem] w-[4.5rem]">
        <svg viewBox="0 0 100 100" className="h-full w-full" aria-hidden>
          <circle
            cx="50"
            cy="50"
            r={RING_RADIUS}
            fill="none"
            stroke="currentColor"
            strokeWidth="8"
            className="text-secondary"
          />
          <circle
            cx="50"
            cy="50"
            r={RING_RADIUS}
            fill="none"
            stroke="currentColor"
            strokeWidth="8"
            strokeLinecap="round"
            strokeDasharray={RING_CIRCUMFERENCE}
            strokeDashoffset={dashOffset}
            transform="rotate(-90 50 50)"
            className={cn('transition-[stroke-dashoffset] duration-500', tone.ring)}
          />
          <circle
            cx={qualifiedTick.x}
            cy={qualifiedTick.y}
            r="2.2"
            className="fill-muted-foreground"
          />
          <circle
            cx={highTick.x}
            cy={highTick.y}
            r="2.2"
            className="fill-muted-foreground"
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center leading-none">
          <span className={cn('text-lg font-semibold tabular-nums', tone.text)}>
            {ringCenterText(display.percent)}
          </span>
          <span className="text-[9px] text-muted-foreground">%</span>
        </div>
      </div>
      <div className="min-w-0 space-y-1">
        <p className="text-xs font-medium text-foreground">Signal confidence</p>
        <Badge variant={tone.badge} className="text-[10px] font-normal">
          {display.qualityLabel}
          {display.signalLabel ? ` · ${display.signalLabel}` : ''}
        </Badge>
        <p className="text-[10px] text-muted-foreground leading-tight">
          Conviction in the current signal. {ALGO_QUALIFIED_SCORE} entry ·{' '}
          {ALGO_HIGH_QUALITY_SCORE} strong
        </p>
      </div>
    </div>
  )
}
