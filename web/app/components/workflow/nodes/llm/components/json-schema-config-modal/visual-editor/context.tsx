import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useMitt } from '@/hooks/use-mitt'
import { MittContext } from './mitt-context'
import { createVisualEditorStore, VisualEditorContext } from './store'

type VisualEditorProviderProps = {
  children: React.ReactNode
}

export const VisualEditorContextProvider = ({ children }: VisualEditorProviderProps) => {
  const storeRef = useRefWithInit(createVisualEditorStore)

  return <VisualEditorContext value={storeRef.current}>{children}</VisualEditorContext>
}

export const MittProvider = ({ children }: { children: React.ReactNode }) => {
  const mitt = useMitt()

  return <MittContext value={mitt}>{children}</MittContext>
}
