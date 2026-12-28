import type { ReactElement } from 'react'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import {
  createTriggerOAuthConfigResponseFixture,
  createTriggerProviderResponseFixture,
} from '@/test/console/trigger-plugins'
import { createTriggerPlugin } from '../../__tests__/trigger-plugin-fixture'
import { CreateSubscriptionButton } from '../index'
import { CreateButtonType } from '../types'

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
}))

vi.mock('@/app/notifications', () => ({
  toast: toastMocks,
}))

const plugin = createTriggerPlugin({ provider: 'test-provider' })
const mockSubscriptions: TriggerSubscription[] = []
let mockProviderInfo: ReturnType<typeof createTriggerProviderResponseFixture> | undefined
let mockOAuthConfig: ReturnType<typeof createTriggerOAuthConfigResponseFixture> | undefined
const {
  mockInitiateOAuth,
  mockCreateBuilder,
  mockBuildSubscription,
  mockGetOAuthConfig,
  mockGetProviderInfo,
  mockConfigureOAuth,
} = vi.hoisted(() => ({
  mockGetOAuthConfig: vi.fn(),
  mockGetProviderInfo: vi.fn(),
  mockConfigureOAuth: vi.fn(),
  mockInitiateOAuth: vi.fn(),
  mockCreateBuilder: vi.fn(),
  mockBuildSubscription: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.triggerProvider.byProvider.subscriptions.list.get': async () =>
        mockSubscriptions,
      'workspaces.current.triggerProvider.byProvider.info.get': mockGetProviderInfo,
      'workspaces.current.triggerProvider.byProvider.oauth.client.get': mockGetOAuthConfig,
      'workspaces.current.triggerProvider.byProvider.oauth.client.post': mockConfigureOAuth,
      'workspaces.current.triggerProvider.byProvider.subscriptions.builder.logs.bySubscriptionBuilderId.get':
        async () => ({ logs: [] }),
      'workspaces.current.triggerProvider.byProvider.subscriptions.oauth.authorize.get':
        mockInitiateOAuth,
      'workspaces.current.triggerProvider.byProvider.subscriptions.builder.create.post':
        mockCreateBuilder,
      'workspaces.current.triggerProvider.byProvider.subscriptions.builder.build.bySubscriptionBuilderId.post':
        mockBuildSubscription,
    }),
  }
})

const mockOpenOAuthPopup = vi.fn()
vi.mock('@/hooks/use-oauth', () => ({
  openOAuthPopup: (...args: unknown[]) => mockOpenOAuthPopup(...args),
}))

const providerInfo = (supported_creation_methods: SupportedCreationMethods[]) =>
  createTriggerProviderResponseFixture({
    name: 'test-provider',
    supported_creation_methods,
  })

const oauthConfig = (configured: boolean) => createTriggerOAuthConfigResponseFixture({ configured })

const render = (ui: ReactElement) => {
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  const input = { params: { provider: 'test-provider' } }
  queryClient.setQueryData(
    consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.list.get.queryKey({
      input,
    }),
    mockSubscriptions,
  )
  if (mockProviderInfo) {
    queryClient.setQueryData(
      consoleQuery.workspaces.current.triggerProvider.byProvider.info.get.queryKey({ input }),
      mockProviderInfo,
    )
  }
  if (mockOAuthConfig) {
    queryClient.setQueryData(
      consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.get.queryKey({
        input,
      }),
      mockOAuthConfig,
    )
  }
  return renderWithConsoleQuery(ui, { queryClient })
}

describe('CreateSubscriptionButton', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockSubscriptions.splice(0)
    mockProviderInfo = providerInfo([SupportedCreationMethods.MANUAL])
    mockOAuthConfig = undefined
    mockGetProviderInfo.mockReset().mockImplementation(async () => mockProviderInfo)
    mockGetOAuthConfig.mockImplementation(async () => mockOAuthConfig)
    mockConfigureOAuth.mockResolvedValue({})
    mockCreateBuilder.mockResolvedValue({
      subscription_builder: {
        id: 'new-builder',
        provider: 'test-provider',
        name: '',
        credentials: {},
        parameters: {},
        properties: {},
        endpoint: 'https://example.com/callback',
        workflows_in_use: 0,
      },
    })
    mockBuildSubscription.mockResolvedValue({})
  })

  it('does not render without a supported creation method', () => {
    mockProviderInfo = providerInfo([])

    const { container } = render(<CreateSubscriptionButton plugin={plugin} />)

    expect(container).toBeEmptyDOMElement()
  })

  it('opens the create modal directly for a single manual method', async () => {
    const user = userEvent.setup()
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.createButton\.manual/ }))

    const dialog = await screen.findByRole('dialog', { name: 'pluginTrigger.modal.manual.title' })
    await waitFor(() =>
      expect(mockCreateBuilder).toHaveBeenCalledWith({
        params: { provider: 'test-provider' },
        body: { credential_type: 'unauthorized' },
      }),
    )
    expect(
      within(dialog).getByRole('textbox', { name: /subscriptionName.label/ }),
    ).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('uses a popover to choose among multiple methods', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([
      SupportedCreationMethods.MANUAL,
      SupportedCreationMethods.APIKEY,
    ])
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.empty\.button/ }))
    const popover = await screen.findByRole('dialog', { name: /subscription\.empty\.button/ })
    await user.click(
      within(popover).getByRole('button', {
        name: /subscription\.addType\.options\.apikey\.title/,
      }),
    )

    const dialog = await screen.findByRole('dialog', { name: 'pluginTrigger.modal.apiKey.title' })
    expect(
      within(dialog).getByRole('button', { name: 'pluginTrigger.modal.common.verify' }),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(mockCreateBuilder).toHaveBeenCalledWith({
        params: { provider: 'test-provider' },
        body: { credential_type: 'api-key' },
      }),
    )
  })

  it('opens OAuth settings when OAuth is not configured', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([SupportedCreationMethods.OAUTH])
    mockOAuthConfig = oauthConfig(false)
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.createButton\.oauth/ }))
    const popover = await screen.findByRole('dialog', {
      name: /subscription\.createButton\.oauth/,
    })
    await user.click(
      within(popover).getByRole('button', {
        name: /subscription\.addType\.options\.oauth\.title/,
      }),
    )

    expect(
      await screen.findByRole('dialog', { name: 'pluginTrigger.modal.oauth.title' }),
    ).toBeInTheDocument()
  })

  it('refreshes the OAuth configuration after settings are saved', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([SupportedCreationMethods.OAUTH])
    mockOAuthConfig = oauthConfig(false)
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.createButton\.oauth/ }))
    const popover = await screen.findByRole('dialog', {
      name: /subscription\.createButton\.oauth/,
    })
    await user.click(
      within(popover).getByLabelText(
        'pluginTrigger.subscription.addType.options.oauth.clientSettings',
      ),
    )
    const settings = await screen.findByRole('dialog', { name: 'pluginTrigger.modal.oauth.title' })
    await waitFor(() => expect(popover).not.toBeInTheDocument())
    expect(mockGetOAuthConfig).not.toHaveBeenCalled()
    await user.click(within(settings).getByRole('button', { name: 'plugin.auth.saveOnly' }))

    await waitFor(() => expect(settings).not.toBeInTheDocument())
    await waitFor(() => expect(mockGetOAuthConfig).toHaveBeenCalledTimes(1))
  })

  it.each([CreateButtonType.FULL_BUTTON, CreateButtonType.ICON_BUTTON])(
    'offers a retry in place of the %s when the provider cannot be loaded',
    async (buttonType) => {
      const user = userEvent.setup()
      const info = mockProviderInfo
      mockProviderInfo = undefined
      mockGetProviderInfo.mockRejectedValueOnce(new Error('unavailable')).mockResolvedValue(info)
      render(<CreateSubscriptionButton plugin={plugin} buttonType={buttonType} />)

      expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
      await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

      expect(
        await screen.findByRole('button', { name: /subscription\.createButton\.manual/ }),
      ).toBeInTheDocument()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    },
  )

  it('continues configured OAuth into the create modal', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([SupportedCreationMethods.OAUTH])
    mockOAuthConfig = oauthConfig(true)
    mockInitiateOAuth.mockResolvedValueOnce({
      authorization_url: 'https://example.com/oauth',
      subscription_builder: {
        id: 'builder-1',
        provider: 'test-provider',
        name: '',
        credential_type: 'oauth2',
        credentials: {},
        endpoint: 'https://example.com/callback',
        parameters: {},
        properties: {},
      },
    })
    mockOpenOAuthPopup.mockImplementationOnce((_url: string, callback: (data: unknown) => void) =>
      callback({ success: true }),
    )
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.createButton\.oauth/ }))
    const popover = await screen.findByRole('dialog', {
      name: /subscription\.createButton\.oauth/,
    })
    await user.click(
      within(popover).getByRole('button', {
        name: /subscription\.addType\.options\.oauth\.title/,
      }),
    )

    const dialog = await screen.findByRole('dialog', { name: 'pluginTrigger.modal.oauth.title' })
    await user.type(
      within(dialog).getByRole('textbox', { name: /subscriptionName.label/ }),
      'OAuth updates',
    )
    await user.click(
      within(dialog).getByRole('button', { name: 'pluginTrigger.modal.common.create' }),
    )
    await waitFor(() =>
      expect(mockBuildSubscription).toHaveBeenCalledWith({
        params: { provider: 'test-provider', subscription_builder_id: 'builder-1' },
        body: { name: 'OAuth updates' },
      }),
    )
    expect(toastMocks.success).toHaveBeenCalledTimes(1)
  })

  it.each([
    [
      'the translated reason',
      createHttpError(new Response(null, { status: 400 }), {
        code: 'paid_plan_required',
        message: 'Server says why',
      }),
      'requestErrors.code.paid_plan_required',
    ],
    ['the network reason', new TypeError('Failed to fetch'), 'requestErrors.generic.network'],
  ])('reports %s when OAuth cannot start', async (_case, error, message) => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([SupportedCreationMethods.OAUTH])
    mockOAuthConfig = oauthConfig(true)
    mockInitiateOAuth.mockRejectedValueOnce(error)
    render(<CreateSubscriptionButton plugin={plugin} />)

    await user.click(screen.getByRole('button', { name: /subscription\.createButton\.oauth/ }))
    const popover = await screen.findByRole('dialog', {
      name: /subscription\.createButton\.oauth/,
    })
    await user.click(
      within(popover).getByRole('button', {
        name: /subscription\.addType\.options\.oauth\.title/,
      }),
    )

    await waitFor(() => expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith(message))
    expect(mockOpenOAuthPopup).not.toHaveBeenCalled()
  })

  it('does not create more than ten subscriptions', async () => {
    const user = userEvent.setup()

    mockSubscriptions.push(
      ...Array.from({ length: 10 }, (_, index) => ({ id: `${index}` }) as TriggerSubscription),
    )
    render(<CreateSubscriptionButton plugin={plugin} buttonType={CreateButtonType.ICON_BUTTON} />)

    const createButton = screen.getByLabelText(/subscription\.createButton\.manual/)
    await user.click(createButton)
    createButton.focus()

    expect(createButton).toHaveAttribute('aria-disabled', 'true')
    expect(createButton).toHaveFocus()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('keeps the icon popover trigger disabled, focusable, and closed at the subscription limit', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([
      SupportedCreationMethods.MANUAL,
      SupportedCreationMethods.APIKEY,
    ])
    mockSubscriptions.push(
      ...Array.from({ length: 10 }, (_, index) => ({ id: `${index}` }) as TriggerSubscription),
    )
    render(<CreateSubscriptionButton plugin={plugin} buttonType={CreateButtonType.ICON_BUTTON} />)

    const createButton = screen.getByLabelText(/subscription\.empty\.button/)
    await user.click(createButton)
    createButton.focus()

    expect(createButton).toHaveAttribute('aria-disabled', 'true')
    expect(createButton).toHaveFocus()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('exposes the OAuth client settings control as a sibling native button reachable by keyboard', async () => {
    const user = userEvent.setup()
    mockProviderInfo = providerInfo([SupportedCreationMethods.OAUTH])
    mockOAuthConfig = oauthConfig(false)
    render(<CreateSubscriptionButton plugin={plugin} />)

    const createButton = screen.getByRole('button', {
      name: /subscription\.createButton\.oauth/,
    })
    const clientSettingsButton = screen.getByRole('button', {
      name: 'pluginTrigger.subscription.addType.options.oauth.clientSettings',
    })

    expect(createButton.contains(clientSettingsButton)).toBe(false)
    expect(clientSettingsButton.parentElement?.closest('button')).toBeNull()

    while (document.activeElement !== clientSettingsButton) {
      const previous = document.activeElement
      await user.tab()
      expect(document.activeElement).not.toBe(previous)
    }

    expect(clientSettingsButton).toHaveFocus()
    await user.keyboard('{Enter}')

    expect(
      await screen.findByRole('dialog', { name: 'pluginTrigger.modal.oauth.title' }),
    ).toBeInTheDocument()
  })
})
