import type { ReactNode } from 'react'

export function AgentCallNotice({ children }: { children: ReactNode }) {
  return (
    <div
      role="note"
      className="flex items-start gap-1 system-xs-regular wrap-break-word whitespace-pre-wrap text-text-tertiary not-first:pt-1"
    >
      <span aria-hidden className="mt-0.5 i-ri-information-2-line size-3 shrink-0" />
      <div className="flex min-w-0 flex-col gap-1">{children}</div>
    </div>
  )
}
