import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'

export function IconButtonCompositionDemo() {
  const [pinned, setPinned] = React.useState(false)

  return (
    <div className="flex w-72 items-center gap-2 rounded-xl border border-divider-subtle bg-components-card-bg p-3">
      <span aria-hidden="true" className="i-ri-robot-2-line size-5 text-text-accent" />
      <span className="grow system-sm-semibold text-text-primary">Customer Support Bot</span>
      <Tooltip>
        <TooltipTrigger
          render={
            <Toggle
              pressed={pinned}
              onPressedChange={setPinned}
              render={
                <IconButton aria-label="Pin app" className="data-pressed:text-text-accent">
                  <span
                    aria-hidden="true"
                    className={pinned ? 'i-ri-pushpin-fill size-4' : 'i-ri-pushpin-line size-4'}
                  />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>Pin app</TooltipContent>
      </Tooltip>
      <Menu>
        <MenuTrigger
          render={
            <IconButton
              aria-label="More actions"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden="true" className="i-ri-more-fill size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end">
          <MenuItem>Duplicate</MenuItem>
          <MenuItem>Export DSL</MenuItem>
          <MenuSeparator />
          <MenuItem variant="destructive">Delete</MenuItem>
        </MenuContent>
      </Menu>
    </div>
  )
}
