import type { ComponentProps } from 'react'
import type { FormSchema } from '@/app/components/base/form/types'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { AuthCategory } from '../../types'
import { OAuthClientSettingsDialogContent } from '../oauth-client-settings'

const commands = vi.hoisted(() => ({ save: vi.fn(), remove: vi.fn() }))
vi.mock('../../hooks/use-credential', () => ({
  useSetPluginOAuthCustomClientHook: () => ({ mutateAsync: commands.save }),
  useDeletePluginOAuthCustomClientHook: () => ({ mutateAsync: commands.remove }),
}))
vi.mock('@/app/notifications', () => ({ toast: { success: vi.fn() } }))
function OAuthClientSettings({
  onClose,
  ...props
}: Omit<ComponentProps<typeof OAuthClientSettingsDialogContent>, 'onClose'> & {
  onClose?: () => void
}) {
  return (
    <Dialog defaultOpen>
      <OAuthClientSettingsDialogContent onClose={() => onClose?.()} {...props} />
    </Dialog>
  )
}
const payload = { category: AuthCategory.tool, provider: 'test-provider' }
const schemas: FormSchema[] = [
  {
    name: '__oauth_client__',
    label: 'Client type',
    type: FormTypeEnum.textInput,
    default: 'custom',
    required: true,
  },
  { name: 'client_id', label: 'Client ID', type: FormTypeEnum.textInput, required: true },
]
beforeEach(() => {
  commands.save.mockResolvedValue({})
  commands.remove.mockResolvedValue({})
})

it('validates client fields and requests authorization only after a successful save', async () => {
  const user = userEvent.setup()
  const authorize = vi.fn()
  const onClose = vi.fn()
  render(
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={schemas}
      onRequestAuthorization={authorize}
      onClose={onClose}
    />,
  )
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  expect(commands.save).not.toHaveBeenCalled()
  await user.type(screen.getByRole('textbox', { name: /Client ID/ }), 'new-client')
  commands.save.mockRejectedValueOnce(new Error('Save failed'))
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() => expect(commands.save).toHaveBeenCalledOnce())
  expect(authorize).not.toHaveBeenCalled()
  expect(onClose).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveAndAuth' }))
  await waitFor(() => expect(authorize).toHaveBeenCalledOnce())
  expect(commands.save).toHaveBeenLastCalledWith({
    client_params: { client_id: 'new-client' },
    enable_oauth_custom_client: true,
  })
})

it('prevents duplicate saves and supports removing the existing custom client', async () => {
  const user = userEvent.setup()
  const request = createDeferred<object>()
  commands.save.mockReturnValue(request.promise)
  const onUpdate = vi.fn()
  render(
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={schemas}
      editValues={{ __oauth_client__: 'custom', client_id: 'saved-id' }}
      hasOriginalClientParams
      onUpdate={onUpdate}
    />,
  )
  await user.dblClick(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))
  expect(commands.save).toHaveBeenCalledOnce()
  expect(screen.getByRole('button', { name: 'common.operation.remove' })).toBeDisabled()
  request.resolve({})
  await waitFor(() => expect(onUpdate).toHaveBeenCalledOnce())
  await user.click(screen.getByRole('button', { name: 'common.operation.remove' }))
  await waitFor(() => expect(commands.remove).toHaveBeenCalledOnce())
  expect(onUpdate).toHaveBeenCalledTimes(2)
})

it('keeps the source popover open when typing in the OAuth settings dialog', async () => {
  const user = userEvent.setup()
  const onPopoverClose = vi.fn()
  const Harness = () => {
    const [open, setOpen] = useState(true)
    return (
      <Popover
        open={open}
        onOpenChange={(next) => {
          setOpen(next)
          if (!next) onPopoverClose()
        }}
      >
        <PopoverTrigger render={<button type="button">OAuth</button>} />
        <PopoverContent>
          <OAuthClientSettings pluginPayload={payload} schemas={schemas} />
        </PopoverContent>
      </Popover>
    )
  }
  render(<Harness />)
  const clientId = await screen.findByRole('textbox', { name: /Client ID/ })
  await user.type(clientId, 'new-client')
  expect(clientId).toHaveValue('new-client')
  expect(onPopoverClose).not.toHaveBeenCalled()
})

it('shows custom redirect guidance after the client choice and before credential fields', async () => {
  const user = userEvent.setup()
  render(
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={[
        {
          name: '__oauth_client__',
          label: 'Client type',
          type: FormTypeEnum.radio,
          required: false,
          default: 'default',
          options: [
            { label: 'System client', value: 'default' },
            { label: 'Custom client', value: 'custom' },
          ],
        },
        {
          name: 'client_id',
          label: 'Client ID',
          type: FormTypeEnum.textInput,
          required: true,
          show_on: [{ variable: '__oauth_client__', value: 'custom' }],
        },
      ]}
      redirectUri="https://redirect.example.test/callback"
    />,
  )
  expect(screen.queryByText('plugin.auth.customClientInfo')).not.toBeInTheDocument()
  expect(screen.queryByRole('textbox', { name: /Client ID/ })).not.toBeInTheDocument()
  const customChoice = screen.getByRole('radio', { name: 'Custom client' })
  await user.click(customChoice)
  const guidance = screen.getByText('plugin.auth.customClientInfo')
  const clientId = screen.getByRole('textbox', { name: /Client ID/ })
  expect(guidance).toBeVisible()
  expect(screen.queryByText('plugin.auth.clientInfo')).not.toBeInTheDocument()
  expect(screen.getByText('https://redirect.example.test/callback')).toBeVisible()
  expect(
    customChoice.compareDocumentPosition(guidance) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(guidance.compareDocumentPosition(clientId) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  await user.click(screen.getByRole('radio', { name: 'System client' }))
  expect(screen.queryByText('plugin.auth.customClientInfo')).not.toBeInTheDocument()
  expect(screen.queryByText('https://redirect.example.test/callback')).not.toBeInTheDocument()
})

it('preserves the required manual setup guidance when there is no system OAuth client', () => {
  render(
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={schemas.filter((schema) => schema.name !== '__oauth_client__')}
      redirectUri="https://redirect.example.test/callback"
    />,
  )
  const guidance = screen.getByText('plugin.auth.clientInfo')
  expect(guidance).toBeVisible()
  expect(screen.queryByText('plugin.auth.customClientInfo')).not.toBeInTheDocument()
  expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  const clientId = screen.getByRole('textbox', { name: /Client ID/ })
  expect(guidance.compareDocumentPosition(clientId) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('keeps the saved secret when an edit to it is undone and its mask changes on the server', async () => {
  const user = userEvent.setup()
  const secretSchemas: FormSchema[] = [
    ...schemas,
    {
      name: 'client_secret',
      label: 'Client secret',
      type: FormTypeEnum.secretInput,
      required: true,
    },
  ]
  const settings = (secretMask: string) => (
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={secretSchemas}
      editValues={{
        __oauth_client__: 'custom',
        client_id: 'saved-id',
        client_secret: secretMask,
      }}
    />
  )
  const { rerender } = render(settings('ab****yz'))
  const clientId = screen.getByRole('textbox', { name: /Client ID/ })
  await user.clear(clientId)
  await user.type(clientId, 'new-id')
  const secret = screen.getByLabelText(/Client secret/)
  await user.type(secret, 'x{Backspace}')
  rerender(settings('cd****wx'))
  expect(secret).toHaveValue('ab****yz')
  await user.click(screen.getByRole('button', { name: 'plugin.auth.saveOnly' }))
  await waitFor(() =>
    expect(commands.save).toHaveBeenCalledExactlyOnceWith({
      client_params: { client_id: 'new-id', client_secret: '[__HIDDEN__]' },
      enable_oauth_custom_client: true,
    }),
  )
})

it('follows a refreshed client until the settings are edited', async () => {
  const user = userEvent.setup()
  const settings = (clientId: string) => (
    <OAuthClientSettings
      pluginPayload={payload}
      schemas={schemas}
      editValues={{ __oauth_client__: 'custom', client_id: clientId }}
    />
  )
  const { rerender } = render(settings('stale-id'))
  const clientId = screen.getByRole('textbox', { name: /Client ID/ })
  expect(clientId).toHaveValue('stale-id')
  rerender(settings('current-id'))
  await waitFor(() => expect(clientId).toHaveValue('current-id'))
  await user.type(clientId, '-edited')
  rerender(settings('later-id'))
  expect(clientId).toHaveValue('current-id-edited')
})
