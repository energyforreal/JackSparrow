import type { Signal } from '@/types'
import { normalizeConfidenceToPercent } from '@/utils/formatters'
import { isHoldNonActionableDisplay } from '@/utils/signalConfidence'

/** Entry threshold — matches `ALGO_QUALIFIED_SCORE` in agent/strategy/contract.py. */
export const ALGO_QUALIFIED_SCORE = 65

/** Strong-signal threshold — matches `ALGO_HIGH_QUALITY_SCORE`. */
export const ALGO_HIGH_QUALITY_SCORE = 80

export const DEFAULT_SCORE_MAXIMUM = 100

export type SignalScoreQuality = 'none' | 'low' | 'moderate' | 'high'

export interface SignalScoreDisplay {
  /** Conviction in the produced signal, 0–100. */
  score: number
  maximum: number
  /** Ring fill percent, 0–100. */
  percent: number
  quality: SignalScoreQuality
  qualityLabel: string
  /** BUY / SELL / HOLD when known. */
  signalLabel?: string
}

const QUALITY_LABEL: Record<SignalScoreQuality, string> = {
  none: 'None',
  low: 'Low',
  moderate: 'Moderate',
  high: 'High',
}

/**
 * Format signal confidence as a percentage string.
 * `score` is already on a 0–100 scale.
 */
export function formatSignalScore(
  score: number,
  _maximum: number = DEFAULT_SCORE_MAXIMUM
): string {
  const percent = Math.max(0, Math.min(100, score))
  if (Number.isInteger(percent)) return `${percent}%`
  return `${percent.toFixed(1)}%`
}

/**
 * Map conviction onto Low / Moderate / High using the 65 / 80 signal floors.
 */
export function qualityFromScore(
  score: number,
  _maximum: number = DEFAULT_SCORE_MAXIMUM,
  _stage?: string | null
): SignalScoreQuality {
  const percent = normalizeConfidenceToPercent(score)
  if (!Number.isFinite(percent) || percent <= 0) return 'none'
  if (percent >= ALGO_HIGH_QUALITY_SCORE) return 'high'
  if (percent >= ALGO_QUALIFIED_SCORE) return 'moderate'
  return 'low'
}

export function qualityLabel(quality: SignalScoreQuality): string {
  return QUALITY_LABEL[quality]
}

function buildDisplay(percent: number, signalName?: string | null): SignalScoreDisplay {
  const quality = qualityFromScore(percent)
  const name = signalName ? String(signalName).replace(/_/g, ' ') : undefined
  return {
    score: percent,
    maximum: DEFAULT_SCORE_MAXIMUM,
    percent,
    quality,
    qualityLabel: qualityLabel(quality),
    signalLabel: name,
  }
}

type ConfidenceCarrier = Pick<
  Signal,
  | 'signal'
  | 'confidence'
  | 'policy_confidence'
  | 'final_confidence'
  | 'is_actionable_entry'
  | 'trading_decision'
>

function firstFinite(values: Array<number | null | undefined>): number | undefined {
  for (const value of values) {
    if (value != null && Number.isFinite(Number(value))) return Number(value)
  }
  return undefined
}

/**
 * Resolve conviction in the produced trading signal (BUY / SELL / HOLD).
 *
 * Uses decision/policy confidence, not setup strength. A complete TCP setup
 * with HOLD therefore shows high setup strength and low signal confidence.
 */
export function resolveSignalScore(
  signal: ConfidenceCarrier | null | undefined
): SignalScoreDisplay | undefined {
  if (!signal) return undefined
  const decision = signal.trading_decision
  const hold = isHoldNonActionableDisplay(signal)
  const raw = firstFinite([
    decision?.confidence,
    signal.policy_confidence,
    signal.confidence,
    hold ? undefined : signal.final_confidence,
  ])

  if (raw != null) {
    return buildDisplay(normalizeConfidenceToPercent(raw), signal.signal ?? decision?.signal)
  }
  if (hold) {
    return buildDisplay(0, signal.signal ?? decision?.signal)
  }
  const setupScore = decision?.score
  if (setupScore != null && Number.isFinite(Number(setupScore))) {
    return buildDisplay(
      normalizeConfidenceToPercent(Number(setupScore) / 100),
      signal.signal ?? decision?.signal
    )
  }
  return undefined
}
