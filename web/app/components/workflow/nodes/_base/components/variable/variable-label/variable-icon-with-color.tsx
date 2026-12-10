import type { VariableIconProps } from './base/variable-icon'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import VariableIcon from './base/variable-icon'
import { useVarColor } from './hooks'

type VariableIconWithColorProps = {
  isExceptionVariable?: boolean
} & VariableIconProps

const EMPTY_VARIABLES: string[] = []

const VariableIconWithColor = ({
  isExceptionVariable,
  variableCategory,
  variables = EMPTY_VARIABLES,
  className,
}: VariableIconWithColorProps) => {
  const varColorClassName = useVarColor(variables, isExceptionVariable, variableCategory)
  return (
    <VariableIcon
      variables={variables}
      variableCategory={variableCategory}
      className={cn(varColorClassName, className)}
    />
  )
}

export default memo(VariableIconWithColor)
