import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'

export function MenuHeroDemo() {
  return (
    <Menu>
      <MenuTrigger
        render={
          <IconButton
            size="lg"
            aria-label="More actions"
            className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
          >
            <span aria-hidden className="i-ri-more-fill size-4" />
          </IconButton>
        }
      />
      <MenuContent align="end" className="w-48">
        <MenuItem>
          <span aria-hidden className="i-ri-edit-line size-4 shrink-0 text-text-tertiary" />
          Edit info
        </MenuItem>
        <MenuItem>
          <span aria-hidden className="i-ri-file-copy-line size-4 shrink-0 text-text-tertiary" />
          Duplicate
        </MenuItem>
        <MenuItem>
          <span aria-hidden className="i-ri-download-2-line size-4 shrink-0 text-text-tertiary" />
          Export DSL
        </MenuItem>
        <MenuSeparator />
        <MenuItem variant="destructive">
          <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
          Delete
        </MenuItem>
      </MenuContent>
    </Menu>
  )
}
