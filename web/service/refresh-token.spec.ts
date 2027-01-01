import { ORPCError } from '@orpc/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { refreshAccessTokenOrReLogin } from './refresh-token'

beforeEach(() => {
  vi.useFakeTimers()
  localStorage.clear()
  sessionStorage.clear()
})

afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('token refresh HTTP failures', () => {
  it.each([400, 401, 503])(
    'rejects HTTP %s as ORPCError and releases the refresh lock',
    async (status) => {
      vi.spyOn(globalThis, 'fetch').mockResolvedValue(
        Response.json({ code: 'refresh_failed', message: 'Refresh failed' }, { status }),
      )
      const error = await refreshAccessTokenOrReLogin(1000).catch((error: unknown) => error)
      expect(error).toBeInstanceOf(ORPCError)
      expect(error).toMatchObject({ code: 'refresh_failed', message: 'Refresh failed', status })
      expect(localStorage.getItem('is_other_tab_refreshing')).toBeNull()
    },
  )

  it('resolves a successful refresh', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json({ result: 'success' }))
    await expect(refreshAccessTokenOrReLogin(1000)).resolves.toBeUndefined()
    expect(localStorage.getItem('is_other_tab_refreshing')).toBeNull()
  })

  it('shares one failed refresh across concurrent callers and releases the lock once', async () => {
    let release!: (response: Response) => void
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(
      () =>
        new Promise<Response>((resolve) => {
          release = resolve
        }),
    )

    const first = refreshAccessTokenOrReLogin(5000)
    const second = refreshAccessTokenOrReLogin(5000)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    release(Response.json({ code: 'refresh_failed', message: 'Refresh failed' }, { status: 500 }))

    const [firstError, secondError] = await Promise.all([
      first.catch((error: unknown) => error),
      second.catch((error: unknown) => error),
    ])
    expect(firstError).toBeInstanceOf(ORPCError)
    expect(secondError).toBe(firstError)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(localStorage.getItem('is_other_tab_refreshing')).toBeNull()
  })

  it('keeps the refresh lock when a caller times out before the refresh settles', async () => {
    let release!: (response: Response) => void
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      () =>
        new Promise<Response>((resolve) => {
          release = resolve
        }),
    )

    const refresh = refreshAccessTokenOrReLogin(1000).catch((error: unknown) => error)
    await vi.advanceTimersByTimeAsync(1000)
    expect(await refresh).toMatchObject({ message: 'request timeout' })
    expect(localStorage.getItem('is_other_tab_refreshing')).toBe('1')

    release(Response.json({ result: 'success' }))
    await vi.advanceTimersByTimeAsync(0)
    expect(localStorage.getItem('is_other_tab_refreshing')).toBeNull()
  })
})

describe('token refresh lock', () => {
  /** Starts a refresh that never finishes, as when its page is replaced, and returns its lock. */
  async function leaveLockBehind({ isPageClosed }: { isPageClosed: boolean }) {
    vi.resetModules()
    const previousDocument = await import('./refresh-token')
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise(() => {}))
    void previousDocument.refreshAccessTokenOrReLogin(100_000).catch(() => {})
    // Tabs running an earlier build look for exactly this value.
    expect(localStorage.getItem('is_other_tab_refreshing')).toBe('1')
    fetchMock.mockReset().mockResolvedValue(Response.json({ result: 'success' }))
    if (isPageClosed) window.dispatchEvent(new Event('pagehide'))
    vi.resetModules()
    return { nextDocument: await import('./refresh-token'), fetchMock }
  }

  it('does not wait for a lock left by the previous document of this tab', async () => {
    const { nextDocument, fetchMock } = await leaveLockBehind({ isPageClosed: true })

    await expect(nextDocument.refreshAccessTokenOrReLogin(100_000)).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  // A duplicated tab starts with a copy of the session storage of the tab that is refreshing.
  it('waits for a refresh in another tab instead of starting its own', async () => {
    const { nextDocument, fetchMock } = await leaveLockBehind({ isPageClosed: false })

    const refresh = nextDocument.refreshAccessTokenOrReLogin(100_000)
    await vi.advanceTimersByTimeAsync(3000)
    expect(fetchMock).not.toHaveBeenCalled()

    localStorage.removeItem('is_other_tab_refreshing')
    await vi.advanceTimersByTimeAsync(1000)
    await expect(refresh).resolves.toBeUndefined()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
