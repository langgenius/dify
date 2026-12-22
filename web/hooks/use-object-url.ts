import { useMemo, useSyncExternalStore } from 'react'

const emptySubscribe = () => () => {}
const getServerSnapshot = () => undefined

/**
 * Manages an object URL for a Blob/File, revoking the previous URL when the
 * blob changes or the owning component unmounts.
 */
export function useObjectUrl(blob: Blob | undefined): string | undefined {
  const store = useMemo(() => {
    if (!blob) return null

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
  }, [blob])

  return useSyncExternalStore(
    store ? store.subscribe : emptySubscribe,
    store ? store.getSnapshot : getServerSnapshot,
    getServerSnapshot,
  )
}
