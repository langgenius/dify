import type { useMitt } from '@/hooks/use-mitt'
import { noop } from 'es-toolkit/function'
import { createContext, use } from 'react'

export const MittContext = createContext<ReturnType<typeof useMitt>>({
  emit: noop,
  subscribe: () => noop,
})

export const useMittContext = () => {
  return use(MittContext)
}
