import type { StateCreator } from 'zustand'
import type { SliceFromInjection } from './store/workflow'
import { useState } from 'react'
import { createWorkflowStore, WorkflowContext } from './store/workflow'

type WorkflowProviderProps = {
  children: React.ReactNode
  injectWorkflowStoreSliceFn?: StateCreator<SliceFromInjection>
}
export const WorkflowContextProvider = ({
  children,
  injectWorkflowStoreSliceFn,
}: WorkflowProviderProps) => {
  const [store] = useState(() => createWorkflowStore({ injectWorkflowStoreSliceFn }))

  return <WorkflowContext value={store}>{children}</WorkflowContext>
}
