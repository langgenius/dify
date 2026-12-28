import { useSyncExternalStore } from 'react'
import { getIsAmplitudeInitialized, subscribeAmplitudeInitialization } from './init'

export function useAmplitudeInitialized() {
  return useSyncExternalStore(subscribeAmplitudeInitialization, getIsAmplitudeInitialized)
}
