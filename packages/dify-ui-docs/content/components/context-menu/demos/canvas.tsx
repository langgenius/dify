import {
  ContextMenu,
  ContextMenuCheckboxItem,
  ContextMenuCheckboxItemIndicator,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuSubmenu,
  ContextMenuSubmenuTrigger,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuCheckboxItem,
  MenuCheckboxItemIndicator,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuSubmenu,
  MenuSubmenuTrigger,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import * as React from 'react'

const blocks = ['LLM', 'Knowledge retrieval', 'Code', 'HTTP request']

export function ContextMenuCanvasDemo() {
  const [showMinimap, setShowMinimap] = React.useState(true)

  return (
    <div className="relative w-full max-w-120">
      <ContextMenu>
        <ContextMenuTrigger className="flex h-48 items-center justify-center rounded-xl border border-dashed border-divider-regular bg-background-body system-sm-regular text-text-tertiary select-none">
          Right-click the canvas
        </ContextMenuTrigger>
        <ContextMenuContent className="w-48">
          <ContextMenuSubmenu>
            <ContextMenuSubmenuTrigger>Add block</ContextMenuSubmenuTrigger>
            <ContextMenuContent className="w-48">
              {blocks.map((block) => (
                <ContextMenuItem key={block}>{block}</ContextMenuItem>
              ))}
            </ContextMenuContent>
          </ContextMenuSubmenu>
          <ContextMenuItem>Add note</ContextMenuItem>
          <ContextMenuItem disabled>Paste here</ContextMenuItem>
          <ContextMenuSeparator />
          <ContextMenuCheckboxItem checked={showMinimap} onCheckedChange={setShowMinimap}>
            Show minimap
            <ContextMenuCheckboxItemIndicator />
          </ContextMenuCheckboxItem>
        </ContextMenuContent>
      </ContextMenu>
      <Menu>
        <MenuTrigger
          render={
            <IconButton
              aria-label="Canvas actions"
              className="absolute end-2 top-2 data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden className="i-ri-more-fill size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end" className="w-48">
          <MenuSubmenu>
            <MenuSubmenuTrigger>Add block</MenuSubmenuTrigger>
            <MenuContent className="w-48">
              {blocks.map((block) => (
                <MenuItem key={block}>{block}</MenuItem>
              ))}
            </MenuContent>
          </MenuSubmenu>
          <MenuItem>Add note</MenuItem>
          <MenuItem disabled>Paste here</MenuItem>
          <MenuSeparator />
          <MenuCheckboxItem checked={showMinimap} onCheckedChange={setShowMinimap}>
            Show minimap
            <MenuCheckboxItemIndicator />
          </MenuCheckboxItem>
        </MenuContent>
      </Menu>
    </div>
  )
}
