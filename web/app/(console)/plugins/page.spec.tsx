import { waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { MARKETPLACE_API_PREFIX } from '@/features/marketplace/api'
import { renderRoutePage } from '@/test/route-page'
import PluginList from './page'

const mocks = vi.hoisted(() => ({
  fetch: vi.fn(),
}))

vi.mock('@/service/client-error', () => ({
  reportClientError: vi.fn(),
}))

const visit = (packageIds: string) =>
  renderRoutePage(PluginList, {
    path: '/plugins',
    url: `/plugins?${new URLSearchParams({ 'package-ids': packageIds })}`,
  })

describe('PluginList', () => {
  beforeEach(() => {
    mocks.fetch.mockReset()
    vi.stubGlobal('fetch', mocks.fetch)
  })

  afterEach(() => vi.unstubAllGlobals())

  it('redirects a package install link to its category integration', async () => {
    mocks.fetch.mockResolvedValue(
      Response.json({
        data: {
          plugin: {
            category: 'tool',
          },
          version: {
            version: '1.0.0',
          },
        },
      }),
    )
    const route = visit('["langgenius/example-tool"]')

    await waitFor(() =>
      expect(route.url()).toBe(
        '/integrations/tools/built-in?package-ids=%5B%22langgenius%2Fexample-tool%22%5D',
      ),
    )
    expect(mocks.fetch).toHaveBeenCalledOnce()
    const [request, init] = mocks.fetch.mock.calls[0]! as [Request, RequestInit]
    expect(request.url).toBe(`${MARKETPLACE_API_PREFIX}/plugins/langgenius/example-tool`)
    expect(init.cache).toBe('no-store')
  })

  it('resolves a full package identifier through the identifier endpoint', async () => {
    const packageId = 'langgenius/example-tool:1.0.0@checksum'
    mocks.fetch.mockResolvedValue(
      Response.json({
        data: {
          plugin: {
            category: 'tool',
          },
          version: {
            version: '1.0.0',
          },
        },
      }),
    )
    const route = visit(JSON.stringify([packageId]))

    await waitFor(() => expect(mocks.fetch).toHaveBeenCalledOnce())
    expect(mocks.fetch).toHaveBeenCalledOnce()
    const [request, init] = mocks.fetch.mock.calls[0]! as [Request, RequestInit]
    expect(request.url).toBe(
      `${MARKETPLACE_API_PREFIX}/plugins/identifier?unique_identifier=${encodeURIComponent(packageId)}`,
    )
    expect(init.cache).toBe('no-store')
    await waitFor(() =>
      expect(route.url()).toBe(
        `/integrations/tools/built-in?package-ids=${encodeURIComponent(JSON.stringify([packageId]))}`,
      ),
    )
  })

  it('redirects to integrations when category resolution fails', async () => {
    mocks.fetch.mockResolvedValue(new Response(null, { status: 500 }))
    const route = visit('["langgenius/example-tool"]')

    await waitFor(() => expect(route.url()).toBe('/integrations'))
  })

  it('redirects to integrations when category resolution request rejects', async () => {
    mocks.fetch.mockRejectedValue(new Error('Marketplace unavailable'))
    const route = visit('["langgenius/example-tool"]')

    await waitFor(() => expect(route.url()).toBe('/integrations'))
  })
})
