'use client'

import type { TcpDecisionExplanation } from '@/types'

interface TcpDecisionExplanationViewProps {
  explanation?: TcpDecisionExplanation | null
}

/** Structured HOLD / entry explanation from backend reason codes. */
export function TcpDecisionExplanationView({
  explanation,
}: TcpDecisionExplanationViewProps) {
  if (!explanation?.title && !explanation?.decision && !explanation?.evidence?.length) {
    return null
  }
  return (
    <div className="rounded-md border border-border/60 bg-muted/15 px-3 py-2 space-y-2 text-xs">
      {explanation.title && (
        <p className="font-medium text-sm text-foreground">{explanation.title}</p>
      )}
      {explanation.evidence && explanation.evidence.length > 0 && (
        <div>
          <p className="text-muted-foreground font-medium mb-1">Evidence detected</p>
          <ul className="list-disc list-inside space-y-0.5 text-foreground">
            {explanation.evidence.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {explanation.outstanding_requirements &&
        explanation.outstanding_requirements.length > 0 && (
          <div>
            <p className="text-muted-foreground font-medium mb-1">Outstanding requirements</p>
            <ul className="list-disc list-inside space-y-0.5 text-foreground">
              {explanation.outstanding_requirements.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      {explanation.decision && (
        <p className="text-muted-foreground">
          <span className="font-medium text-foreground">Decision: </span>
          {explanation.decision}
        </p>
      )}
    </div>
  )
}