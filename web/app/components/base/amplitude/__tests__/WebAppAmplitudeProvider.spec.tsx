import { render } from '@testing-library/react'
import { trackWebAppEvent } from '../web-app-event'
import { WebAppAmplitudeProvider } from '../WebAppAmplitudeProvider'

const { mockClient, mockConsent } = vi.hoisted(() => ({
  mockClient: {
    sendEvent: vi.fn(),
    setOptOut: vi.fn(),
    getProfile: vi.fn(),
    isCurrentSession: vi.fn(),
  },
  mockConsent: {
    value: 'unknown',
  },
}))

vi.mock('@/app/components/base/analytics-consent/consent-store', () => ({
  useAnalyticsConsent: () => mockConsent.value,
}))

vi.mock('../web-app-client', () => ({
  sendWebAppAmplitudeEvent: (...args: unknown[]) => mockClient.sendEvent(...args),
  setWebAppAmplitudeOptOut: (optOut: boolean) => mockClient.setOptOut(optOut),
}))

vi.mock('@/app/get-query-client', () => ({
  getQueryClient: () => ({ query: mockClient.getProfile }),
}))

vi.mock('@/service/webapp-auth', () => ({
  captureWebAppAuthSession: () => mockClient.isCurrentSession,
  getWebAppAuthSessionSnapshot: () => 1,
}))

describe('WebAppAmplitudeProvider', () => {
  beforeEach(() => {
    mockConsent.value = 'unknown'
    mockClient.getProfile.mockResolvedValue({ id: 'account-id' })
    mockClient.isCurrentSession.mockReturnValue(true)
  })

  it('registers explicit tracking only while analytics consent is granted', () => {
    const { rerender } = render(<WebAppAmplitudeProvider />)

    trackWebAppEvent('webapp_run', { app_mode: 'agent-v2' })
    expect(mockClient.sendEvent).not.toHaveBeenCalled()

    mockConsent.value = 'granted'
    rerender(<WebAppAmplitudeProvider />)

    trackWebAppEvent('webapp_run', { app_mode: 'agent-v2' })

    expect(mockClient.setOptOut).toHaveBeenLastCalledWith(false)
    expect(mockClient.sendEvent).toHaveBeenCalledWith('webapp_run', {
      app_mode: 'agent-v2',
    })

    mockConsent.value = 'denied'
    rerender(<WebAppAmplitudeProvider />)
    mockClient.sendEvent.mockClear()
    trackWebAppEvent('webapp_run', { app_mode: 'chatflow' })

    expect(mockClient.setOptOut).toHaveBeenLastCalledWith(true)
    expect(mockClient.sendEvent).not.toHaveBeenCalled()
  })

  it('unregisters tracking and opts out when the WebApp layout unmounts', () => {
    mockConsent.value = 'granted'
    const { unmount } = render(<WebAppAmplitudeProvider />)

    unmount()
    mockClient.sendEvent.mockClear()
    trackWebAppEvent('webapp_run', { app_mode: 'workflow' })

    expect(mockClient.setOptOut).toHaveBeenLastCalledWith(true)
    expect(mockClient.sendEvent).not.toHaveBeenCalled()
  })

  it('sends a consented End User event with the current account ID', async () => {
    mockConsent.value = 'granted'
    render(<WebAppAmplitudeProvider />)

    const properties = { entry_point: 'personal_apps', has_workspace: false } as const
    trackWebAppEvent('end_user_to_builder_cta', properties)

    await vi.waitFor(() =>
      expect(mockClient.sendEvent).toHaveBeenCalledExactlyOnceWith(
        'end_user_to_builder_cta',
        properties,
        'account-id',
      ),
    )
  })

  it('drops an event if the account session changes during profile resolution', async () => {
    mockConsent.value = 'granted'
    render(<WebAppAmplitudeProvider />)

    trackWebAppEvent('end_user_auth_preflight', {
      action: 'shown',
      app_id: 'app-id',
      app_mode: 'workflow',
    })
    mockClient.isCurrentSession.mockReturnValue(false)

    await vi.waitFor(() => expect(mockClient.isCurrentSession).toHaveBeenCalledOnce())
    expect(mockClient.sendEvent).not.toHaveBeenCalled()
  })
})
