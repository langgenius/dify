import { Button } from '@langgenius/dify-ui/button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'

const actions = [
  { label: 'Edit info', icon: 'i-ri-edit-line' },
  { label: 'Duplicate', icon: 'i-ri-file-copy-line' },
  { label: 'Export DSL', icon: 'i-ri-download-2-line' },
] as const

export function MenuHeroDemo() {
  return (
    <Menu>
      <MenuTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        App actions
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </MenuTrigger>
      <MenuContent align="start" className="w-44">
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
  )
}
