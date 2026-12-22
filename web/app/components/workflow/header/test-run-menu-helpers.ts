import type { KeyboardEvent } from 'react'
import type { TriggerOption } from './test-run-menu.types'

export type ShortcutMapping = {
  option: TriggerOption
  shortcutKey: string
}

export const getNormalizedShortcutKey = (event: Pick<KeyboardEvent, 'key'>) => {
  return event.key === '`' ? '~' : event.key
}

export function handleShortcutMenuKeyDown(
  event: KeyboardEvent,
  shortcutMappings: ShortcutMapping[],
  onSelect: (option: TriggerOption) => void,
) {
  if (
    event.defaultPrevented ||
    event.nativeEvent.isComposing ||
    event.repeat ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey
  )
    return

  const normalizedKey = getNormalizedShortcutKey(event)
  const mapping = shortcutMappings.find(({ shortcutKey }) => shortcutKey === normalizedKey)
  if (!mapping) return

  event.preventDefault()
  event.stopPropagation()
  onSelect(mapping.option)
}
