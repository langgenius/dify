import type { ComponentProps, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

type CreateEntryCardProps = {
  children: ReactNode
  className?: string
  linkText: string
  linkUrl: string
  stepByStepTourTarget?: string
}

/** Holds a `CreateEntryCardButton`, which opens the create form, above a documentation link. */
export function CreateEntryCard({
  children,
  className,
  linkText,
  linkUrl,
  stepByStepTourTarget,
}: CreateEntryCardProps) {
  return (
    <div
      data-step-by-step-tour-target={stepByStepTourTarget}
      className={cn(
        'col-span-1 flex h-30 flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-md',
        className,
      )}
    >
      {children}
      <a
        href={linkUrl}
        target="_blank"
        rel="noopener noreferrer"
        title={linkText}
        className="flex h-8 items-center gap-0.5 border-t border-divider-subtle px-3 py-2 text-components-button-secondary-text outline-hidden hover:bg-components-panel-on-panel-item-bg-hover hover:text-text-accent focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid"
      >
        <div className="min-w-0 flex-1 px-0.5">
          <div className="truncate system-sm-medium" title={linkText}>
            {linkText}
          </div>
        </div>
        <span
          aria-hidden="true"
          className="i-ri-arrow-right-up-line size-4 shrink-0 rtl:-scale-x-100"
        />
      </a>
    </div>
  )
}

type CreateEntryCardButtonProps = Omit<ComponentProps<'button'>, 'children' | 'title'> & {
  title: string
}

export function CreateEntryCardButton({ className, title, ...props }: CreateEntryCardButtonProps) {
  return (
    <button
      type="button"
      title={title}
      {...props}
      className={cn(
        className,
        'group flex h-21 w-full items-center gap-3 p-4 text-start outline-hidden hover:bg-components-panel-on-panel-item-bg-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid',
      )}
    >
      <div className="flex size-10 shrink-0 items-center justify-center">
        <div className="flex size-10 items-center justify-center rounded-lg border-[0.5px] border-dashed border-divider-regular bg-background-body">
          <span
            aria-hidden="true"
            className="i-ri-add-line size-4 text-text-quaternary group-hover:text-text-accent"
          />
        </div>
      </div>
      <div className="min-w-0 flex-1 py-px">
        <div
          className="truncate system-md-semibold text-text-primary group-hover:text-text-accent"
          title={title}
        >
          {title}
        </div>
      </div>
    </button>
  )
}
