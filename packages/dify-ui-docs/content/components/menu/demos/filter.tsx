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

const blockGroups = [
  { label: 'Logic', blocks: ['If/Else', 'Iteration', 'Loop', 'Question classifier'] },
  {
    label: 'Transform',
    blocks: ['Code', 'Template', 'Variable aggregator', 'Parameter extractor'],
  },
  { label: 'Knowledge', blocks: ['Knowledge retrieval', 'Document extractor'] },
  { label: 'Output', blocks: ['Answer', 'End', 'HTTP request'] },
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
          <span aria-hidden className="i-ri-add-line size-4" />
          Add block
        </MenuTrigger>
        <MenuContent className="w-60">
          <MenuInputGroup>
            <span
              aria-hidden
              className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
            />
            <MenuInput aria-label="Search blocks" placeholder="e.g. Knowledge retrieval" />
            <MenuClear />
          </MenuInputGroup>
          <MenuEmpty>No blocks match</MenuEmpty>
          <MenuList>
            {blockGroups.map((group, index) => (
              <MenuGroup key={group.label}>
                {index > 0 && <MenuSeparator />}
                <MenuGroupLabel>{group.label}</MenuGroupLabel>
                {group.blocks.map((block) => (
                  <MenuItem key={block}>{block}</MenuItem>
                ))}
              </MenuGroup>
            ))}
          </MenuList>
        </MenuContent>
      </Menu>
    </MenuFilterProvider>
  )
}
