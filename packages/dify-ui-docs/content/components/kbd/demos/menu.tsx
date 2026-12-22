import { Button } from '@langgenius/dify-ui/button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'

const nodeActions = [
  { label: 'Copy', icon: 'i-ri-file-copy-line', keys: ['⌘', 'C'] },
  { label: 'Duplicate', icon: 'i-ri-stack-line', keys: ['⌘', 'D'] },
  { label: 'Run this step', icon: 'i-ri-play-line', keys: ['⇧', 'R'] },
]

export function KbdMenuDemo() {
  return (
    <Menu>
      <MenuTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        LLM node
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </MenuTrigger>
      <MenuContent align="start" className="w-56">
        {nodeActions.map(({ label, icon, keys }) => (
          <MenuItem key={label}>
            <span aria-hidden="true" className={`${icon} size-4 shrink-0 text-text-tertiary`} />
            <span className="min-w-0 flex-1 truncate">{label}</span>
            <KbdGroup aria-hidden="true">
              {keys.map((key) => (
                <Kbd key={key}>{key}</Kbd>
              ))}
            </KbdGroup>
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem variant="destructive">
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
          <span className="min-w-0 flex-1 truncate">Delete</span>
          <Kbd aria-hidden="true">Del</Kbd>
        </MenuItem>
      </MenuContent>
    </Menu>
  )
}
