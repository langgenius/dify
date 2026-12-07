import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useMitt } from '@/hooks/use-mitt'
import { MittContext } from './mitt-context'
import { createVisualEditorStore, VisualEditorContext } from './store'

type VisualEditorProviderProps = {
  children: React.ReactNode
}

export const VisualEditorContextProvider = ({ children }: VisualEditorProviderProps) => {
  const storeRef = useRefWithInit(createVisualEditorStore)

  return (
    <VisualEditorContext.Provider value={storeRef.current}>{children}</VisualEditorContext.Provider>
  )
}

export const MittProvider = ({ children }: { children: React.ReactNode }) => {
  const mitt = useMitt()

  return <MittContext.Provider value={mitt}>{children}</MittContext.Provider>
}
