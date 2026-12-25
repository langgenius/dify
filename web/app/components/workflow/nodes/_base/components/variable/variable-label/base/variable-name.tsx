import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useVarName } from '../hooks'

type VariableNameProps = {
  variables: string[]
  className?: string
  notShowFullPath?: boolean
}
const VariableName = ({ variables, className, notShowFullPath }: VariableNameProps) => {
  const varName = useVarName(variables, notShowFullPath)

  return (
    <span className={cn('truncate system-xs-medium', className)} title={varName}>
      {varName}
    </span>
  )
}

export default memo(VariableName)
