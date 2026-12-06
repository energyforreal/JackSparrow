import { render, screen } from '@testing-library/react'
import { ReasoningChainView } from '@/app/components/ReasoningChainView'
import type { ReasoningStep } from '@/types'

const sampleStep: ReasoningStep = {
  step_number: 1,
  step_name: 'Trend check',
  description: '4h trend aligned',
  confidence: 0.75,
  evidence: ['ADX above threshold'],
}

describe('ReasoningChainView', () => {
  it('renders reasoning steps in accordion', () => {
    render(<ReasoningChainView reasoningChain={[sampleStep]} />)

    expect(screen.getByText(/Reasoning detail \(1\)/)).toBeInTheDocument()
    expect(screen.queryByText('Path economics')).not.toBeInTheDocument()
    expect(screen.queryByText('Multi-timeframe stances')).not.toBeInTheDocument()
  })

  it('shows conclusion without steps', () => {
    render(
      <ReasoningChainView
        reasoningChain={[]}
        chainMeta={{
          chain_id: 'c1',
          timestamp: '2026-01-01T00:00:00Z',
          steps: [],
          conclusion: 'Wait for retest',
          final_confidence: 0.5,
        }}
      />
    )

    expect(screen.getByText('Conclusion')).toBeInTheDocument()
    expect(screen.getByText('Wait for retest')).toBeInTheDocument()
    expect(screen.queryByText(/No rationale available yet/i)).not.toBeInTheDocument()
  })

  it('shows empty state when no steps or economics fields', () => {
    render(<ReasoningChainView reasoningChain={[]} />)

    expect(screen.getByText(/No rationale available yet/i)).toBeInTheDocument()
  })
})