import type { QueryClient } from '@tanstack/react-query'

const optimisticSequences = new WeakMap<QueryClient, Map<string, number>>()

/** Claims the next optimistic write sequence number for a logical resource key. */
export function beginOptimisticSequence(client: QueryClient, key: string): number {
  let map = optimisticSequences.get(client)
  if (!map) {
    map = new Map()
    optimisticSequences.set(client, map)
  }
  const next = (map.get(key) ?? 0) + 1
  map.set(key, next)
  return next
}

/** Returns true when no newer optimistic write has started for the same key. */
export function isLatestOptimisticSequence(
  client: QueryClient,
  key: string,
  sequence: number,
): boolean {
  return optimisticSequences.get(client)?.get(key) === sequence
}

/** Computes the insertion index for a restored item relative to a shared committed ID baseline. */
export function resolveRestoredListIndex(
  currentIds: readonly string[],
  targetId: string,
  baselineOrder: readonly string[] | undefined,
  fallbackIndex: number,
  newItemsPosition: 'start' | 'end' = 'start',
): number {
  const clampedFallback = Math.min(Math.max(fallbackIndex, 0), currentIds.length)
  const targetBaselineIndex = baselineOrder?.indexOf(targetId) ?? -1
  if (targetBaselineIndex === -1) return clampedFallback

  const baselineIndexById = new Map<string, number>()
  baselineOrder!.forEach((id, index) => {
    baselineIndexById.set(id, index)
  })

  const insertAt = currentIds.findIndex((id) => {
    const index = baselineIndexById.get(id)
    if (index === undefined) return newItemsPosition === 'end'
    return index > targetBaselineIndex
  })
  return insertAt === -1 ? currentIds.length : insertAt
}
