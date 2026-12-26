import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import {
  createBrowserRouter,
  createMemoryRouter,
  RouterProvider,
  useRouteError,
} from 'react-router'
import { trackChunkLoadErrors } from '../chunk-load-error'
import { useRouteErrorRecovery } from '../routes/error-recovery'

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
  `<!doctype html><html><head><meta name="dify-build" content="${build}"></head></html>`

function openBuild(build: string) {
  document.head.querySelector('meta[name="dify-build"]')?.remove()
  document.head.insertAdjacentHTML('beforeend', `<meta name="dify-build" content="${build}">`)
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
    openBuild('build-a')
    fetchMock.mockResolvedValue(new Response(documentOf('build-b')))
    openMissingRoute()

    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    expect(screen.getByText('Recovering')).toBeInTheDocument()
  })

  it.each([
    { name: 'the same build is served', respond: async () => new Response(documentOf('build-a')) },
    { name: 'a gateway error is served', respond: async () => new Response('Bad Gateway') },
    {
      name: 'the server is unreachable',
      respond: async () => {
        throw new TypeError('Failed to fetch')
      },
    },
  ])('keeps the page and offers a retry when $name', async ({ respond }) => {
    openBuild('build-a')
    fetchMock.mockImplementation(respond)
    openMissingRoute()

    const retry = await screen.findByRole('button', { name: 'Retry' })
    expect(reload).not.toHaveBeenCalled()

    retry.click()
    expect(reload).toHaveBeenCalledOnce()
  })

  it('leaves each build only once while replicas serve different builds', async () => {
    openBuild('build-a')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('build-b')))
    const first = openMissingRoute()
    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    first.unmount()

    openBuild('build-b')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('build-a')))
    const second = openMissingRoute()
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(2))
    second.unmount()

    openBuild('build-a')
    fetchMock.mockResolvedValueOnce(new Response(documentOf('build-b')))
    openMissingRoute()
    await screen.findByRole('button', { name: 'Retry' })
    expect(reload).toHaveBeenCalledTimes(2)
  })

  it('leaves other errors to the error page', async () => {
    openBuild('build-a')
    openMissingRoute(false)

    await screen.findByRole('button', { name: 'Retry' })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('retries with the query the page changed without the router', async () => {
    window.history.replaceState(null, '', '/list?status=all')
    const loadList = vi.fn(() => 'List')
    function List() {
      const [isFiltered, setIsFiltered] = useState(false)
      return (
        <button type="button" onClick={() => setIsFiltered(true)}>
          {loadList()} {isFiltered && 'filtered'}
        </button>
      )
    }
    const router = createBrowserRouter([
      { path: '/list', element: <List />, ErrorBoundary: Boundary },
    ])
    render(<RouterProvider router={router} />)
    const list = await screen.findByRole('button', { name: 'List' })

    window.history.replaceState(window.history.state, '', '/list?status=failed')
    loadList.mockImplementation(() => {
      throw new Error('boom')
    })
    fireEvent.click(list)
    const retry = await screen.findByRole('button', { name: 'Retry' })
    loadList.mockReturnValue('List')
    fireEvent.click(retry)

    expect(await screen.findByRole('button', { name: 'List' })).toBeInTheDocument()
    expect(window.location.search).toBe('?status=failed')
    router.dispose()
    window.history.replaceState(null, '', '/')
  })
})
