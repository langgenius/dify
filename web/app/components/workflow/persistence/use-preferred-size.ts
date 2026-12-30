import type { StorageItem } from '@/utils/storage'
import { useState } from 'react'
import { useStorageValue } from '@/utils/storage'

/**
 * A panel size the user prefers, held to the space available now. Spread the result on a
 * `ResizeHandle` and give the panel its `value`.
 *
 * Only a finished resize changes the stored preference; a lack of space does not.
 */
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
  }
}
