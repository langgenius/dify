import { isString } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const recentEmojisStorage = createLocalStorageItem('dify-icon-picker-recent-emojis', {
  is: (stored): stored is string[] => Array.isArray(stored) && stored.every(isString),
  defaultValue: [],
})

export function addRecentEmoji(emoji: string) {
  recentEmojisStorage.set((recent) =>
    [emoji, ...recent.filter((item) => item !== emoji)].slice(0, 9),
  )
}
