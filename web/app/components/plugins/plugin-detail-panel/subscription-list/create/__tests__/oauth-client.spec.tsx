import type { ParametersSchema } from '@/app/components/plugins/types'
import type {
  TriggerOAuthConfig,
  TriggerSubscriptionBuilder,
} from '@/app/components/workflow/block-selector/types'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { toast } from '@/app/notifications'
import { openOAuthPopup } from '@/hooks/use-oauth'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { OAuthClientSettingsDialogContent } from '../oauth-client'

const requests = vi.hoisted(() => ({
  config: vi.fn(),
  configure: vi.fn(),
  authorize: vi.fn(),
  verify: vi.fn(),
  remove: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const prefix = 'workspaces.current.triggerProvider.byProvider'
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      [`${prefix}.oauth.client.get`]: requests.config,
      [`${prefix}.oauth.client.post`]: requests.configure,
      [`${prefix}.oauth.client.delete`]: requests.remove,
      [`${prefix}.subscriptions.oauth.authorize.get`]: requests.authorize,
      [`${prefix}.subscriptions.builder.verifyAndUpdate.bySubscriptionBuilderId.post`]:
        requests.verify,
    }),
  }
})
vi.mock('@/hooks/use-oauth', () => ({ openOAuthPopup: vi.fn() }))
vi.mock('@/app/notifications', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const field = (name: string, label: string, type: FormTypeEnum): ParametersSchema => ({
  name,
  label: { 'en-US': label, en_US: label } as ParametersSchema['label'],
  type,
  required: true,
  multiple: false,
  description: {} as ParametersSchema['description'],
  auto_generate: null,
  template: null,
  scope: null,
  min: null,
  max: null,
  precision: null,
})
const config: TriggerOAuthConfig = {
  configured: true,
  custom_configured: true,
  custom_enabled: true,
  system_configured: false,
  redirect_uri: 'https://example.com/oauth/callback',
  params: { client_id: 'existing-id', client_secret: 'existing-secret' },
  oauth_client_schema: [
    field('client_id', 'Client ID', FormTypeEnum.textInput),
    field('client_secret', 'Client Secret', FormTypeEnum.secretInput),
  ],
}
const builder: TriggerSubscriptionBuilder = {
  id: 'builder-1',
  provider: 'provider-a',
  name: '',
  credential_type: TriggerCredentialType.Oauth2,
  credentials: {},
  endpoint: 'https://example.com/callback',
  parameters: {},
  properties: {},
  workflows_in_use: 0,
}
const renderModal = (oauthConfig: TriggerOAuthConfig | null = config) => {
  const onOpenChange = vi.fn()
  const showOAuthCreateModal = vi.fn()
  const handle = createDialogHandle()
  const queryClient = createConsoleQueryClient()
  if (oauthConfig) {
    queryClient.setQueryData(
      consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.get.queryKey({
        input: { params: { provider: 'provider-a' } },
      }),
      oauthConfig as never,
    )
  }
  const view = renderWithConsoleQuery(
    <Dialog handle={handle} defaultOpen onOpenChange={onOpenChange}>
      <OAuthClientSettingsDialogContent
        provider="provider-a"
        onClose={() => handle.close()}
        showOAuthCreateModal={showOAuthCreateModal}
      />
    </Dialog>,
    { queryClient },
  )
  return { ...view, queryClient, onOpenChange, showOAuthCreateModal }
}
beforeEach(() => {
  requests.configure.mockResolvedValue({})
  requests.authorize.mockResolvedValue({
    authorization_url: 'https://example.com/authorize',
    subscription_builder: builder,
  })
  requests.verify.mockResolvedValue({ verified: true })
  requests.remove.mockResolvedValue({})
})
afterEach(() => vi.useRealTimers())

it('validates custom client input and sends edited values while preserving unchanged secrets', async () => {
  const user = userEvent.setup()
  const { onOpenChange } = renderModal()
  const id = screen.getByRole('textbox', { name: /Client ID/ })
  expect(id).toHaveValue('existing-id')
  await user.clear(id)
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))
  expect(requests.configure).not.toHaveBeenCalled()
  await user.type(id, 'new-id')
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))
  await waitFor(() =>
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false, expect.anything()),
  )
  expect(requests.configure).toHaveBeenCalledExactlyOnceWith({
    params: { provider: 'provider-a' },
    body: { enabled: true, client_params: { client_id: 'new-id', client_secret: '[__HIDDEN__]' } },
  })
  expect(requests.authorize).not.toHaveBeenCalled()
})

it('uses the system client when selected and opens the authorization popup after saving', async () => {
  const user = userEvent.setup()
  const { onOpenChange, showOAuthCreateModal } = renderModal({ ...config, system_configured: true })
  expect(screen.queryByRole('textbox', { name: /Client ID/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() =>
    expect(openOAuthPopup).toHaveBeenCalledWith(
      'https://example.com/authorize',
      expect.any(Function),
    ),
  )
  expect(requests.configure).toHaveBeenCalledWith({
    params: { provider: 'provider-a' },
    body: { enabled: false },
  })
  // This callback is the external OAuth window/message boundary, not a mutation callback.
  act(() => vi.mocked(openOAuthPopup).mock.calls[0]![1]({ type: 'oauth_callback', success: true }))
  expect(onOpenChange).toHaveBeenCalledWith(false, expect.anything())
  expect(showOAuthCreateModal).toHaveBeenCalledWith(builder)
})

it('shows authorization failure and allows retry without closing the settings', async () => {
  const user = userEvent.setup()
  requests.authorize.mockRejectedValueOnce(new Error('Authorization failed'))
  const { onOpenChange } = renderModal()
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Authorization failed'))
  expect(onOpenChange).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() => expect(openOAuthPopup).toHaveBeenCalledOnce())
})

it('reports removal errors and closes only when the retry succeeds', async () => {
  const user = userEvent.setup()
  requests.remove.mockRejectedValueOnce(new Error('Removal denied'))
  const { onOpenChange } = renderModal()
  await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Removal denied'))
  expect(onOpenChange).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
  await waitFor(() =>
    expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false, expect.anything()),
  )
  expect(requests.remove).toHaveBeenLastCalledWith({ params: { provider: 'provider-a' } })
})

it('continues authorization polling after errors and stops when verification succeeds', async () => {
  const user = userEvent.setup()
  // Only the polling interval is virtual; React Query and DOM scheduling stay real.
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  requests.verify
    .mockRejectedValueOnce(new Error('Not ready'))
    .mockResolvedValueOnce({ verified: false })
    .mockResolvedValueOnce({ verified: true })
  const { unmount } = renderModal()
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() => expect(openOAuthPopup).toHaveBeenCalledOnce())
  for (let i = 1; i <= 3; i++) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000)
    })
    await waitFor(() => expect(requests.verify).toHaveBeenCalledTimes(i))
  }
  expect(
    await screen.findByRole('button', {
      name: 'pluginTrigger.modal.oauth.authorization.waitingJump',
    }),
  ).toBeInTheDocument()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(6000)
  })
  expect(requests.verify).toHaveBeenCalledTimes(3)
  unmount()
})

it('copies the redirect URI and shows copied feedback on the button', async () => {
  const user = userEvent.setup()
  renderModal()
  await user.click(screen.getByRole('button', { name: 'common.operation.copy' }))
  expect(await navigator.clipboard.readText()).toBe('https://example.com/oauth/callback')
  expect(await screen.findByRole('button', { name: 'common.operation.copied' })).toBeInTheDocument()
  expect(toast.success).not.toHaveBeenCalledWith('common.actionMsg.copySuccessfully')
})

it('offers a retry instead of empty settings when the configuration cannot be loaded', async () => {
  const user = userEvent.setup()
  requests.config.mockRejectedValueOnce(new Error('unavailable')).mockResolvedValueOnce(config)
  renderModal(null)
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByRole('button', { name: 'plugin.auth.saveOnly' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(await screen.findByRole('textbox', { name: /Client ID/ })).toHaveValue('existing-id')
})

const saveClient = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))

it('keeps the saved secret when its mask changes on the server while the settings are open', async () => {
  const user = userEvent.setup()
  const { queryClient } = renderModal()
  const id = screen.getByRole('textbox', { name: /Client ID/ })
  await user.clear(id)
  await user.type(id, 'new-id')
  act(() => {
    queryClient.setQueryData(
      consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.get.queryKey({
        input: { params: { provider: 'provider-a' } },
      }),
      { ...config, params: { client_id: 'other-id', client_secret: 'rotated-secret' } } as never,
    )
  })
  await saveClient(user)
  await waitFor(() =>
    expect(requests.configure).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'provider-a' },
      body: {
        enabled: true,
        client_params: { client_id: 'new-id', client_secret: '[__HIDDEN__]' },
      },
    }),
  )
})

it('restores every saved secret and never asks to restore one that was not saved', async () => {
  const user = userEvent.setup()
  renderModal({
    ...config,
    params: { client_id: 'existing-id', client_secret: '', signing_key: 'si****ey' } as never,
    oauth_client_schema: [
      field('client_id', 'Client ID', FormTypeEnum.textInput),
      { ...field('client_secret', 'Client Secret', FormTypeEnum.secretInput), required: false },
      field('signing_key', 'Signing key', FormTypeEnum.secretInput),
    ],
  })
  await saveClient(user)
  await waitFor(() =>
    expect(requests.configure).toHaveBeenCalledExactlyOnceWith({
      params: { provider: 'provider-a' },
      body: {
        enabled: true,
        client_params: {
          client_id: 'existing-id',
          client_secret: '',
          signing_key: '[__HIDDEN__]',
        },
      },
    }),
  )
})
