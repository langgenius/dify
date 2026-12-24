import { useMemo, useSyncExternalStore } from 'react'

const emptySubscribe = () => () => {}
const getServerSnapshot = () => undefined

// Lives outside the hook so that each blob owns one store: React Compiler caches closures one by one
// and would keep a `getSnapshot` that reads the variable of a previous blob.
function createObjectUrlStore(blob: Blob) {
  let currentUrl: string | undefined
  return {
    subscribe: (onStoreChange: () => void) => {
      currentUrl = URL.createObjectURL(blob)
      onStoreChange()
      return () => {
        const urlToRevoke = currentUrl
        currentUrl = undefined
        if (urlToRevoke) URL.revokeObjectURL(urlToRevoke)
      }
    },
    getSnapshot: () => currentUrl,
  }
}

/**
 * Manages an object URL for a Blob/File, revoking the previous URL when the
 * blob changes or the owning component unmounts.
 */
export function useObjectUrl(blob: Blob | undefined): string | undefined {
  const store = useMemo(() => (blob ? createObjectUrlStore(blob) : null), [blob])

  return useSyncExternalStore(
    store ? store.subscribe : emptySubscribe,
    store ? store.getSnapshot : getServerSnapshot,
    getServerSnapshot,
  )
}
