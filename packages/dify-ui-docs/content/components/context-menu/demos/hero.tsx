import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'

const actions = [
  { label: 'Rename', icon: 'i-ri-edit-line' },
  { label: 'Download', icon: 'i-ri-download-2-line' },
  { label: 'Disable', icon: 'i-ri-forbid-line' },
]

export function ContextMenuHeroDemo() {
  return (
    <div className="flex w-80 items-center gap-2 rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg p-3 shadow-xs">
      <ContextMenu>
        <ContextMenuTrigger className="flex min-w-0 grow items-center gap-3 select-none">
          <span aria-hidden className="i-ri-file-text-line size-5 shrink-0 text-text-tertiary" />
          <div className="min-w-0">
            <p className="truncate system-sm-medium text-text-secondary">Pricing FAQ.pdf</p>
            <p className="system-xs-regular text-text-tertiary">24 chunks · Updated 2 hours ago</p>
          </div>
        </ContextMenuTrigger>
        <ContextMenuContent className="w-40">
          {actions.map((action) => (
            <ContextMenuItem key={action.label}>
              <span aria-hidden className={`${action.icon} size-4 shrink-0 text-text-tertiary`} />
              {action.label}
            </ContextMenuItem>
          ))}
          <ContextMenuSeparator />
          <ContextMenuItem variant="destructive">
            <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
            Delete
          </ContextMenuItem>
        </ContextMenuContent>
      </ContextMenu>
      <Menu>
        <MenuTrigger
          render={
            <IconButton
              aria-label="More actions for Pricing FAQ.pdf"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden className="i-ri-more-fill size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end" className="w-40">
          {actions.map((action) => (
            <MenuItem key={action.label}>
              <span aria-hidden className={`${action.icon} size-4 shrink-0 text-text-tertiary`} />
              {action.label}
            </MenuItem>
          ))}
          <MenuSeparator />
          <MenuItem variant="destructive">
            <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
            Delete
          </MenuItem>
        </MenuContent>
      </Menu>
    </div>
  )
}
