import type { CheckboxProps } from '@langgenius/dify-ui/checkbox'
import type { ReactNode } from 'react'
import { Checkbox } from '@langgenius/dify-ui/checkbox'

type FilterCheckboxProps = Omit<CheckboxProps, 'className'> & {
  children: ReactNode
}

/** On/off filter for a list toolbar. The children label the checkbox. */
export function FilterCheckbox({ children, ...props }: FilterCheckboxProps) {
  return (
    <label className="flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 py-1 whitespace-nowrap">
      <Checkbox {...props} />
      <span className="p-1 system-sm-regular text-text-secondary">{children}</span>
    </label>
  )
}
