const RELOADED_BUILD_KEY = 'dify-chunk-reload-build'

const chunkLoadErrors = new WeakSet<object>()
let reloading = false

/** Remembers which errors come from a missing chunk, so error boundaries can recognize them. */
export function trackChunkLoadErrors() {
  window.addEventListener('vite:preloadError', (event) => {
    chunkLoadErrors.add(event.payload)
  })
}

export function isChunkLoadError(error: unknown) {
  return typeof error === 'object' && error !== null && chunkLoadErrors.has(error)
}

function getBuildId() {
  return document.querySelector<HTMLScriptElement>('script[type="module"][src]')?.src ?? ''
}

/**
 * A deployment removes the chunks of the previous build, so an open tab needs the new document.
 * Each build reloads at most once on its own: a chunk still missing after that is a real failure.
 */
export function shouldReloadForChunkError(error: unknown) {
  if (!isChunkLoadError(error)) return false
  if (reloading) return true
  try {
    return navigator.onLine && sessionStorage.getItem(RELOADED_BUILD_KEY) !== getBuildId()
  } catch {
    return false
  }
}

export function reloadForChunkError() {
  if (reloading) return
  reloading = true
  sessionStorage.setItem(RELOADED_BUILD_KEY, getBuildId())
  window.location.reload()
}
