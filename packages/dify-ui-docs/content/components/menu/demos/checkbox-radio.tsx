import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuCheckboxItem,
  MenuCheckboxItemIndicator,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import * as React from 'react'

type SortOrder = 'updated' | 'created' | 'name'

export function MenuCheckboxRadioDemo() {
  const [sortOrder, setSortOrder] = React.useState<SortOrder>('updated')
  const [showArchived, setShowArchived] = React.useState(false)

  return (
    <Menu>
      <MenuTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        <span aria-hidden="true" className="i-ri-equalizer-line size-4" />
        View
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </MenuTrigger>
      <MenuContent className="w-52">
        <MenuGroup>
          <MenuGroupLabel>Sort by</MenuGroupLabel>
          <MenuRadioGroup<SortOrder> value={sortOrder} onValueChange={setSortOrder}>
            <MenuRadioItem<SortOrder> value="updated">
              Last edited
              <MenuRadioItemIndicator />
            </MenuRadioItem>
            <MenuRadioItem<SortOrder> value="created">
              Date created
              <MenuRadioItemIndicator />
            </MenuRadioItem>
            <MenuRadioItem<SortOrder> value="name">
              Name
              <MenuRadioItemIndicator />
            </MenuRadioItem>
          </MenuRadioGroup>
        </MenuGroup>
        <MenuSeparator />
        <MenuCheckboxItem checked={showArchived} onCheckedChange={setShowArchived}>
          Show archived apps
          <MenuCheckboxItemIndicator />
        </MenuCheckboxItem>
      </MenuContent>
    </Menu>
  )
}
