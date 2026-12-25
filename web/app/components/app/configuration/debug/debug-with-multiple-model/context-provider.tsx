import type { ReactNode } from 'react'
import type { DebugWithMultipleModelContextType } from './context'
import { useMemo } from 'react'
import { DebugWithMultipleModelContext } from './context'

type DebugWithMultipleModelContextProviderProps = {
  children: ReactNode
} & DebugWithMultipleModelContextType
export const DebugWithMultipleModelContextProvider = ({
  children,
  onMultipleModelConfigsChange,
  multipleModelConfigs,
  onDebugWithMultipleModelChange,
  checkCanSend,
  onOpenLog,
}: DebugWithMultipleModelContextProviderProps) => {
  const value = useMemo<DebugWithMultipleModelContextType>(
    () => ({
      onMultipleModelConfigsChange,
      multipleModelConfigs,
      onDebugWithMultipleModelChange,
      checkCanSend,
      onOpenLog,
    }),
    [
      onMultipleModelConfigsChange,
      multipleModelConfigs,
      onDebugWithMultipleModelChange,
      checkCanSend,
      onOpenLog,
    ],
  )

  return <DebugWithMultipleModelContext value={value}>{children}</DebugWithMultipleModelContext>
}
