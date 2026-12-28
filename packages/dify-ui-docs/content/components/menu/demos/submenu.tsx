import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuSubmenu,
  MenuSubmenuTrigger,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'

const folders = ['Product docs', 'Support tickets', 'Release notes']

export function MenuSubmenuDemo() {
  return (
    <Menu>
      <MenuTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        Document actions
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </MenuTrigger>
      <MenuContent className="w-48">
        <MenuItem>Rename</MenuItem>
        <MenuItem>Download</MenuItem>
        <MenuSubmenu>
          <MenuSubmenuTrigger>Move to</MenuSubmenuTrigger>
          <MenuContent className="w-44">
            {folders.map((folder) => (
              <MenuItem key={folder}>{folder}</MenuItem>
            ))}
          </MenuContent>
        </MenuSubmenu>
        <MenuSeparator />
        <MenuItem disabled>Re-index</MenuItem>
        <MenuItem variant="destructive">Delete</MenuItem>
      </MenuContent>
    </Menu>
  )
}
