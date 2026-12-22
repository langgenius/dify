const LEFT_BUILDS_KEY = 'dify-left-builds'
const ENTRY_SELECTOR = 'script[type="module"][src]'

const chunkLoadErrors = new WeakSet<object>()

/** Remembers which errors come from a missing chunk, so error boundaries can recognize them. */
export function trackChunkLoadErrors() {
  window.addEventListener('vite:preloadError', (event) => {
    chunkLoadErrors.add(event.payload)
  })
}

export function isChunkLoadError(error: unknown) {
  return typeof error === 'object' && error !== null && chunkLoadErrors.has(error)
}

/** The hashed entry script names the build a document belongs to. */
const getBuild = (page: Document) => page.querySelector(ENTRY_SELECTOR)?.getAttribute('src')

async function fetchServedBuild() {
  // oxlint-disable-next-line no-restricted-globals -- Reads this page's own document, which is not an API.
  const response = await fetch(window.location.href, {
    cache: 'no-store',
    signal: AbortSignal.timeout(5000),
  })
  return getBuild(new DOMParser().parseFromString(await response.text(), 'text/html'))
}

/**
 * A deployment removes the chunks of the previous build, so an open tab needs the new document.
 * Reloads only when the server answers with another build: during an outage the current page is
 * worth more than an error document. Leaves each build once, so replicas on different builds
 * cannot bounce a tab between them. Resolves to whether the page is reloading.
 */
export async function reloadIntoNewBuild(): Promise<boolean> {
  try {
    const currentBuild = getBuild(document)
    const servedBuild = await fetchServedBuild()
    if (!currentBuild || !servedBuild || servedBuild === currentBuild) return false

    const leftBuilds = (sessionStorage.getItem(LEFT_BUILDS_KEY) ?? '').split(' ')
    if (leftBuilds.includes(currentBuild)) return false
    sessionStorage.setItem(LEFT_BUILDS_KEY, [...leftBuilds, currentBuild].join(' ').trim())
  } catch {
    return false
  }
  window.location.reload()
  return true
}
