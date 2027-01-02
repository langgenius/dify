import type { StorageItem } from '@/utils/storage'
import { useState } from 'react'
import { useStorageValue } from '@/utils/storage'

/** The props of a `ResizeHandle` for a remembered size. A lack of space never changes the preference. */
export function usePreferredSize(
  preference: StorageItem<number>,
  { min, max }: { min: number; max: number },
) {
  const preferred = useStorageValue(preference)
  const [draft, setDraft] = useState<number>()

  return {
    value: Math.max(min, Math.min(draft ?? preferred, max)),
    min,
    max,
    onValueChange: (value: number) => setDraft(value),
    onValueCommitted: (value: number) => {
      preference.set(value)
      setDraft(undefined)
    },
    onReset: preference.reset,
  }
}
