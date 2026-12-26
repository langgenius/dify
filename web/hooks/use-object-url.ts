import { useState, useSyncExternalStore } from 'react'

const getServerSnapshot = () => undefined

// Subscribing creates the URL, so a store must keep its identity for as long as its blob is current.
function createObjectUrlStore(blob: Blob | undefined) {
  let currentUrl: string | undefined
  return {
    blob,
    subscribe: (onStoreChange: () => void) => {
      if (!blob) return () => {}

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
  const [store, setStore] = useState(() => createObjectUrlStore(blob))
  if (store.blob !== blob) setStore(createObjectUrlStore(blob))

  return useSyncExternalStore(store.subscribe, store.getSnapshot, getServerSnapshot)
}
