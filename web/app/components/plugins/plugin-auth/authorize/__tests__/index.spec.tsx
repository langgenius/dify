import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { AuthCategory } from '../../types'
import Authorize from '../index'

const requests = vi.hoisted(() => ({ authorize: vi.fn(), popup: vi.fn() }))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: async (url: string) => {
    const target = new URL(url)
    const path = target.pathname.replace('/console/api', '')
    if (path.endsWith('/oauth/client-schema'))
      return Response.json({
        schema: [],
        is_system_oauth_params_exists: true,
        is_oauth_custom_client_enabled: false,
        redirect_uri: '',
      })
    return Response.json(
      await requests.authorize(path, {
        params: { visibility: target.searchParams.get('visibility') ?? undefined },
      }),
    )
  },
}))
vi.mock('@/hooks/use-oauth', () => ({ openOAuthPopup: requests.popup }))
const pluginPayload = { category: AuthCategory.tool, provider: 'test-provider' }
const permissions = ['credential.use', 'credential.create', 'credential.manage']

beforeEach(() =>
  requests.authorize.mockResolvedValue({ authorization_url: 'https://auth.example.test' }),
)

const renderAuthorizeMethods = (canOAuth: boolean, canApiKey: boolean) =>
  render(<Authorize pluginPayload={pluginPayload} canOAuth={canOAuth} canApiKey={canApiKey} />, {
    workspacePermissionKeys: permissions,
  })

it('hides authorization actions when neither OAuth nor API key is supported', () => {
  renderAuthorizeMethods(false, false)
  expect(
    screen.queryByRole('button', { name: /plugin.auth.(useOAuthAuth|addOAuth|setupOAuth)/ }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: /plugin.auth.(useApiAuth|addApi)/ }),
  ).not.toBeInTheDocument()
})

it('exposes only the OAuth authorization action when only OAuth is supported', async () => {
  renderAuthorizeMethods(true, false)
  expect(await screen.findByRole('button', { name: 'plugin.auth.useOAuthAuth' })).toBeEnabled()
  expect(
    screen.queryByRole('button', { name: /plugin.auth.(useApiAuth|addApi)/ }),
  ).not.toBeInTheDocument()
})

it('exposes only the API key authorization action when only API key is supported', () => {
  renderAuthorizeMethods(false, true)
  expect(
    screen.queryByRole('button', { name: /plugin.auth.(useOAuthAuth|addOAuth|setupOAuth)/ }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'plugin.auth.useApiAuth' })).toBeEnabled()
})

it('exposes both OAuth and API key add actions when both methods are supported', async () => {
  renderAuthorizeMethods(true, true)
  expect(await screen.findByRole('button', { name: 'plugin.auth.addOAuth' })).toBeEnabled()
  expect(screen.getByRole('button', { name: 'plugin.auth.common.addApiKey' })).toBeEnabled()
})

it.each([
  [false, false],
  [true, true],
  [false, true],
])(
  'blocks authorization when credential.create=%s and unavailable=%s',
  async (canCreate, unavailable) => {
    const user = userEvent.setup()
    const onApiKeyClick = vi.fn()
    render(
      <Authorize
        pluginPayload={pluginPayload}
        canOAuth
        canApiKey
        notAllowCustomCredential={unavailable}
        onApiKeyClick={onApiKeyClick}
      />,
      {
        workspacePermissionKeys: canCreate ? permissions : ['credential.use'],
      },
    )
    const oauth = await screen.findByRole('button', { name: 'plugin.auth.addOAuth' })
    const api = screen.getByRole('button', { name: 'plugin.auth.common.addApiKey' })
    expect(oauth).toBeDisabled()
    expect(api).toBeDisabled()
    expect(screen.getByRole('button', { name: 'plugin.auth.oauthClientSettings' })).toBeDisabled()
    await user.click(oauth)
    await user.click(api)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(onApiKeyClick).not.toHaveBeenCalled()
    expect(requests.authorize).not.toHaveBeenCalled()
  },
)

it('delegates API key opening to its parent once credentials become available', async () => {
  const user = userEvent.setup()
  const onApiKeyClick = vi.fn()
  const { rerender } = render(
    <Authorize
      pluginPayload={pluginPayload}
      canApiKey
      notAllowCustomCredential
      onApiKeyClick={onApiKeyClick}
    />,
    { workspacePermissionKeys: permissions },
  )
  expect(screen.getByRole('button', { name: 'plugin.auth.useApiAuth' })).toBeDisabled()
  rerender(<Authorize pluginPayload={pluginPayload} canApiKey onApiKeyClick={onApiKeyClick} />)
  await user.click(screen.getByRole('button', { name: 'plugin.auth.useApiAuth' }))
  expect(onApiKeyClick).toHaveBeenCalledOnce()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('passes the selected provider and visibility through authorization and reports completion', async () => {
  const user = userEvent.setup()
  const onUpdate = vi.fn()
  render(<Authorize pluginPayload={pluginPayload} canOAuth onUpdate={onUpdate} />, {
    workspacePermissionKeys: permissions,
  })
  await user.click(await screen.findByRole('button', { name: 'plugin.auth.useOAuthAuth' }))
  await user.click(screen.getByRole('button', { name: 'plugin.auth.authorize' }))
  await waitFor(() => expect(requests.popup).toHaveBeenCalledOnce())
  expect(requests.authorize).toHaveBeenCalledExactlyOnceWith(
    '/oauth/plugin/test-provider/tool/authorization-url',
    { params: { visibility: 'only_me' } },
  )
  expect(onUpdate).not.toHaveBeenCalled()
  requests.popup.mock.calls[0]![1]()
  expect(onUpdate).toHaveBeenCalledOnce()
})
