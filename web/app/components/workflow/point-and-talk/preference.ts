import { createLocalStorageState } from 'foxact/create-local-storage-state'

// Providers define their own effort levels, including values beyond low/medium/high.
export const [useEffort, useEffortValue] = createLocalStorageState<string>(
  'dify-point-and-talk-reasoning-effort',
  'low',
)
