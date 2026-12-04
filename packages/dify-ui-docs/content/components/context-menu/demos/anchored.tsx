import {
  ContextMenu,
  ContextMenuItem,
  ContextMenuPopup,
  ContextMenuPortal,
  ContextMenuPositioner,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import * as React from 'react'

const actions = [
  { label: 'Run this block', icon: 'i-ri-play-line' },
  { label: 'Duplicate', icon: 'i-ri-file-copy-line' },
  { label: 'Change block', icon: 'i-ri-arrow-left-right-line' },
]

export function ContextMenuAnchoredDemo() {
  const blockRef = React.useRef<HTMLDivElement>(null)

  return (
    <div ref={blockRef} className="relative w-full max-w-68">
      <ContextMenu>
        <ContextMenuTrigger className="flex w-full flex-col gap-2.5 rounded-2xl border border-divider-subtle bg-background-body p-3 shadow-xs transition-colors select-none hover:border-divider-regular hover:bg-background-section active:bg-state-base-active data-popup-open:border-divider-deep data-popup-open:bg-background-section">
          <div className="flex min-w-0 items-center gap-2 pe-8">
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
      <div className="absolute end-2.5 top-2.5">
        <Menu>
          <MenuTrigger
            render={
              <IconButton
                aria-label="More actions for Knowledge retrieval"
                className="active:bg-state-base-active data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
              >
                <span aria-hidden="true" className="i-ri-more-fill size-4" />
              </IconButton>
            }
          />
          <MenuContent align="end" className="w-44">
            {actions.map((action) => (
              <MenuItem key={action.label}>
                <span
                  aria-hidden="true"
                  className={`${action.icon} size-4 shrink-0 text-text-tertiary`}
                />
                {action.label}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem variant="destructive">
              <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
              Delete
            </MenuItem>
          </MenuContent>
        </Menu>
      </div>
    </div>
  )
}
