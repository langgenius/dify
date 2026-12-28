import type { GenRes } from '@/service/debug'
import { isPlainObject } from 'es-toolkit/predicate'
import { createSessionStorageItem, createStorageItemFamily, useStorageValue } from '@/utils/storage'

type Params = {
  storageKey: string
}

type GenDataHistory = {
  versions: GenRes[]
  index: number
}

const isGenDataHistory = (stored: unknown): stored is GenDataHistory =>
  isPlainObject(stored) &&
  Array.isArray(stored.versions) &&
  stored.versions.every(
    (version) => isPlainObject(version) && typeof version.modified === 'string',
  ) &&
  typeof stored.index === 'number' &&
  Number.isInteger(stored.index) &&
  stored.index >= 0

const historyStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`gen-data-${storageKey}-history`, {
    is: isGenDataHistory,
    defaultValue: { versions: [], index: 0 },
  }),
)

const useGenData = ({ storageKey }: Params) => {
  const historyItem = historyStorage(storageKey)
  const { versions, index } = useStorageValue(historyItem)
  const currentVersionIndex = Math.min(Math.max(index, 0), Math.max(versions.length - 1, 0))

  const addVersion = (version: GenRes) => {
    historyItem.set((current) => {
      const nextVersions = [...current.versions, version]
      return { versions: nextVersions, index: nextVersions.length - 1 }
    })
  }

  const setCurrentVersionIndex = (next: number | ((current: number) => number)) => {
    historyItem.set((current) => ({
      ...current,
      index: typeof next === 'function' ? next(current.index) : next,
    }))
  }

  return {
    versions,
    addVersion,
    currentVersionIndex,
    setCurrentVersionIndex,
    current: versions[currentVersionIndex],
  }
}

export default useGenData
