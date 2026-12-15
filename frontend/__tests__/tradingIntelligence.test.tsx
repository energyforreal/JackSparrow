import { render, screen } from '@testing-library/react'
import { TradingIntelligencePanel } from '@/app/components/tcp/TradingIntelligencePanel'
import type { Signal } from '@/types'

function holdSignalWithDashboard(): Signal {
  return {
    signal: 'HOLD',
    confidence: 0,
    trading_decision: {
      decision_path: 'algorithmic',
      score: 20,
      score_maximum: 100,
      execution_authorized: false,
      tcp: {
        strategy: 'TCP',
        state: 'TREND_IDENTIFIED',
        direction: 'SHORT',
        trend: { bias: 'SHORT', patterns: ['4h:chp_dt_detected'] },
        dashboard: {
          decision_summary: {
            setup_phase: 'developing',
            directional_context: 'Potential SHORT · desc triangle',
            entry_eligible: false,
            execution_authorized: false,
          },
          setup_score: { points: 20, maximum: 100, source: 'tcp_lifecycle' },
          signal_confidence: { qualified: false, label: 'Not qualified' },
          pipeline: [
            {
              key: 'trend_4h',
              label: '4H trend identification',
              status: 'PASSED',
              message: 'Direction: SHORT.',
            },
            {
              key: 'zone_1h',
              label: '1H structural zone',
              status: 'WAITING',
              message: 'Price has not reached the resistance proximity band.',
              observed: { distance_atr: 2.1, nearest_zone_low: 101000 },
              required: { max_distance_atr: 0.75 },
            },
          ],
          next_expected_event: {
            code: 'WAIT_FOR_ZONE_APPROACH',
            message: 'Price has not reached the resistance proximity band.',
          },
          explanation: {
            title: 'HOLD — No entry',
            evidence: ['4H directional bias: SHORT.'],
            outstanding_requirements: ['Price has not reached the resistance proximity band.'],
            decision: 'No trade is permitted until mandatory TCP conditions are satisfied.',
            human_summary: 'HOLD — No entry. Waiting for zone.',
          },
        },
      },
    },
  }
}

describe('TradingIntelligencePanel', () => {
  it('renders pipeline and structured HOLD explanation', () => {
    render(<TradingIntelligencePanel signal={holdSignalWithDashboard()} isConnected />)
    expect(screen.getByText('Strategy execution pipeline')).toBeInTheDocument()
    expect(screen.getByText('Setup score')).toBeInTheDocument()
    expect(screen.getByText('Signal confidence')).toBeInTheDocument()
    expect(screen.getByText('Not qualified')).toBeInTheDocument()
    expect(screen.getByText('Evidence detected')).toBeInTheDocument()
    expect(screen.getByText(/4H trend identification/)).toBeInTheDocument()
    expect(screen.getByText('Waiting')).toBeInTheDocument()
  })
})