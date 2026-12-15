'use client'

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from '@/components/ui/accordion'
import type { TcpDashboard } from '@/types'

interface TcpDiagnosticsAccordionProps {
  dashboard: TcpDashboard
}

/** Raw TCP diagnostics for developers. */
export function TcpDiagnosticsAccordion({ dashboard }: TcpDiagnosticsAccordionProps) {
  const diag = dashboard.diagnostics
  if (!diag) return null
  return (
    <Accordion type="single" collapsible className="w-full">
      <AccordionItem value="diag" className="border-none">
        <AccordionTrigger className="text-[10px] py-1 text-muted-foreground hover:no-underline">
          Detailed diagnostics
        </AccordionTrigger>
        <AccordionContent>
          <pre className="text-[10px] font-mono text-muted-foreground whitespace-pre-wrap break-all max-h-48 overflow-auto">
            {JSON.stringify(diag, null, 2)}
          </pre>
        </AccordionContent>
      </AccordionItem>
    </Accordion>
  )
}