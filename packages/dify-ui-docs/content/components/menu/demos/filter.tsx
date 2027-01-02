import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuClear,
  MenuContent,
  MenuEmpty,
  MenuFilterProvider,
  MenuGroup,
  MenuGroupLabel,
  MenuInput,
  MenuInputGroup,
  MenuItem,
  MenuList,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'

const actionGroups = [
  { label: 'File', actions: ['New file', 'Open', 'Save', 'Save as', 'Duplicate'] },
  { label: 'Edit', actions: ['Undo', 'Redo', 'Cut', 'Copy', 'Paste'] },
  { label: 'Share', actions: ['Copy link', 'Export as PDF', 'Send by email', 'Print'] },
]

export function MenuFilterDemo() {
  return (
    <MenuFilterProvider>
      <Menu>
        <MenuTrigger
          render={
            <Button
              variant="secondary-accent"
              className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover"
            />
          }
        >
          Actions
        </MenuTrigger>
        <MenuContent className="w-60">
          <MenuInputGroup>
            <span
              aria-hidden
              className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
            />
            <MenuInput aria-label="Search actions" placeholder="e.g. Export" />
            <MenuClear />
          </MenuInputGroup>
          <MenuEmpty>No actions match</MenuEmpty>
          <MenuList>
            {actionGroups.map((group, index) => (
              <MenuGroup key={group.label}>
                {index > 0 && <MenuSeparator />}
                <MenuGroupLabel>{group.label}</MenuGroupLabel>
                {group.actions.map((action) => (
                  <MenuItem key={action}>{action}</MenuItem>
                ))}
              </MenuGroup>
            ))}
          </MenuList>
        </MenuContent>
      </Menu>
    </MenuFilterProvider>
  )
}
