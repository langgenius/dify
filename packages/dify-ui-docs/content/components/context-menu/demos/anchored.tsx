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

const actions = ['Run this block', 'Duplicate', 'Change block']

export function ContextMenuAnchoredDemo() {
  const blockRef = React.useRef<HTMLDivElement>(null)

  return (
    <div
      ref={blockRef}
      className="flex w-60 items-start gap-1 rounded-2xl border-[0.5px] border-components-card-border bg-components-card-bg p-3 shadow-xs"
    >
      <ContextMenu>
        <ContextMenuTrigger className="flex min-w-0 grow flex-col gap-1 select-none">
          <p className="flex items-center gap-2 system-sm-semibold text-text-primary">
            <span aria-hidden className="i-ri-book-open-line size-4 text-text-accent" />
            Knowledge retrieval
          </p>
          <p className="system-xs-regular text-text-tertiary">Product docs · Top 4 chunks</p>
        </ContextMenuTrigger>
        <ContextMenuPortal>
          <ContextMenuPositioner anchor={blockRef} side="right" align="start" sideOffset={8}>
            <ContextMenuPopup className="w-44 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur py-1 shadow-lg backdrop-blur-[5px]">
              {actions.map((action) => (
                <ContextMenuItem key={action}>{action}</ContextMenuItem>
              ))}
              <ContextMenuSeparator />
              <ContextMenuItem variant="destructive">Delete</ContextMenuItem>
            </ContextMenuPopup>
          </ContextMenuPositioner>
        </ContextMenuPortal>
      </ContextMenu>
      <Menu>
        <MenuTrigger
          render={
            <IconButton
              aria-label="More actions for Knowledge retrieval"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden className="i-ri-more-fill size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end" className="w-44">
          {actions.map((action) => (
            <MenuItem key={action}>{action}</MenuItem>
          ))}
          <MenuSeparator />
          <MenuItem variant="destructive">Delete</MenuItem>
        </MenuContent>
      </Menu>
    </div>
  )
}
