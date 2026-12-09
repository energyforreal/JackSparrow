import { render, screen } from '@testing-library/react'
import { SignalEntryMetricsBlock } from '@/app/components/SignalEntryMetrics'
import type { Signal } from '@/types'

describe('SignalEntryMetricsBlock', () => {
  it('places signal confidence next to setup strength', () => {
    const signal = {
      signal: 'BUY',
      confidence: 0.72,
      is_actionable_entry: true,
      decision_path: 'algorithmic',
      trading_decision: {
        decision_path: 'algorithmic',
        score: 72,
        score_maximum: 100,
        confidence: 0.72,
      },
    } as Signal
    render(<SignalEntryMetricsBlock signal={signal} />)
    expect(screen.getByText('Setup strength')).toBeInTheDocument()
    expect(screen.getByText('72.00%')).toBeInTheDocument()
    expect(screen.getByText('Signal confidence')).toBeInTheDocument()
    expect(screen.getByText('72')).toBeInTheDocument()
    expect(screen.getByText('%')).toBeInTheDocument()
    expect(screen.getByText('Moderate · BUY')).toBeInTheDocument()
    expect(
      screen.getByRole('meter', { name: /Signal confidence 72% in BUY, Moderate/ })
    ).toBeInTheDocument()
  })

  it('shows low HOLD conviction beside a partial setup', () => {
    const signal = {
      signal: 'HOLD',
      confidence: 0,
      is_actionable_entry: false,
      trading_decision: {
        decision_path: 'trend_consolidation',
        score: 35,
        score_maximum: 49,
        confidence: 0,
      },
    } as Signal
    render(<SignalEntryMetricsBlock signal={signal} compact />)
    expect(screen.getByText(/Setup strength/)).toBeInTheDocument()
    expect(screen.getByText('35.00%')).toBeInTheDocument()
    expect(screen.getByText('Signal confidence')).toBeInTheDocument()
    expect(screen.getByText('0%')).toBeInTheDocument()
    expect(screen.getByText('None')).toBeInTheDocument()
  })
})
