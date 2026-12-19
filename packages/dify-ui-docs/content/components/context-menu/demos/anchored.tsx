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
  { label: 'Run this block', icon: 'i-ri-play-line' },
  { label: 'Duplicate', icon: 'i-ri-file-copy-line' },
  { label: 'Change block', icon: 'i-ri-arrow-left-right-line' },
]

export function ContextMenuAnchoredDemo() {
  const blockRef = React.useRef<HTMLDivElement>(null)

  return (
    <div className="flex w-full max-w-68 flex-col gap-2">
      <p className="px-1 system-xs-regular text-text-tertiary">Right-click the block</p>
      <ContextMenu>
        <ContextMenuTrigger
          ref={blockRef}
          className="flex w-full flex-col gap-2.5 rounded-2xl border border-divider-subtle bg-background-body p-3 shadow-xs transition-colors select-none hover:border-divider-regular hover:bg-background-section active:bg-state-base-active data-popup-open:border-divider-deep data-popup-open:bg-background-section"
        >
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
              <span aria-hidden="true" className="i-ri-book-open-line size-3.5" />
            </span>
            <p className="truncate system-sm-semibold text-text-primary">Knowledge retrieval</p>
          </div>
          <div className="flex items-center justify-between gap-2 rounded-lg bg-components-panel-bg px-2.5 py-1.5 system-xs-regular">
            <span className="truncate text-text-secondary">Product docs</span>
            <span className="shrink-0 text-text-tertiary tabular-nums">Top 4</span>
          </div>
        </ContextMenuTrigger>
        <ContextMenuPortal>
          <ContextMenuPositioner anchor={blockRef} side="inline-end" align="start" sideOffset={8}>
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
