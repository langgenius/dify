'use client'

import type { ReactNode } from 'react'
import type { DebugWithMultipleModelContextType } from './context'
import { ContextSelectorProvider } from '@/context/selector-provider'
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
  return (
    <ContextSelectorProvider
      context={DebugWithMultipleModelContext}
      value={{
        onMultipleModelConfigsChange,
        multipleModelConfigs,
        onDebugWithMultipleModelChange,
        checkCanSend,
        onOpenLog,
      }}
    >
      {children}
    </ContextSelectorProvider>
  )
}
