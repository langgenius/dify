import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'

const placeholderCardIds = Array.from({ length: 16 }, (_, index) => `empty-card-${index}`)

export function AgentRosterPlaceholderState({
  action,
  description,
  role,
  title,
}: {
  action?: { label: string; onClick: () => void }
  description?: string
  role?: 'alert' | 'status'
  title: string
}) {
  const titleId = useId()

  return (
    <div className="relative min-h-[calc(100vh-142px)] overflow-hidden">
      <div
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-0 grid-rows-4 gap-2.5',
          MAIN_NAV_APP_CARD_GRID_CLASS_NAME,
        )}
      >
        {placeholderCardIds.map((id) => (
          <div key={id} className="rounded-xl bg-background-default-lighter opacity-75" />
        ))}
      </div>
      <div className="pointer-events-none absolute inset-0 bg-linear-to-b from-background-body/0 to-background-body" />
      <div className="absolute inset-0 flex items-center justify-center overflow-hidden p-2">
        <div className="flex max-w-full flex-col items-center gap-3 text-center system-sm-regular text-text-tertiary">
          <div role={role} aria-labelledby={titleId} className="flex flex-col items-center gap-3">
            <span
              aria-hidden
              className="flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-regular bg-components-card-bg p-1 backdrop-blur-md"
            >
              <span className="i-ri-robot-line size-6" />
            </span>
            <h2 id={titleId}>{title}</h2>
            {description && <p>{description}</p>}
          </div>
          {action && (
            <Button size="small" variant="secondary" onClick={action.onClick}>
              {action.label}
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
