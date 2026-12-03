import type { FeaturesState } from './store'
import { useState } from 'react'
import { createFeaturesStore, FeaturesContext } from './store'

type FeaturesProviderProps = {
  children: React.ReactNode
} & Partial<FeaturesState>
export const FeaturesProvider = ({ children, ...props }: FeaturesProviderProps) => {
  const [store] = useState(() => createFeaturesStore(props))

  return <FeaturesContext.Provider value={store}>{children}</FeaturesContext.Provider>
}
