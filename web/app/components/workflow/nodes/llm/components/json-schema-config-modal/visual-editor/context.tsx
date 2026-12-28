import { useState } from 'react'
import { useMitt } from '@/hooks/use-mitt'
import { MittContext } from './mitt-context'
import { createVisualEditorStore, VisualEditorContext } from './store'

type VisualEditorProviderProps = {
  children: React.ReactNode
}

export const VisualEditorContextProvider = ({ children }: VisualEditorProviderProps) => {
  const [store] = useState(createVisualEditorStore)

  return <VisualEditorContext value={store}>{children}</VisualEditorContext>
}

export const MittProvider = ({ children }: { children: React.ReactNode }) => {
  const mitt = useMitt()

  return <MittContext value={mitt}>{children}</MittContext>
}
