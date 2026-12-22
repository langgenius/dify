const reload = vi.fn()

async function loadModule() {
  vi.resetModules()
  const module = await import('../chunk-load-error')
  module.trackChunkLoadErrors()
  return module
}

function failChunk() {
  const error = new TypeError('Failed to fetch dynamically imported module')
  window.dispatchEvent(Object.assign(new Event('vite:preloadError'), { payload: error }))
  return error
}

function setBuild(name: string) {
  document.head.innerHTML = ''
  const script = document.createElement('script')
  script.type = 'module'
  script.setAttribute('src', `/assets/${name}.js`)
  // Keep the DOM from running the script; only its URL matters here.
  vi.spyOn(document, 'querySelector').mockReturnValue(script)
}

describe('chunk load errors', () => {
  beforeEach(() => {
    sessionStorage.clear()
    reload.mockClear()
    vi.spyOn(window.location, 'reload').mockImplementation(reload)
    setBuild('index-a')
  })

  it('reloads once for a build, then again only after another build is served', async () => {
    const first = await loadModule()
    const error = failChunk()
    expect(first.shouldReloadForChunkError(error)).toBe(true)
    first.reloadForChunkError()
    first.reloadForChunkError()
    expect(reload).toHaveBeenCalledOnce()

    const sameBuild = await loadModule()
    const repeated = failChunk()
    expect(sameBuild.isChunkLoadError(repeated)).toBe(true)
    expect(sameBuild.shouldReloadForChunkError(repeated)).toBe(false)

    setBuild('index-b')
    expect(sameBuild.shouldReloadForChunkError(repeated)).toBe(true)
  })

  it('leaves other errors to the error page', async () => {
    const { shouldReloadForChunkError } = await loadModule()
    expect(shouldReloadForChunkError(new Error('Render failure'))).toBe(false)
  })

  it('shows the error page instead of reloading while offline', async () => {
    const { shouldReloadForChunkError } = await loadModule()
    const error = failChunk()
    expect(shouldReloadForChunkError(error)).toBe(true)
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    expect(shouldReloadForChunkError(error)).toBe(false)
  })
})
