import type { QueryClient } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'

const optimisticSequences = new WeakMap<QueryClient, Map<string, number>>()
const optimisticVersions = new WeakMap<QueryClient, Map<string, number>>()
const sequenceListeners = new WeakMap<QueryClient, Map<string, Set<() => void>>>()

/** Returns the latest optimistic write sequence number claimed for a logical resource key. */
export function getLatestOptimisticSequence(client: QueryClient, key: string): number | undefined {
  return optimisticSequences.get(client)?.get(key)
}

/** Returns a monotonic version counter incremented whenever a key's optimistic state changes. */
export function getOptimisticSequenceVersion(client: QueryClient, key: string): number {
  return optimisticVersions.get(client)?.get(key) ?? 0
}

/** Bumps the key's version and notifies subscribers watching its optimistic ledger state. */
export function notifyOptimisticSequence(client: QueryClient, key: string): void {
  if (!key) return
  let versionMap = optimisticVersions.get(client)
  if (!versionMap) {
    versionMap = new Map()
    optimisticVersions.set(client, versionMap)
  }
  versionMap.set(key, (versionMap.get(key) ?? 0) + 1)

  const listeners = sequenceListeners.get(client)?.get(key)
  if (!listeners) return
  for (const listener of Array.from(listeners)) listener()
}

/** Subscribes to optimistic sequence and ledger changes for a logical resource key. */
export function subscribeOptimisticSequence(
  client: QueryClient,
  key: string,
  listener: () => void,
): () => void {
  if (!key) return noop
  let listenerMap = sequenceListeners.get(client)
  if (!listenerMap) {
    listenerMap = new Map()
    sequenceListeners.set(client, listenerMap)
  }
  let listeners = listenerMap.get(key)
  if (!listeners) {
    listeners = new Set()
    listenerMap.set(key, listeners)
  }
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) listenerMap.delete(key)
  }
}

/** Claims the next optimistic write sequence number for a logical resource key. */
export function beginOptimisticSequence(client: QueryClient, key: string): number {
  let map = optimisticSequences.get(client)
  if (!map) {
    map = new Map()
    optimisticSequences.set(client, map)
  }
  const next = (map.get(key) ?? 0) + 1
  map.set(key, next)
  notifyOptimisticSequence(client, key)
  return next
}

/** Returns true when no newer optimistic write has started for the same key. */
export function isLatestOptimisticSequence(
  client: QueryClient,
  key: string,
  sequence: number,
): boolean {
  return getLatestOptimisticSequence(client, key) === sequence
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
