import type { ArrayType, Type } from '../../../../types'
import {
  Select,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

export type TypeItem = {
  value: Type | ArrayType
  text: string
}

type TypeSelectorProps = {
  items: TypeItem[]
  currentValue: Type | ArrayType
  onSelect: (item: TypeItem) => void
}

const TypeSelector = ({ items, currentValue, onSelect }: TypeSelectorProps) => {
  return (
    <Select<Type | ArrayType>
      value={currentValue}
      onValueChange={(nextValue) => {
        const selected = items.find((item) => item.value === nextValue)
        if (selected) onSelect(selected)
      }}
    >
      <SelectTrigger className="h-auto w-auto rounded-[5px] bg-transparent p-0.5 ps-1 hover:bg-state-base-hover data-popup-open:bg-state-base-hover">
        <SelectValue className="system-xs-medium text-text-tertiary" />
        <SelectIcon />
      </SelectTrigger>
      <SelectPortal>
        <SelectPositioner>
          <SelectPopup className="w-40 rounded-xl border-[0.5px] p-1 shadow-lg shadow-shadow-shadow-5">
            <SelectList className="p-0">
              {items.map((item) => (
                <SelectItem<Type | ArrayType>
                  key={item.value}
                  value={item.value}
                  className="gap-x-1 rounded-lg px-2 py-1"
                  render={(props, state) => (
                    <div {...props} className={props.className}>
                      <SelectItemText className="px-1 system-sm-medium text-text-secondary">
                        {item.text}
                      </SelectItemText>
                      {state.selected && (
                        <span
                          aria-hidden="true"
                          className="i-ri-check-line size-4 text-text-accent"
                        />
                      )}
                      <SelectItemIndicator className="hidden" />
                    </div>
                  )}
                />
              ))}
            </SelectList>
          </SelectPopup>
        </SelectPositioner>
      </SelectPortal>
    </Select>
  )
}

export default TypeSelector
