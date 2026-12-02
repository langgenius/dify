// @vitest-environment node

import { QueryClient } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

const mocks = vi.hoisted(() => ({
  connection: vi.fn(async () => undefined),
  getQueryClient: vi.fn(),
  getSystemFeatures: vi.fn(),
}))

vi.mock('server-only', () => ({}))

vi.mock('@/app/get-query-client', () => ({
  getQueryClient: mocks.getQueryClient,
}))

vi.mock('@/next/server', () => ({
  connection: mocks.connection,
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'systemFeatures.get': () => mocks.getSystemFeatures(),
    }),
  }
})

describe('System Features server requests', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.resetModules()
    mocks.getQueryClient.mockReturnValue(
      new QueryClient({ defaultOptions: { queries: { retry: false } } }),
    )
    mocks.connection.mockResolvedValue(undefined)
    mocks.getSystemFeatures.mockResolvedValue({ deployment_edition: 'CLOUD' })
  })

  it('reuses a successful optional lookup from the request query client', async () => {
    const { dehydrateSystemFeatures, getOptionalSystemFeatures } = await import('../server')

    await expect(getOptionalSystemFeatures()).resolves.toEqual({ deployment_edition: 'CLOUD' })
    await expect(getOptionalSystemFeatures()).resolves.toEqual({ deployment_edition: 'CLOUD' })

    expect(mocks.getSystemFeatures).toHaveBeenCalledOnce()
    expect(dehydrateSystemFeatures().queries).toEqual([
      expect.objectContaining({
        queryKey: consoleQuery.systemFeatures.get.queryKey(),
        state: expect.objectContaining({
          data: { deployment_edition: 'CLOUD' },
          status: 'success',
        }),
      }),
    ])
  })

  it('keeps optional failures soft for the rest of the request without poisoning subsequent requests', async () => {
    mocks.getSystemFeatures.mockRejectedValueOnce(new Error('System Features unavailable'))
    const { getOptionalSystemFeatures } = await import('../server')

    await expect(getOptionalSystemFeatures()).resolves.toBeUndefined()
    await expect(getOptionalSystemFeatures()).resolves.toBeUndefined()

    expect(mocks.getSystemFeatures).toHaveBeenCalledOnce()
  })

  it('reuses a resolved snapshot across requests within TTL and refreshes after expiration', async () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(new Date('2026-12-02T00:00:00Z'))
      const { dehydrateSystemFeatures, getOptionalSystemFeatures } = await import('../server')

      await expect(getOptionalSystemFeatures()).resolves.toEqual({ deployment_edition: 'CLOUD' })
      expect(mocks.getSystemFeatures).toHaveBeenCalledTimes(1)

      // Simulate a new request with a fresh QueryClient within the 30s TTL.
      mocks.getQueryClient.mockReturnValue(
        new QueryClient({ defaultOptions: { queries: { retry: false } } }),
      )
      vi.advanceTimersByTime(15_000)
      await expect(getOptionalSystemFeatures()).resolves.toEqual({ deployment_edition: 'CLOUD' })
      expect(mocks.getSystemFeatures).toHaveBeenCalledTimes(1)
      expect(dehydrateSystemFeatures().queries).toEqual([
        expect.objectContaining({
          queryKey: consoleQuery.systemFeatures.get.queryKey(),
          state: expect.objectContaining({
            data: { deployment_edition: 'CLOUD' },
            status: 'success',
          }),
        }),
      ])

      // Advance past TTL and verify the next request fetches fresh data.
      mocks.getSystemFeatures.mockResolvedValueOnce({ deployment_edition: 'SELF_HOSTED' })
      mocks.getQueryClient.mockReturnValue(
        new QueryClient({ defaultOptions: { queries: { retry: false } } }),
      )
      vi.advanceTimersByTime(16_000)
      await expect(getOptionalSystemFeatures()).resolves.toEqual({
        deployment_edition: 'SELF_HOSTED',
      })
      expect(mocks.getSystemFeatures).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })
})
