import { describe, expect, it } from '@jest/globals'

import {
  formatSignalScore,
  qualityFromScore,
  resolveSignalScore,
} from '@/utils/signalScore'

describe('qualityFromScore', () => {
  it('uses the 65 / 80 conviction bands', () => {
    expect(qualityFromScore(0)).toBe('none')
    expect(qualityFromScore(40)).toBe('low')
    expect(qualityFromScore(65)).toBe('moderate')
    expect(qualityFromScore(79.9)).toBe('moderate')
    expect(qualityFromScore(80)).toBe('high')
  })

  it('normalizes 0–1 confidence the same way', () => {
    expect(qualityFromScore(0.72)).toBe('moderate')
    expect(qualityFromScore(0.85)).toBe('high')
  })
})

describe('resolveSignalScore', () => {
  it('uses decision confidence as conviction in the produced signal', () => {
    const display = resolveSignalScore({
      signal: 'BUY',
      confidence: 0.72,
      is_actionable_entry: true,
      trading_decision: { score: 72, score_maximum: 100, confidence: 0.72 },
    })
    expect(display?.percent).toBeCloseTo(72, 5)
    expect(display?.quality).toBe('moderate')
    expect(display?.qualityLabel).toBe('Moderate')
    expect(display?.signalLabel).toBe('BUY')
    expect(formatSignalScore(display!.score)).toBe('72%')
  })

  it('keeps HOLD conviction at zero even when setup score is complete', () => {
    const display = resolveSignalScore({
      signal: 'HOLD',
      confidence: 0,
      is_actionable_entry: false,
      trading_decision: {
        decision_path: 'algorithmic',
        score: 100,
        score_maximum: 100,
        confidence: 0,
      },
    })
    expect(display?.percent).toBe(0)
    expect(display?.quality).toBe('none')
    expect(display?.signalLabel).toBe('HOLD')
  })

  it('prefers trading_decision.confidence over setup score', () => {
    const display = resolveSignalScore({
      signal: 'SELL',
      confidence: 0.4,
      trading_decision: { score: 82, confidence: 0.82 },
    })
    expect(display?.percent).toBeCloseTo(82, 5)
    expect(display?.quality).toBe('high')
    expect(display?.signalLabel).toBe('SELL')
  })

  it('falls back to policy confidence', () => {
    const display = resolveSignalScore({
      signal: 'BUY',
      policy_confidence: 0.7,
    })
    expect(display?.percent).toBeCloseTo(70, 5)
    expect(display?.quality).toBe('moderate')
  })
})
