import {
  ContextMenu,
  ContextMenuItem,
  ContextMenuPopup,
  ContextMenuPortal,
  ContextMenuPositioner,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import * as React from 'react'

const actions = [
  { label: 'Edit event', icon: 'i-ri-edit-line' },
  { label: 'Duplicate', icon: 'i-ri-file-copy-line' },
  { label: 'Change color', icon: 'i-ri-palette-line' },
]

export function ContextMenuAnchoredDemo() {
  const eventRef = React.useRef<HTMLDivElement>(null)

  return (
    <div className="flex w-full max-w-68 flex-col gap-2">
      <p className="px-1 system-xs-regular text-text-tertiary">Right-click the event</p>
      <ContextMenu>
        <ContextMenuTrigger
          ref={eventRef}
          className="flex w-full gap-3 rounded-xl border border-divider-subtle bg-background-body p-3 shadow-xs transition-colors select-none hover:border-divider-regular hover:bg-background-section active:bg-state-base-active data-popup-open:border-divider-deep data-popup-open:bg-background-section"
        >
          <span
            aria-hidden="true"
            className="w-1 shrink-0 rounded-full bg-util-colors-violet-violet-500"
          />
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className="truncate system-sm-semibold text-text-primary">Design review</p>
            <p className="system-xs-regular text-text-secondary tabular-nums">Thu, 10:00 – 11:00</p>
            <p className="truncate system-xs-regular text-text-tertiary">Room 4B · 6 guests</p>
          </div>
        </ContextMenuTrigger>
        <ContextMenuPortal>
          <ContextMenuPositioner anchor={eventRef} side="inline-end" align="start" sideOffset={8}>
            <ContextMenuPopup className="w-44 scroll-py-1 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur py-1 shadow-lg backdrop-blur-[5px]">
              {actions.map((action) => (
                <ContextMenuItem key={action.label}>
                  <span
                    aria-hidden="true"
                    className={`${action.icon} size-4 shrink-0 text-text-tertiary`}
                  />
                  {action.label}
                </ContextMenuItem>
              ))}
              <ContextMenuSeparator />
              <ContextMenuItem variant="destructive">
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
                Delete
              </ContextMenuItem>
            </ContextMenuPopup>
          </ContextMenuPositioner>
        </ContextMenuPortal>
      </ContextMenu>
    </div>
  )
}
