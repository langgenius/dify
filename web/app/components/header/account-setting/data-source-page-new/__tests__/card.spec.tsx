import type { DatasourceProviderAuthResponse } from '@dify/contracts/api/console/auth/types.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createInstance } from 'i18next'
import * as reactI18next from 'react-i18next'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { CredentialTypeEnum } from '@/app/components/plugins/plugin-auth/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { openOAuthPopup } from '@/hooks/use-oauth'
import requestErrors from '@/i18n/locales/zh-Hans/request-errors.json'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import Card from '../card'

const { mockRequest, mockGetPluginOAuthUrl } = vi.hoisted(() => ({
  mockRequest: vi.fn(),
  mockGetPluginOAuthUrl: vi.fn(),
}))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: (...args: unknown[]) => mockRequest(...args),
}))
vi.mock('@/hooks/use-oauth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/use-oauth')>()),
  openOAuthPopup: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'oauth.plugin.byProviderId.datasource.getAuthorizationUrl.get': (input) =>
        mockGetPluginOAuthUrl(input),
    }),
  }
})

const item: DatasourceProviderAuthResponse = {
  author: 'Test Author',
  provider: 'test-provider',
  plugin_id: 'test-plugin-id',
  plugin_unique_identifier: 'test-author/test-name:1.2.0@checksum',
  icon: 'test-icon-url',
  name: 'test-name',
  label: { en_US: 'Test Label' },
  description: { en_US: 'Test Description' },
  credential_schema: [
    { name: 'apiKey', type: FormTypeEnum.textInput, label: { en_US: 'API Key' }, required: true },
  ],
  oauth_schema: null,
  credentials_list: [
    {
      id: 'c1',
      name: 'Credential 1',
      credential: { apiKey: 'key1' },
      type: CredentialTypeEnum.API_KEY,
      is_default: true,
      avatar_url: 'avatar1',
    },
  ],
}
const oauthItem: DatasourceProviderAuthResponse = {
  ...item,
  credentials_list: [{ ...item.credentials_list[0]!, type: CredentialTypeEnum.OAUTH2 }],
}
const providerId = 'test-plugin-id/test-name'
const endpoint = `/console/api/auth/plugin/datasource/${encodeURIComponent(providerId)}`

async function expectCommand(path: string, { body }: { body: unknown }) {
  expect(mockRequest).toHaveBeenCalledOnce()
  const request = mockRequest.mock.calls[0]![2].request as Request
  expect(new URL(request.url).pathname).toBe(path)
  expect(request.method).toBe('POST')
  await expect(request.clone().json()).resolves.toEqual(body)
}
const renderCard = (
  data = item,
  permissions = ['credential.use', 'credential.create', 'credential.manage'],
  disabled = false,
) => {
  const queryClient = createConsoleQueryClient()
  const affectedKeys = [
    consoleQuery.auth.plugin.datasource.list.get.queryKey(),
    consoleQuery.auth.plugin.datasource.defaultList.get.queryKey(),
    consoleQuery.auth.plugin.datasource.byProviderId.get.queryKey({
      input: { params: { provider_id: providerId } },
    }),
    consoleQuery.rag.pipelines.datasourcePlugins.get.queryKey(),
  ]
  queryClient.setQueryData(consoleQuery.auth.plugin.datasource.list.get.queryKey(), { result: [] })
  queryClient.setQueryData(consoleQuery.auth.plugin.datasource.defaultList.get.queryKey(), {
    result: [],
  })
  queryClient.setQueryData(
    consoleQuery.auth.plugin.datasource.byProviderId.get.queryKey({
      input: { params: { provider_id: providerId } },
    }),
    { result: [] },
  )
  queryClient.setQueryData(consoleQuery.rag.pipelines.datasourcePlugins.get.queryKey(), [])
  const unrelatedKeys = [
    consoleQuery.account.profile.get.queryKey(),
    consoleQuery.auth.plugin.datasource.byProviderId.get.queryKey({
      input: { params: { provider_id: 'other-plugin/other-provider' } },
    }),
  ] as const
  queryClient.setQueryData(unrelatedKeys[1], { result: [] })
  const view = renderWithConsoleQuery(<Card item={data} disabled={disabled} />, {
    queryClient,
    workspacePermissionKeys: permissions,
  })
  const expectInvalidated = () => {
    for (const key of affectedKeys) expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
    for (const key of unrelatedKeys)
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
  }
  const expectFresh = () => {
    for (const key of affectedKeys)
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
  }
  return { ...view, expectInvalidated, expectFresh }
}
const openActions = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'common.operation.more Credential 1' }))
const chooseAction = async (user: ReturnType<typeof userEvent.setup>, name: string | RegExp) => {
  await openActions(user)
  await user.click(await screen.findByRole('menuitem', { name }))
}

describe('Datasource Card', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockRequest.mockReset().mockImplementation(async () => Response.json({ result: 'success' }))
    mockGetPluginOAuthUrl
      .mockReset()
      .mockResolvedValue({ authorization_url: 'https://oauth.example/authorize' })
  })

  it('identifies the provider and existing default credential', () => {
    const { container } = renderCard()
    expect(screen.getByRole('heading', { name: 'Test Label' })).toBeInTheDocument()
    expect(container.querySelector('img')).toHaveAttribute('src', 'test-icon-url')
    expect(screen.getByText('1.2.0')).toBeInTheDocument()
    expect(screen.getByText('Credential 1')).toBeInTheDocument()
    expect(screen.getByText('plugin.auth.default')).toBeInTheDocument()
  })

  it('shows the empty state when no credentials are connected', () => {
    renderCard({ ...item, credentials_list: [] })
    expect(screen.getByText('plugin.auth.emptyAuth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /operation.more/ })).not.toBeInTheDocument()
  })

  it('edits an actual API-key form and invalidates datasource caches after success', async () => {
    const user = userEvent.setup()
    const pending = createDeferred<Response>()
    mockRequest.mockReturnValueOnce(pending.promise)
    const { expectFresh, expectInvalidated } = renderCard()
    await chooseAction(user, 'common.operation.edit')
    const dialog = await screen.findByRole('dialog', { name: 'plugin.auth.useApiAuth' })
    expect(within(dialog).getByDisplayValue('Credential 1')).toBeInTheDocument()
    const keyInput = within(dialog).getByDisplayValue('key1')
    await user.clear(keyInput)
    await user.type(keyInput, 'new-key')
    const save = within(dialog).getByRole('button', { name: 'common.operation.save' })
    await user.click(save)
    await waitFor(() =>
      expectCommand(`${endpoint}/update`, {
        body: { credential_id: 'c1', name: 'Credential 1', credentials: { apiKey: 'new-key' } },
      }),
    )
    expect(save).toBeDisabled()
    expectFresh()
    await act(async () => pending.resolve(Response.json({ result: 'success' })))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expectInvalidated()
  })

  it('shows a localized toast when credential validation fails through the Console API', async () => {
    const i18n = createInstance()
    await i18n.init({
      lng: 'zh-Hans',
      resources: { 'zh-Hans': { requestErrors } },
      keySeparator: false,
    })
    const getI18n = vi.spyOn(reactI18next, 'getI18n').mockReturnValue(i18n)
    const rawMessage = 'Traceback (most recent call last): internal plugin failure'
    const { request } = await vi.importActual<typeof import('@/service/base')>('@/service/base')
    mockRequest.mockImplementationOnce(request)
    const fetchResponse = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      Response.json(
        {
          code: 'data_source_credential_validation_failed',
          message: rawMessage,
          status: 400,
          details: { request_id: 'a1b2c3d4e5', provider_message: 'API key is invalid' },
        },
        { status: 400 },
      ),
    )

    try {
      const user = userEvent.setup()
      renderWithConsoleQuery(
        <>
          <Card item={item} />
          <AppToaster timeout={0} />
        </>,
        {
          queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
          workspacePermissionKeys: ['credential.use', 'credential.manage'],
        },
      )

      await chooseAction(user, 'common.operation.edit')
      const dialog = await screen.findByRole('dialog', { name: 'plugin.auth.useApiAuth' })
      const keyInput = within(dialog).getByDisplayValue('key1')
      await user.clear(keyInput)
      await user.type(keyInput, 'new-key')
      await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))

      expect(
        await screen.findByText('无法验证数据源凭据。 API key is invalid （请求 ID：a1b2c3d4e5）'),
      ).toBeInTheDocument()
      await expectCommand(`${endpoint}/update`, {
        body: { credential_id: 'c1', name: 'Credential 1', credentials: { apiKey: 'new-key' } },
      })
      expect(screen.queryByText(rawMessage)).not.toBeInTheDocument()
      expect(dialog).toBeInTheDocument()
    } finally {
      fetchResponse.mockRestore()
      getI18n.mockRestore()
      act(() => toast.dismiss())
    }
  })

  it('cancels editing without sending a credential update', async () => {
    const user = userEvent.setup()
    const { expectFresh } = renderCard()
    await chooseAction(user, 'common.operation.edit')
    await user.click(await screen.findByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(mockRequest).not.toHaveBeenCalled()
    expectFresh()
  })

  it('requires delete confirmation and waits for completion before invalidating', async () => {
    const user = userEvent.setup()
    const pending = createDeferred<Response>()
    mockRequest.mockReturnValueOnce(pending.promise)
    const { expectFresh, expectInvalidated } = renderCard()
    await chooseAction(user, 'common.operation.remove')
    await user.click(await screen.findByRole('button', { name: 'common.operation.cancel' }))
    expect(mockRequest).not.toHaveBeenCalled()
    await chooseAction(user, 'common.operation.remove')
    const confirm = await screen.findByRole('button', { name: 'common.operation.confirm' })
    await user.click(confirm)
    await user.click(confirm)
    expect(confirm).toHaveAttribute('aria-disabled', 'true')
    await expectCommand(`${endpoint}/delete`, {
      body: { credential_id: 'c1' },
    })
    expectFresh()
    await act(async () => pending.resolve(Response.json({ result: 'success' })))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expectInvalidated()
  })

  it('sets a default credential with use permission and blocks management actions', async () => {
    const user = userEvent.setup()
    const { expectInvalidated } = renderCard(oauthItem, ['credential.use'])
    await chooseAction(user, 'plugin.auth.setDefault')
    await waitFor(() =>
      expectCommand(`${endpoint}/default`, {
        body: { id: 'c1' },
      }),
    )
    await waitFor(expectInvalidated)
    await openActions(user)
    for (const name of [
      'common.operation.rename',
      'common.operation.remove',
      'common.dataSource.notion.changeAuthorizedPages',
    ]) {
      const action = screen.getByRole('menuitem', { name })
      expect(action).toHaveAttribute('aria-disabled', 'true')
      await user.click(action)
    }
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(mockGetPluginOAuthUrl).not.toHaveBeenCalled()
    expect(mockRequest).toHaveBeenCalledTimes(1)
  })

  it('blocks credential operations without use or manage permission', async () => {
    const user = userEvent.setup()
    renderCard(item, [])
    await openActions(user)
    for (const name of [
      'plugin.auth.setDefault',
      'common.operation.edit',
      'common.operation.remove',
    ]) {
      const action = screen.getByRole('menuitem', { name })
      expect(action).toHaveAttribute('aria-disabled', 'true')
      await user.click(action)
    }
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(mockRequest).not.toHaveBeenCalled()
  })

  it('renames OAuth credentials through the inline editor', async () => {
    const user = userEvent.setup()
    const { expectInvalidated } = renderCard(oauthItem)
    await chooseAction(user, 'common.operation.rename')
    const input = await screen.findByRole('textbox', {
      name: 'common.operation.rename Credential 1',
    })
    expect(input).toHaveFocus()
    await user.clear(input)
    await user.type(input, 'New Name')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expectCommand(`${endpoint}/update`, {
        body: { credential_id: 'c1', name: 'New Name' },
      }),
    )
    await waitFor(expectInvalidated)
  })

  it('starts OAuth for the selected credential and refreshes caches only after completion', async () => {
    const user = userEvent.setup()
    const { expectFresh, expectInvalidated } = renderCard(oauthItem)
    await chooseAction(user, 'common.dataSource.notion.changeAuthorizedPages')
    await waitFor(() =>
      expect(openOAuthPopup).toHaveBeenCalledExactlyOnceWith(
        'https://oauth.example/authorize',
        expect.any(Function),
      ),
    )
    expect(mockGetPluginOAuthUrl).toHaveBeenCalledExactlyOnceWith({
      params: { provider_id: providerId },
      query: { credential_id: 'c1' },
    })
    expectFresh()
    act(() => vi.mocked(openOAuthPopup).mock.calls[0]![1]?.())
    expectInvalidated()
  })

  it('keeps the current authorization if no OAuth URL is returned', async () => {
    const user = userEvent.setup()
    mockGetPluginOAuthUrl.mockResolvedValueOnce({ authorization_url: '' })
    const { expectFresh } = renderCard(oauthItem)
    await chooseAction(user, 'common.dataSource.notion.changeAuthorizedPages')
    await waitFor(() => expect(mockGetPluginOAuthUrl).toHaveBeenCalledTimes(1))
    expect(openOAuthPopup).not.toHaveBeenCalled()
    expectFresh()
  })

  it('creates an API key through Configure and refreshes the datasource list', async () => {
    const user = userEvent.setup()
    const { expectInvalidated } = renderCard({ ...item, credentials_list: [] })
    await user.click(screen.getByRole('button', { name: 'common.dataSource.configure Test Label' }))
    await user.click(await screen.findByRole('button', { name: 'plugin.auth.common.addApiKey' }))
    const dialog = await screen.findByRole('dialog', { name: 'plugin.auth.useApiAuth' })
    const inputs = within(dialog).getAllByRole('textbox')
    await user.type(inputs[0]!, 'New key')
    await user.type(inputs[1]!, 'secret')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expectCommand(endpoint, {
        body: expect.objectContaining({
          name: 'New key',
          credentials: { apiKey: 'secret' },
        }),
      }),
    )
    await waitFor(expectInvalidated)
  })

  it('prevents credential creation without create permission', async () => {
    const user = userEvent.setup()
    renderCard(item, ['credential.use'])
    await user.click(screen.getByRole('button', { name: 'common.dataSource.configure Test Label' }))
    const add = await screen.findByRole('button', { name: 'plugin.auth.common.addApiKey' })
    expect(add).toBeDisabled()
    await user.click(add)
    expect(
      screen.queryByRole('dialog', { name: 'plugin.auth.common.addApiKey' }),
    ).not.toBeInTheDocument()
    expect(mockRequest).not.toHaveBeenCalled()
  })
})
