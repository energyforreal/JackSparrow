import { render, screen } from '@testing-library/react'
import { AlgorithmicVerdict, tcbrBreakdownText } from '@/app/components/AlgorithmicVerdict'
import type { Signal } from '@/types'

describe('tcbrBreakdownText', () => {
  it('keeps a supplied zero and leaves a missing row unmarked', () => {
    expect(tcbrBreakdownText('volatility_contraction', { volatility_contraction: 0 })).toBe('0')
    expect(tcbrBreakdownText('volatility_contraction', { trend_4h: 20 })).toBe('Not yet')
    expect(tcbrBreakdownText('consolidation_15m', { trend_4h: 16 })).toBe('—')
  })

  it('says the pattern is inside the range when only the range was scored', () => {
    expect(
      tcbrBreakdownText('pattern_consolidation_15m', { consolidation_15m: 13 })
    ).toBe('In range')
  })
})

describe('AlgorithmicVerdict', () => {
  it('shows the watch scale and does not render a missing range as zero', () => {
    const signal = {
      signal: 'HOLD',
      confidence: 0.35,
      trading_decision: {
        decision_path: 'trend_consolidation',
        score: 35,
        score_maximum: 49,
        state: 'TREND_CONFIRMED',
        score_breakdown: { trend_4h: 20, structure_1h: 15 },
        execution_authorized: false,
      },
    } as Signal
    render(<AlgorithmicVerdict signal={signal} />)
    expect(screen.getByText('35 / 49')).toBeInTheDocument()
    expect(screen.getAllByText('Not yet').length).toBeGreaterThan(0)
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument()
  })
})
