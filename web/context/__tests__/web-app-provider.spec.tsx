import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import AppAccessBoundary from '@/features/app-access-error/boundary'
import { captureAppAccessScope } from '@/features/app-access-error/state'
import enShare from '@/i18n/locales/en-US/share.json'
import { createConsoleQueryClient, seedSystemFeatures } from '@/test/console/query-data'
import WebAppStoreProvider from '../web-app-provider'

vi.unmock('react-i18next')
vi.mock('@/next/navigation', () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
}))

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState({}, '', '/')
  captureAppAccessScope()
})

// spec: webapp-auth-and-passport/returning-to-a-disabled-web-app
it.each(['focus', 'visibilitychange'])(
  'removes the chat on %s without sending a message',
  async (event) => {
    window.history.replaceState({}, '', '/chat/scout')
    vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['en-US'])
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({ accessMode: 'public' }))
      .mockResolvedValueOnce(
        Response.json(
          {
            code: 'webapp_disabled',
            message: 'App unavailable',
            status: 403,
          },
          { status: 403 },
        ),
      )
    const client = createConsoleQueryClient()
    seedSystemFeatures(client)
    render(
      <QueryClientProvider client={client}>
        <AppAccessBoundary>
          <WebAppStoreProvider>
            <input aria-label="Chat message" />
          </WebAppStoreProvider>
        </AppAccessBoundary>
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('textbox')).toBeEnabled()

    act(() => {
      window.dispatchEvent(new Event(event))
    })

    expect(
      await screen.findByRole('heading', { name: enShare['common.appUnavailable'] }),
    ).toBeVisible()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(fetch).toHaveBeenCalledTimes(2)
    for (const [request] of fetch.mock.calls) {
      const url = new URL(request instanceof Request ? request.url : String(request))
      expect(url.pathname).toMatch(/\/webapp\/access-mode$/)
      expect(url.searchParams.get('appCode')).toBe('scout')
    }
  },
)
