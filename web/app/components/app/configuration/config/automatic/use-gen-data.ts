import type { GenRes } from '@/service/debug'
import { useSessionStorage } from 'foxact/use-session-storage'
import { useCallback } from 'react'

type Params = {
  storageKey: string
}
const keyPrefix = 'gen-data-'
const EMPTY_VERSIONS: GenRes[] = []

const useGenData = ({ storageKey }: Params) => {
  const [versions, setVersions] = useSessionStorage<GenRes[]>(
    `${keyPrefix}${storageKey}-versions`,
    EMPTY_VERSIONS,
  )

  const [currentVersionIndex, setCurrentVersionIndex] = useSessionStorage<number>(
    `${keyPrefix}${storageKey}-version-index`,
    0,
  )

  const current = versions[currentVersionIndex || 0]

  const addVersion = useCallback(
    (version: GenRes) => {
      setCurrentVersionIndex(() => versions.length)
      setVersions((prev) => [...(prev ?? []), version])
    },
    [setVersions, setCurrentVersionIndex, versions.length],
  )

  return {
    versions,
    addVersion,
    currentVersionIndex,
    setCurrentVersionIndex,
    current,
  }
}

export default useGenData
