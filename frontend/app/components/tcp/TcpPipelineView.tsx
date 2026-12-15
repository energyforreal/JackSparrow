'use client'

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from '@/components/ui/accordion'
import type { TcpDashboard, TcpPipelineStage } from '@/types'
import {
  formatTcpMetric,
  formatTcpPrice,
  stageStatusClass,
  stageStatusLabel,
} from '@/utils/tcpDashboard'

function ObservedRequiredBlock({ stage }: { stage: TcpPipelineStage }) {
  const observed = stage.observed ?? {}
  const required = stage.required ?? {}
  const obsKeys = Object.keys(observed)
  const reqKeys = Object.keys(required)
  if (obsKeys.length === 0 && reqKeys.length === 0) {
    return (
      <p className="text-[11px] text-muted-foreground">
        {stage.message ?? 'No measured values for this stage.'}
      </p>
    )
  }
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[11px]">
      {obsKeys.length > 0 && (
        <div>
          <p className="font-medium text-foreground mb-1">Observed</p>
          <ul className="space-y-0.5">
            {obsKeys.map((key) => (
              <li key={key} className="flex justify-between gap-2">
                <span className="text-muted-foreground">{key.replace(/_/g, ' ')}</span>
                <span className="tabular-nums text-foreground font-medium">
                  {key.includes('price') || key.includes('zone') || key.includes('low') || key.includes('high')
                    ? formatTcpPrice(observed[key])
                    : formatTcpMetric(observed[key])}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {reqKeys.length > 0 && (
        <div>
          <p className="font-medium text-foreground mb-1">Required</p>
          <ul className="space-y-0.5">
            {reqKeys.map((key) => (
              <li key={key} className="flex justify-between gap-2">
                <span className="text-muted-foreground">{key.replace(/_/g, ' ')}</span>
                <span className="tabular-nums text-foreground font-medium">
                  {formatTcpMetric(required[key])}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

interface TcpPipelineViewProps {
  dashboard: TcpDashboard
}

/** Six-stage TCP pipeline with diagnostics per stage. */
export function TcpPipelineView({ dashboard }: TcpPipelineViewProps) {
  const stages = dashboard.pipeline ?? []
  if (stages.length === 0) return null

  return (
    <div className="space-y-2">
      <p className="text-xs font-medium text-foreground">Strategy execution pipeline</p>
      <Accordion type="multiple" className="w-full">
        {stages.map((stage, index) => (
          <AccordionItem
            key={stage.key ?? `stage-${index}`}
            value={stage.key ?? `stage-${index}`}
            className="border-border/60"
          >
            <AccordionTrigger className="py-2 text-xs hover:no-underline">
              <ButtonLeft>
                <span className="text-muted-foreground tabular-nums">{index + 1}.</span>
                <span className="text-foreground font-medium">{stage.label ?? stage.key}</span>
              </ButtonLeft>
              <span
                className={`mr-2 text-[11px] font-semibold shrink-0 ${stageStatusClass(stage.status)}`}
              >
                {stageStatusLabel(stage.status)}
              </span>
            </AccordionTrigger>
            <AccordionContent className="pb-3 pt-0">
              {stage.message && (
                <p className="text-[11px] text-muted-foreground mb-2">{stage.message}</p>
              )}
              <ObservedRequiredBlock stage={stage} />
              {stage.next_action && (
                <p className="text-[10px] text-muted-foreground mt-2">
                  Next: <span className="text-foreground">{stage.next_action.replace(/_/g, ' ')}</span>
                </p>
              )}
            </AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
    </div>
  )
}

function ButtonLeft({ children }: { children: React.ReactNode }) {
  return <div className="flex items-center gap-2 text-left flex-1">{children}</div>
}