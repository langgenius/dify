import { screen, waitFor } from '@testing-library/react'
import { renderRoutePage } from '@/test/route-page'
import IntegrationsRoutePage from '../page'

const mocks = vi.hoisted(() => ({ getFeatures: vi.fn() }))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, { 'features.get': mocks.getFeatures }),
  }
})

const visit = (slug: string) =>
  renderRoutePage(IntegrationsRoutePage, {
    path: '/integrations/*',
    url: `/integrations/${slug}`,
  })

describe('integrations route segment', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('serves the malware scanners section when the workspace has the feature on', async () => {
    mocks.getFeatures.mockResolvedValue({ enable_file_scan: true })
    const route = visit('file-scan')

    await waitFor(() => expect(mocks.getFeatures).toHaveBeenCalledOnce())
    expect(route.url()).toBe('/integrations/file-scan')
  })

  it('sends the malware scanners section to model providers when the feature is off', async () => {
    mocks.getFeatures.mockResolvedValue({ enable_file_scan: false })
    const route = visit('file-scan')

    await waitFor(() => expect(route.url()).toBe('/integrations/model-provider'))
  })

  it('does not read the workspace features for any other section', () => {
    expect(visit('custom-endpoint').url()).toBe('/integrations/custom-endpoint')
    expect(mocks.getFeatures).not.toHaveBeenCalled()
  })

  it('rejects an unknown section', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      visit('missing')
      expect(await screen.findByRole('alert')).toBeInTheDocument()
    } finally {
      consoleError.mockRestore()
    }
  })
})
