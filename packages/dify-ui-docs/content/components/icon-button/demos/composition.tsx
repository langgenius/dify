import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function IconButtonCompositionDemo() {
  return (
    <div className="flex items-center gap-1.5">
      <Tooltip>
        <TooltipTrigger
          render={
            <Toggle
              className="group data-pressed:bg-state-accent-active data-pressed:text-text-accent data-pressed:hover:bg-state-accent-active-alt"
              render={
                <IconButton aria-label="Pin app" size="lg">
                  <span
                    aria-hidden="true"
                    className="group-not-data-pressed:i-ri-pushpin-line group-not-data-pressed:size-4 group-data-pressed:i-ri-pushpin-fill group-data-pressed:size-4"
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
              size="lg"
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
