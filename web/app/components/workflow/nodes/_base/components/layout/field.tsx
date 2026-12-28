import type { ReactNode } from 'react'
import type { FieldTitleProps } from './field-title'
import { memo, useState } from 'react'
import { FieldTitle } from './field-title'

export type FieldProps = {
  fieldTitleProps?: FieldTitleProps
  children?: ReactNode
  disabled?: boolean
  supportCollapse?: boolean
}
export const Field = memo(
  ({ fieldTitleProps, children, supportCollapse, disabled }: FieldProps) => {
    const [collapsed, setCollapsed] = useState(false)

    return (
      <div>
        <FieldTitle
          {...fieldTitleProps}
          collapsed={supportCollapse ? collapsed : undefined}
          onCollapse={supportCollapse ? setCollapsed : undefined}
          showArrow={supportCollapse}
          disabled={disabled}
        />
        {supportCollapse && !collapsed && children}
        {!supportCollapse && children}
      </div>
    )
  },
)
