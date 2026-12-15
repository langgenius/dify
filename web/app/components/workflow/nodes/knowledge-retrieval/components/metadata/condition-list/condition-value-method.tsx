import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { capitalize } from 'es-toolkit/string'

export type ConditionValueMethodProps = {
  valueMethod?: string
  onValueMethodChange: (v: string) => void
}
const options = ['variable', 'constant']
const ConditionValueMethod = ({
  valueMethod = 'variable',
  onValueMethodChange,
}: ConditionValueMethodProps) => {
  return (
    <Menu>
      <MenuTrigger render={<Button className="shrink-0" variant="ghost" size="small" />}>
        {capitalize(valueMethod)}
        <span aria-hidden className="i-ri-arrow-down-s-line size-3.5" />
      </MenuTrigger>
      <MenuContent align="start" sideOffset={4} className="w-28">
        <MenuRadioGroup
          value={valueMethod}
          onValueChange={(nextValue) => {
            if (nextValue === valueMethod) return
            onValueMethodChange(nextValue)
          }}
        >
          {options.map((option) => (
            <MenuRadioItem key={option} value={option} closeOnClick>
              <span className="grow">{capitalize(option)}</span>
              <MenuRadioItemIndicator />
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  )
}

export default ConditionValueMethod
