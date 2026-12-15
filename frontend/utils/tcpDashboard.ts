import type {
  Signal,
  TcpDashboard,
  TcpDecisionPayload,
  TcpPipelineStage,
} from '@/types'
import { patternLabel, tcpMonitorStatus, buildTcpMonitorSteps } from '@/app/components/AlgorithmicVerdict'

const STAGE_STATUS_LABEL: Record<string, string> = {
  PASSED: 'Passed',
  WAITING: 'Waiting',
  BLOCKED: 'Blocked',
  NOT_STARTED: 'Not started',
  INVALIDATED: 'Invalidated',
}

export function stageStatusLabel(status: string | undefined): string {
  if (!status) return '—'
  return STAGE_STATUS_LABEL[status] ?? status.replace(/_/g, ' ')
}

export function formatTcpMetric(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/\.?0+$/, '')
  }
  if (typeof value === 'string' && value.trim()) return value
  if (Array.isArray(value)) return value.map(String).join(', ')
  return '—'
}

export function formatTcpPrice(value: unknown): string {
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n) || n <= 0) return '—'
  return n.toLocaleString('en-US', { maximumFractionDigits: 2 })
}

export function resolveTcpFromSignal(signal: Signal | null | undefined): TcpDecisionPayload | undefined {
  if (!signal) return undefined
  const fromDecision = signal.trading_decision?.tcp
  if (fromDecision?.strategy === 'TCP') return fromDecision
  const excerpt = signal.market_context_excerpt?.tcp
  if (excerpt && typeof excerpt === 'object' && (excerpt as TcpDecisionPayload).strategy === 'TCP') {
    return excerpt as TcpDecisionPayload
  }
  return fromDecision
}

export function resolveTcpDashboard(
  signal: Signal | null | undefined,
  tcp?: TcpDecisionPayload | null
): TcpDashboard | null {
  const resolved = tcp ?? resolveTcpFromSignal(signal)
  if (resolved?.dashboard) return resolved.dashboard
  const explanation =
    signal?.decision_explanation ?? signal?.trading_decision?.decision_explanation
  if (!resolved?.strategy) return null
  return synthesizeLegacyDashboard(signal, resolved, explanation)
}

function synthesizeLegacyDashboard(
  signal: Signal | null | undefined,
  tcp: TcpDecisionPayload,
  explanation?: Signal['decision_explanation']
): TcpDashboard {
  const state = String(tcp.state ?? 'NO_SETUP')
  const steps = buildTcpMonitorSteps(tcp.entry_mode)
  const pipeline: TcpPipelineStage[] = steps.map((step, index) => {
    const legacy = tcpMonitorStatus(state, index, tcp.entry_mode, tcp.trend?.bias)
    const status =
      legacy === 'Passed'
        ? 'PASSED'
        : legacy === 'Failed'
          ? 'INVALIDATED'
          : legacy === 'Pending' || legacy === 'Not found'
            ? index === 0 && legacy === 'Not found'
              ? 'WAITING'
              : 'NOT_STARTED'
            : 'WAITING'
    return {
      key: step.key,
      label: step.label,
      status,
      message: legacy,
      observed: {},
      required: {},
    }
  })

  const score = signal?.trading_decision?.score
  return {
    decision_summary: {
      signal: signal?.signal ?? tcp.direction ?? 'HOLD',
      setup_phase: 'developing',
      directional_context: tcp.trend?.bias
        ? `Potential ${tcp.trend.bias}`
        : '',
      entry_eligible: tcp.approved === true,
      execution_authorized: signal?.trading_decision?.execution_authorized === true,
    },
    setup_score: {
      points: typeof score === 'number' ? score : undefined,
      maximum: signal?.trading_decision?.score_maximum ?? 100,
      source: 'tcp_lifecycle',
    },
    signal_confidence: {
      qualified: false,
      label: 'Not qualified',
    },
    pipeline,
    next_expected_event: {
      code: 'LEGACY',
      message: pipeline.find((s) => s.status === 'WAITING')?.label ?? 'Awaiting setup',
    },
    explanation: explanation ?? {
      human_summary: signal?.agent_decision_reasoning,
    },
  }
}

export function resolveNextEventLabel(dashboard: TcpDashboard | null): string {
  if (!dashboard?.next_expected_event?.message) return ''
  return dashboard.next_expected_event.message
}

export function setupPhaseLabel(phase: string | undefined): string {
  switch (phase) {
    case 'developing':
      return 'Setup developing'
    case 'qualified':
      return 'Setup qualified'
    case 'invalidated':
      return 'Setup invalidated'
    case 'idle':
      return 'No active setup'
    default:
      return phase?.replace(/_/g, ' ') ?? ''
  }
}

export function stageStatusClass(status: string | undefined): string {
  switch (status) {
    case 'PASSED':
      return 'text-emerald-600 dark:text-emerald-400'
    case 'WAITING':
      return 'text-amber-600 dark:text-amber-400'
    case 'INVALIDATED':
    case 'BLOCKED':
      return 'text-destructive'
    default:
      return 'text-muted-foreground'
  }
}