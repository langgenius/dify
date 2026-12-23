import type { FileWithSignedUrl } from '@dify/contracts/api/console/remote-files/types.gen'
import type { SsoProtocol } from '@dify/contracts/api/console/system-features/types.gen'
import type { ComponentProps } from 'react'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { mockEmojiData, renderWithEmoji } from '@/test/emoji-picker'
import { createMcpProviderFixture as createProvider } from '@/test/fixtures/mcp'
import MCPModal from '../modal'

const request = vi.hoisted(() => vi.fn<typeof import('@/service/base').request>())
vi.mock('@/service/base', () => ({ request }))

const uploadedIcon = {
  id: 'favicon-id',
  name: 'icon.png',
  size: 100,
  mime_type: 'image/png',
  url: 'https://example.com/icon.png',
  created_at: null,
  created_by: null,
  extension: null,
} satisfies FileWithSignedUrl

const setup = (
  props: Partial<ComponentProps<typeof MCPModal>> = {},
  sso?: { enabled: boolean; protocol: SsoProtocol | null },
) => {
  const onConfirm = vi.fn()
  const onHide = vi.fn()
  const { wrapper: ConsoleWrapper } = createConsoleQueryWrapper({
    systemFeatures: {
      sso_enforced_for_signin: sso?.enabled ?? false,
      sso_enforced_for_signin_protocol: sso?.protocol ?? null,
    },
  })
  const modalProps = { show: true, onConfirm, onHide, ...props }
  const view = renderWithEmoji(<MCPModal {...modalProps} />, {
    wrapper: ({ children }) => (
      <ConsoleWrapper>
        {children}
        <AppToaster timeout={0} />
      </ConsoleWrapper>
    ),
  })
  return { ...view, onConfirm, onHide, modalProps, user: userEvent.setup() }
}

const replaceField = async (
  user: ReturnType<typeof userEvent.setup>,
  name: string,
  value: string,
) => {
  const field = screen.getByRole('textbox', { name: `tools.mcp.modal.${name}` })
  await user.clear(field)
  await user.click(field)
  await user.paste(value)
}
const fillRequiredFields = async (
  user: ReturnType<typeof userEvent.setup>,
  url = 'https://api.example.co.uk/mcp',
  identifier = 'test-server',
) => {
  await replaceField(user, 'serverUrl', url)
  await replaceField(user, 'name', 'Test Server')
  await replaceField(user, 'serverIdentifier', identifier)
}
const submitButton = (edit = false) =>
  screen.getByRole('button', { name: `tools.mcp.modal.${edit ? 'save' : 'confirm'}` })

beforeEach(() => {
  request.mockReset().mockImplementation(async () => Response.json(uploadedIcon))
})
afterEach(() => toast.dismiss())
mockEmojiData()

describe('MCP server configuration', () => {
  it('submits a new server with defaults and the uploaded icon id, then closes', async () => {
    const { user, onConfirm, onHide } = setup()
    const icon = screen.getByRole('button', { name: 'tools.mcp.modal.changeIcon' })
    const glyph = icon.querySelector('.i-custom-vender-other-mcp')
    expect(glyph).toBeVisible()
    expect(glyph?.parentElement).toHaveStyle({ background: '#6366F1' })
    expect(glyph).toHaveStyle({ color: '#000' })
    expect(submitButton()).toBeDisabled()
    await fillRequiredFields(user)
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())

    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('/remote-files/upload'),
      expect.anything(),
      expect.any(Object),
    )
    expect(request.mock.calls[0]?.[2]?.request?.method).toBe('POST')
    expect(await request.mock.calls[0]?.[2]?.request?.json()).toEqual({
      url: 'https://www.google.com/s2/favicons?domain=example.co.uk&sz=128',
    })
    expect(onConfirm).toHaveBeenCalledWith({
      name: 'Test Server',
      server_url: 'https://api.example.co.uk/mcp',
      server_identifier: 'test-server',
      icon_type: 'image',
      icon: 'favicon-id',
      icon_background: undefined,
      headers: undefined,
      authentication: { client_id: '', client_secret: '' },
      configuration: { timeout: 30, sse_read_timeout: 300 },
      is_dynamic_registration: true,
      identity_mode: 'off',
    })
    expect(onHide).toHaveBeenCalledOnce()
  })

  it('cancels without submitting the draft', async () => {
    const { user, onHide, onConfirm } = setup()
    await replaceField(user, 'name', 'Unsaved server')
    await user.click(screen.getByRole('button', { name: 'tools.mcp.modal.cancel' }))
    expect(onHide).toHaveBeenCalledOnce()
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('rejects an invalid server URL without requesting a favicon', async () => {
    const { user, onConfirm } = setup()
    await fillRequiredFields(user, 'not-a-valid-url', 'test-server')
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())
    expect(await screen.findByText('tools.mcp.modal.invalidServerUrl')).toBeInTheDocument()
    expect(onConfirm).not.toHaveBeenCalled()
    expect(request).not.toHaveBeenCalled()
  })

  it('rejects an invalid server identifier without submitting', async () => {
    const { user, onConfirm } = setup()
    await fillRequiredFields(user, 'https://example.com/mcp', 'Invalid Server ID!')
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())
    expect(await screen.findByText('tools.mcp.modal.invalidServerIdentifier')).toBeInTheDocument()
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('preserves stored credentials, headers and timeouts without re-fetching the icon', async () => {
    const { user, onConfirm, onHide } = setup({
      data: createProvider({
        configuration: { timeout: 60, sse_read_timeout: 600 },
        masked_headers: { Authorization: '***', 'X-Custom': 'value' },
        is_dynamic_registration: false,
        authentication: { client_id: 'client-123', client_secret: 'secret-456' },
      }),
    })
    expect(screen.getByRole('textbox', { name: 'tools.mcp.modal.clientID' })).toHaveValue(
      'client-123',
    )
    expect(screen.getByRole('textbox', { name: 'tools.mcp.modal.clientSecret' })).toHaveValue(
      'secret-456',
    )
    // Blur the existing URL through the same UI that would upload an icon in create mode.
    await user.click(screen.getByRole('textbox', { name: 'tools.mcp.modal.serverUrl' }))
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        server_url: '[__HIDDEN__]',
        icon_type: 'emoji',
        icon: '🚀',
        icon_background: '#FF0000',
        configuration: { timeout: 60, sse_read_timeout: 600 },
        headers: { Authorization: '***', 'X-Custom': 'value' },
        authentication: { client_id: 'client-123', client_secret: 'secret-456' },
        is_dynamic_registration: false,
      }),
    )
    expect(request).not.toHaveBeenCalled()
    expect(onHide).not.toHaveBeenCalled()
  })

  it('uses defaults when editing a provider without optional configuration', async () => {
    const { user, onConfirm } = setup({ data: createProvider() })
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        configuration: { timeout: 30, sse_read_timeout: 300 },
        headers: undefined,
        authentication: { client_id: '', client_secret: '' },
        is_dynamic_registration: true,
      }),
    )
  })

  it('warns about changed connection details and submits their new values', async () => {
    const { user, onConfirm } = setup({ data: createProvider() })
    await replaceField(user, 'serverUrl', 'https://new.com/mcp')
    await replaceField(user, 'serverIdentifier', 'new-server')
    expect(screen.getByText('tools.mcp.modal.serverUrlWarning')).toBeInTheDocument()
    expect(screen.getByText('tools.mcp.modal.serverIdentifierWarning')).toBeInTheDocument()
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        server_url: 'https://new.com/mcp',
        server_identifier: 'new-server',
      }),
    )
  })

  it('loads the selected provider instead of retaining a create draft', async () => {
    const { user, rerender, modalProps, onConfirm } = setup()
    await replaceField(user, 'name', 'Unsaved server')
    rerender(<MCPModal {...modalProps} data={createProvider()} />)
    expect(screen.getByRole('textbox', { name: 'tools.mcp.modal.name' })).toHaveValue(
      'Existing Server',
    )
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ name: 'Existing Server' }))
  })

  it('submits edited timeout settings', async () => {
    const { user, onConfirm } = setup({ data: createProvider() })
    await user.click(screen.getByRole('radio', { name: 'tools.mcp.modal.configurations' }))
    await replaceField(user, 'timeout', '45')
    await replaceField(user, 'sseReadTimeout', '450')
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        configuration: { timeout: 45, sse_read_timeout: 450 },
      }),
    )
  })

  it.each([
    ['https://example.com/files/uploaded-id/file-preview/icon.png', 'image', 'uploaded-id'],
    ['https://example.com/icon.png', 'emoji', '🔗'],
  ])('submits the persisted icon or its fallback for %s', async (url, type, icon) => {
    const { user, onConfirm } = setup({ data: createProvider({ icon: url }) })
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ icon_type: type, icon }))
  })

  it.each([true, false])(
    'applies an icon edit only after confirmation (confirm=%s)',
    async (confirm) => {
      const { user, onConfirm } = setup({ data: createProvider() })
      await user.click(screen.getByRole('button', { name: 'tools.mcp.modal.changeIcon' }))
      await user.click(screen.getByRole('radio', { name: 'app.iconPicker.color.green' }))
      if (confirm) await user.click(screen.getByRole('button', { name: 'app.iconPicker.ok' }))
      else await user.keyboard('{Escape}')
      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: 'app.iconPicker.title' }),
        ).not.toBeInTheDocument(),
      )
      expect(onConfirm).not.toHaveBeenCalled()
      await user.click(submitButton(true))
      expect(onConfirm).toHaveBeenCalledWith(
        expect.objectContaining({
          icon_type: 'emoji',
          icon: '🚀',
          icon_background: confirm ? '#F3FEE7' : '#FF0000',
        }),
      )
    },
  )

  it.each([
    {
      message: 'Remote icon upload failed',
      error: createHttpError(new Response(null, { status: 400 }), {
        code: 'UPLOAD_ERROR',
        message: 'Remote icon upload failed',
      }),
    },
    { message: 'requestErrors.generic.network', error: new TypeError('Failed to fetch') },
  ])('allows submission after the icon upload fails with $message', async ({ error, message }) => {
    request.mockRejectedValueOnce(error)
    const { user, onConfirm } = setup()
    await fillRequiredFields(user)
    expect(await screen.findByText(message)).toBeInTheDocument()
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        icon_type: 'emoji',
        icon: '🔗',
        icon_background: '#6366F1',
      }),
    )
  })

  it('keeps the default icon when the upload has no preview URL', async () => {
    request.mockResolvedValueOnce(Response.json({ ...uploadedIcon, url: null }))
    const { user, onConfirm } = setup()
    await fillRequiredFields(user)
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({ icon_type: 'emoji', icon: '🔗' }),
    )
  })

  it('keeps the newest URL icon when an earlier upload finishes last', async () => {
    const first = createDeferred<Response>()
    request.mockReturnValueOnce(first.promise)
    const { user, onConfirm } = setup()
    await fillRequiredFields(user, 'https://first.example.com/mcp')
    await waitFor(() => expect(request).toHaveBeenCalledOnce())
    expect(submitButton()).toBeDisabled()
    await replaceField(user, 'serverUrl', 'https://second.example.org/mcp')
    await user.tab()
    await waitFor(() => expect(submitButton()).toBeEnabled())
    expect(await request.mock.calls.at(-1)?.[2]?.request?.json()).toEqual({
      url: 'https://www.google.com/s2/favicons?domain=example.org&sz=128',
    })
    await act(async () => {
      first.resolve(
        Response.json({ ...uploadedIcon, id: 'stale-icon', url: 'https://example.com/stale.png' }),
      )
      await first.promise
    })
    await user.click(submitButton())
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        server_url: 'https://second.example.org/mcp',
        icon: 'favicon-id',
      }),
    )
  })
})

describe('MCP identity forwarding', () => {
  it.each<{ enabled: boolean; protocol: SsoProtocol | null }>([
    { enabled: true, protocol: 'oidc' },
    { enabled: true, protocol: 'oauth2' },
  ])(
    'shows identity forwarding for refresh-capable SSO ($enabled, $protocol)',
    ({ enabled, protocol }) => {
      setup({}, { enabled, protocol })
      expect(
        screen.getByRole('switch', { name: 'tools.mcp.modal.forwardUserIdentity' }),
      ).not.toBeChecked()
      expect(screen.getByText('tools.mcp.modal.forwardUserIdentityTip')).toBeInTheDocument()
    },
  )

  it.each<{ enabled: boolean; protocol: SsoProtocol | null }>([
    { enabled: false, protocol: 'oidc' },
    { enabled: true, protocol: 'saml' },
  ])(
    'hides identity forwarding without refresh-capable SSO ($enabled, $protocol)',
    ({ enabled, protocol }) => {
      setup({}, { enabled, protocol })
      expect(
        screen.queryByRole('switch', { name: 'tools.mcp.modal.forwardUserIdentity' }),
      ).not.toBeInTheDocument()
    },
  )

  it('submits identity forwarding when enabled by the user', async () => {
    const { user, onConfirm } = setup({}, { enabled: true, protocol: 'oidc' })
    await fillRequiredFields(user)
    await user.click(screen.getByRole('switch', { name: 'tools.mcp.modal.forwardUserIdentity' }))
    await waitFor(() => expect(submitButton()).toBeEnabled())
    await user.click(submitButton())
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ identity_mode: 'idp_token' }))
  })

  it('preserves saved identity mode off', async () => {
    const { user, onConfirm } = setup(
      { data: createProvider({ identity_mode: 'off' }) },
      { enabled: true, protocol: 'oidc' },
    )
    expect(
      screen.getByRole('switch', { name: 'tools.mcp.modal.forwardUserIdentity' }),
    ).not.toBeChecked()
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ identity_mode: 'off' }))
  })

  it('preserves saved identity mode idp_token', async () => {
    const { user, onConfirm } = setup(
      { data: createProvider({ identity_mode: 'idp_token' }) },
      { enabled: true, protocol: 'oidc' },
    )
    expect(
      screen.getByRole('switch', { name: 'tools.mcp.modal.forwardUserIdentity' }),
    ).toBeChecked()
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ identity_mode: 'idp_token' }))
  })

  it('disables saved identity forwarding when SSO is unavailable', async () => {
    const { user, onConfirm } = setup({ data: createProvider({ identity_mode: 'idp_token' }) })
    await user.click(submitButton(true))
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ identity_mode: 'off' }))
  })
})
