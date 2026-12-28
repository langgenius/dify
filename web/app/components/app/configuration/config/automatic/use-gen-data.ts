import type { GenRes } from '@/service/debug'
import { isNumber, isPlainObject } from 'es-toolkit/predicate'
import { createSessionStorageItem, createStorageItemFamily, useStorageValue } from '@/utils/storage'

type Params = {
  storageKey: string
}

const isGenResList = (stored: unknown): stored is GenRes[] =>
  Array.isArray(stored) &&
  stored.every((version) => isPlainObject(version) && typeof version.modified === 'string')

const versionsStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`gen-data-${storageKey}-versions`, {
    is: isGenResList,
    defaultValue: [],
  }),
)

const versionIndexStorage = createStorageItemFamily((storageKey: string) =>
  createSessionStorageItem(`gen-data-${storageKey}-version-index`, {
    is: isNumber,
    defaultValue: 0,
  }),
)

const useGenData = ({ storageKey }: Params) => {
  const versionsItem = versionsStorage(storageKey)
  const versionIndexItem = versionIndexStorage(storageKey)
  const versions = useStorageValue(versionsItem)
  const currentVersionIndex = useStorageValue(versionIndexItem)

  const addVersion = (version: GenRes) => {
    versionsItem.set((current) => [...current, version])
    versionIndexItem.set(versionsItem.get().length - 1)
  }

  return {
    versions,
    addVersion,
    currentVersionIndex,
    setCurrentVersionIndex: versionIndexItem.set,
    current: versions[currentVersionIndex],
  }
}

export default useGenData
