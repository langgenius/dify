import { render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider, useRouteError } from 'react-router'
import { trackChunkLoadErrors } from '../chunk-load-error'
import { useRouteErrorRecovery } from '../route-error'

const reload = vi.fn()
const fetchMock = vi.fn<typeof fetch>()

function Boundary() {
  const { isRecovering, retry } = useRouteErrorRecovery(useRouteError())
  if (isRecovering) return <p>Recovering</p>
  return (
    <button type="button" onClick={retry}>
      Retry
    </button>
  )
}

const documentOf = (build: string) =>
  `<!doctype html><html><head><script type="module" src="/assets/${build}.js"></script></head></html>`

function openBuild(build: string) {
  const entry = new DOMParser()
    .parseFromString(documentOf(build), 'text/html')
    .querySelector('script')
  vi.spyOn(document, 'querySelector').mockReturnValue(entry)
}

function openMissingRoute(isChunkError = true) {
  const error = new TypeError('Failed to fetch dynamically imported module')
  const router = createMemoryRouter(
    [
      {
        path: '/',
        ErrorBoundary: Boundary,
        lazy: async () => {
          if (isChunkError)
            window.dispatchEvent(Object.assign(new Event('vite:preloadError'), { payload: error }))
          throw error
        },
      },
    ],
    { initialEntries: ['/'] },
  )
  return render(<RouterProvider router={router} />)
}

describe('route error recovery', () => {
  beforeAll(trackChunkLoadErrors)

  beforeEach(() => {
    sessionStorage.clear()
    reload.mockReset()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    vi.spyOn(window.location, 'reload').mockImplementation(reload)
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('reloads when a chunk is missing because another build is served', async () => {
    openBuild('index-a')
    fetchMock.mockResolvedValue(new Response(documentOf('index-b')))
    openMissingRoute()

    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    expect(screen.getByText('Recovering')).toBeInTheDocument()
  })

  it.each([
    { name: 'the same build is served', respond: async () => new Response(documentOf('index-a')) },
    { name: 'a gateway error is served', respond: async () => new Response('Bad Gateway') },
    {
      name: 'the server is unreachable',
      respond: async () => {
        throw new TypeError('Failed to fetch')
      },
    },
  ])('keeps the page and offers a retry when $name', async ({ respond }) => {
    openBuild('index-a')
    fetchMock.mockImplementation(respond)
    openMissingRoute()

    const retry = await screen.findByRole('button', { name: 'Retry' })
    expect(reload).not.toHaveBeenCalled()

    retry.click()
    expect(reload).toHaveBeenCalledOnce()
  })

  it('leaves each build only once while replicas serve different builds', async () => {
    openBuild('index-a')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('index-b')))
    const first = openMissingRoute()
    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    first.unmount()

    openBuild('index-b')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('index-a')))
    const second = openMissingRoute()
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(2))
    second.unmount()

    openBuild('index-a')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('index-b')))
    openMissingRoute()
    await screen.findByRole('button', { name: 'Retry' })
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it('leaves other errors to the error page', async () => {
    openBuild('index-a')
    openMissingRoute(false)

    await screen.findByRole('button', { name: 'Retry' })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
