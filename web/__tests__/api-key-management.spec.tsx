import type { ApiKeyListWithLimitResponse as AppApiKeyList } from '@dify/contracts/api/console/apps/types.gen'
import type { ApiKeyList as DatasetApiKeyList } from '@dify/contracts/api/console/datasets/types.gen'
import type { EnvironmentApiKey } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ApiSecretKeyButton } from '@/app/components/app/access-point/built-in-access-points/api-secret-key-button'
import { EnvironmentApiKeyButton } from '@/app/components/app/access-point/deployed-environment-access-points/environment-api-key-button'
import { ServiceApi } from '@/app/components/datasets/extra-info/service-api'
import { AgentApiKeyDialogContent } from '@/features/agent-v2/agent-detail/access/components/agent-api-key-dialog-content'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { render as renderWithoutRouter } from '@/test/console/render'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createRouterTestRenderer } from '@/test/navigation'

const render = createRouterTestRenderer(renderWithoutRouter)

vi.mock('react-i18next', async () => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  return createReactI18nextMock({
    'appApi.apiKeyModal.keyLimit': 'App limit {{limit}}',
    'appApi.apiKeyModal.workspaceKeyLimit': 'Workspace limit {{limit}}',
  })
})

vi.mock('@/hooks/use-api-access-url', () => ({
  useDatasetApiAccessUrl: () => 'https://docs.dify.ai/api-reference/datasets',
}))

const apiMocks = vi.hoisted(() => ({
  maxKeys: 10,
  appKeys: [] as AppApiKeyList['data'],
  datasetKeys: [] as DatasetApiKeyList['data'],
  environmentKeys: [] as EnvironmentApiKey[],
  listApp: vi.fn(),
  createApp: vi.fn(),
  deleteApp: vi.fn(),
  listDataset: vi.fn(),
  createDataset: vi.fn(),
  deleteDataset: vi.fn(),
  listEnvironment: vi.fn(),
  createEnvironment: vi.fn(),
  deleteEnvironment: vi.fn(),
}))

vi.mock('@/service/console/browser', () => ({
  consoleBrowserLink: {
    call: async (path: string[], input: unknown) => {
      switch (path.join('.')) {
        case 'agent.byAgentId.apiKeys.get':
        case 'apps.byResourceId.apiKeys.get':
          await apiMocks.listApp(input)
          return { data: apiMocks.appKeys, max_keys: apiMocks.maxKeys }
        case 'apps.byResourceId.apiKeys.post':
          return apiMocks.createApp(input)
        case 'apps.byResourceId.apiKeys.byApiKeyId.delete':
          return apiMocks.deleteApp(input)
        case 'datasets.get': {
          const keyword = (input as { query?: { keyword?: string } }).query?.keyword ?? ''
          const data = [
            createDatasetFixture({ id: 'engineering', name: 'Engineering' }),
            createDatasetFixture({ id: 'support', name: 'Support' }),
          ].filter((dataset) => dataset.name.toLowerCase().includes(keyword.toLowerCase()))
          return { data, has_more: false, limit: 20, page: 1, total: data.length }
        }
        case 'datasets.apiKeys.get':
          await apiMocks.listDataset()
          return { data: apiMocks.datasetKeys, max_keys: apiMocks.maxKeys }
        case 'datasets.apiKeys.post':
          return apiMocks.createDataset(input)
        case 'datasets.apiKeys.byApiKeyId.delete':
          return apiMocks.deleteDataset(input)
        case 'enterprise.appDeploy.accessService.listEnvironmentApiKeys':
          await apiMocks.listEnvironment(input)
          return { data: apiMocks.environmentKeys }
        case 'enterprise.appDeploy.accessService.createEnvironmentApiKey':
          return apiMocks.createEnvironment(input)
        case 'enterprise.appDeploy.accessService.deleteEnvironmentApiKey':
          return apiMocks.deleteEnvironment(input)
        default:
          throw new Error(`Unexpected API call: ${path.join('.')}`)
      }
    },
  },
}))

const agentScope = { type: 'agent' } as const
const appScope = { type: 'app', appId: 'app-123' } as const
const datasetScope = { type: 'dataset' } as const
const environmentScope = {
  type: 'environment',
  appId: 'app-123',
  environmentId: 'staging',
} as const

async function renderDialog(
  scope: typeof appScope | typeof datasetScope | typeof environmentScope | typeof agentScope,
) {
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    // Like the app's client: a key write refreshes the key's access settings in the background.
    queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }),
    workspacePermissionKeys: ['dataset.api_key.manage'],
    currentWorkspace: { id: 'workspace-1', name: 'Test Workspace' },
    features: {},
  })
  const user = userEvent.setup()
  render(
    <Wrapper>
      {scope.type === 'agent' ? (
        <Dialog defaultOpen>
          <AgentApiKeyDialogContent
            agentId="agent-1"
            canManage
            isCreating={false}
            isDeleting={false}
            createdKey={undefined}
            onCreate={() => {}}
            onDelete={() => {}}
          />
        </Dialog>
      ) : scope.type === 'dataset' ? (
        <ServiceApi apiBaseUrl="https://api.example.com" />
      ) : scope.type === 'environment' ? (
        <EnvironmentApiKeyButton
          appId={scope.appId}
          environmentId={scope.environmentId}
          canManage
        />
      ) : (
        <ApiSecretKeyButton appId={scope.appId} canManage />
      )}
    </Wrapper>,
  )
  if (scope.type === 'dataset') {
    await user.click(screen.getByRole('button', { name: 'dataset.serviceApi.title' }))
    await user.click(screen.getByRole('button', { name: 'dataset.serviceApi.card.apiKey' }))
  } else if (scope.type !== 'agent') {
    await user.click(screen.getByRole('button', { name: /^appApi.apiKeyModal.apiSecretKey/ }))
  }
  await screen.findByRole('button', {
    name: /appApi.apiKeyModal.createNewSecretKey|common.operation.retry/,
  })
  await waitFor(() => expect(screen.queryByRole('table', { busy: true })).not.toBeInTheDocument())
}

async function confirmKeyDeletion(accessibleName: string) {
  const user = userEvent.setup()
  const deleteButton = screen.getByRole('button', { name: accessibleName })
  await user.click(deleteButton)
  await user.click(await screen.findByRole('button', { name: 'common.operation.delete' }))
}

describe('API key management', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    apiMocks.listApp.mockReset()
    apiMocks.listDataset.mockReset()
    apiMocks.listEnvironment.mockReset()
    apiMocks.maxKeys = 10
    apiMocks.appKeys = []
    apiMocks.datasetKeys = []
    apiMocks.environmentKeys = []
    apiMocks.createApp.mockResolvedValue({ token: 'new-app-token-123' })
    apiMocks.deleteApp.mockResolvedValue(undefined)
    apiMocks.createDataset.mockResolvedValue({ token: 'new-dataset-token-123' })
    apiMocks.deleteDataset.mockResolvedValue(undefined)
    apiMocks.createEnvironment.mockResolvedValue({
      id: 'environment-key-2',
      token: 'env-created-secret-key-abcdefghijklmnopqrst',
      type: 'api',
      created_at: 1,
    })
    apiMocks.deleteEnvironment.mockResolvedValue(undefined)
  })

  it.each(
    [appScope, datasetScope, agentScope].flatMap((scope) =>
      [3, 10, 1000].flatMap((limit) =>
        [-1, 0, 1].map((offset) => ({ scope, limit, count: limit + offset })),
      ),
    ),
  )(
    'uses server limit $limit for $scope.type with $count keys',
    async ({ scope, limit, count }) => {
      apiMocks.maxKeys = limit
      const keys = Array.from({ length: count }, (_, index) => ({
        id: `key-${index}`,
        token: `token-${index}`,
        type: scope.type,
      }))
      if (scope.type !== 'dataset') apiMocks.appKeys = keys
      else apiMocks.datasetKeys = keys
      await renderDialog(scope)
      expect(
        await screen.findByText(`${scope.type === 'dataset' ? 'Workspace' : 'App'} limit ${limit}`),
      ).toBeInTheDocument()
      const button = screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' })
      expect(button.getAttribute('aria-disabled') === 'true').toBe(count >= limit)
    },
    // Render real list rows at the 1000-key boundary, including their copy/delete controls.
    15_000,
  )

  it('allows an eleventh key with a server limit of 1000', async () => {
    const user = userEvent.setup()
    apiMocks.maxKeys = 1000
    apiMocks.appKeys = Array.from({ length: 10 }, (_, i) => ({
      id: `key-${i}`,
      token: `token-${i}`,
      type: 'app',
    }))
    await renderDialog(appScope)
    await user.click(screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }))
    expect(
      await screen.findByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' }),
    ).toHaveValue('new-app-token-123')
  })

  it('does not show a guessed limit or allow creation before the list loads', async () => {
    let resolve!: () => void
    apiMocks.listApp.mockReturnValue(
      new Promise<void>((done) => {
        resolve = done
      }),
    )
    const opening = renderDialog(appScope)
    await screen.findByRole('table', { busy: true })
    expect(screen.queryByText(/App limit/)).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
    ).toBeDisabled()
    await act(async () => resolve())
    await opening
    expect(await screen.findByText('App limit 10')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
    ).toBeEnabled()
  })

  it('masks app keys visually while copying the complete value', async () => {
    const user = userEvent.setup()
    apiMocks.appKeys = [
      {
        id: 'app-key-1',
        token: 'app-secret-token-123456789',
        type: 'app',
        created_at: 1,
      },
    ]

    await renderDialog(appScope)

    expect(await screen.findByText('app-s...6789')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.copy' }))
    expect(await navigator.clipboard.readText()).toBe('app-secret-token-123456789')
    expect(apiMocks.listApp).toHaveBeenCalledWith({
      params: { resource_id: 'app-123' },
    })
  })

  it('loads and renders workspace dataset API keys', async () => {
    apiMocks.datasetKeys = [
      {
        id: 'dataset-key-1',
        token: 'datas...6789',
        type: 'dataset',
        created_at: 1,
      },
    ]

    await renderDialog(datasetScope)

    expect(await screen.findByText('datas...6789')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'common.operation.copy' })).not.toBeInTheDocument()
    expect(apiMocks.listDataset).toHaveBeenCalled()
    // Dataset keys surface their knowledge-base scope; a key without dataset_ids reads
    // as scoped to all knowledge bases.
    expect(
      screen.getByRole('columnheader', { name: 'appApi.apiKeyModal.scope' }),
    ).toBeInTheDocument()
    expect(screen.getByText('appApi.apiKeyModal.scopeAllDatasets')).toBeInTheDocument()
  })

  it('creates an app API key through the generated mutation input', async () => {
    const user = userEvent.setup()
    await renderDialog(appScope)

    await user.click(screen.getByText('appApi.apiKeyModal.createNewSecretKey'))

    await waitFor(() => {
      expect(apiMocks.createApp).toHaveBeenCalledWith({
        params: { resource_id: 'app-123' },
      })
    })
    expect(
      await screen.findByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' }),
    ).toHaveValue('new-app-token-123')
    expect(
      screen.getByRole('dialog', { name: 'appApi.apiKeyModal.createdTitle' }),
    ).toHaveAccessibleDescription('appApi.apiKeyModal.generateTips')
  })

  it('creates an all-knowledge key and requires acknowledgement of its secret', async () => {
    const user = userEvent.setup()
    await renderDialog(datasetScope)
    const create = screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' })
    await user.click(create)
    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
    const result = await screen.findByRole('dialog', {
      name: 'appApi.apiKeyModal.createdTitle',
    })
    expect(apiMocks.createDataset).toHaveBeenCalledWith({
      body: { dataset_ids: [], knowledge_space_ids: [] },
    })
    expect(result).toHaveAccessibleDescription('appApi.apiKeyModal.revealOnceTips')
    const secret = within(result).getByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' })
    expect(secret).toHaveValue('new-dataset-token-123')
    const copy = within(result).getByRole('button', { name: 'common.operation.copy' })
    await waitFor(() => expect(copy).toHaveFocus())
    await user.keyboard('{Enter}')
    expect(await navigator.clipboard.readText()).toBe('new-dataset-token-123')
    expect(
      within(result).queryByRole('button', { name: 'common.operation.close' }),
    ).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(result).toBeInTheDocument()
    await user.click(within(result).getByRole('button', { name: 'appApi.apiKeyModal.saved' }))
    await waitFor(() => expect(result).not.toBeInTheDocument())
    expect(create).toHaveFocus()
  })

  it('searches for a knowledge base and creates a key scoped to the selection', async () => {
    const user = userEvent.setup()
    await renderDialog(datasetScope)

    await user.click(screen.getByText('appApi.apiKeyModal.createNewSecretKey'))
    await user.click(await screen.findByRole('radio', { name: /scopeSpecificDatasets/ }))
    expect(screen.getByRole('button', { name: 'common.operation.create' })).toBeDisabled()
    const pickerInput = screen.getByRole('combobox', {
      name: 'appApi.apiKeyModal.selectedKnowledgeBases',
    })
    await user.click(pickerInput)
    await user.type(pickerInput, 'engineering')

    const engineeringOption = await screen.findByRole('option', { name: 'Engineering' })
    expect(screen.queryByRole('option', { name: 'Support' })).not.toBeInTheDocument()
    await user.click(engineeringOption)
    expect(pickerInput).toHaveValue('')
    expect(
      screen.getByRole('button', { name: 'common.operation.remove Engineering' }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.create' }))

    await waitFor(() => {
      expect(apiMocks.createDataset).toHaveBeenCalledWith({
        body: { dataset_ids: ['engineering'], knowledge_space_ids: [] },
      })
    })
    expect(
      await screen.findByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' }),
    ).toHaveValue('new-dataset-token-123')
  })

  it('loads environment-scoped keys without requesting built-in app keys', async () => {
    apiMocks.environmentKeys = [
      {
        id: 'environment-key-1',
        token: 'env-existing-secret-key-abcdefghijklmnopqrst',
        type: 'api',
        created_at: 1,
      },
    ]

    await renderDialog(environmentScope)

    expect(await screen.findByText('env-e...qrst')).toBeInTheDocument()
    expect(apiMocks.listEnvironment).toHaveBeenCalledWith({
      params: {
        app_id: 'app-123',
        environment_id: 'staging',
      },
    })
    expect(apiMocks.listApp).not.toHaveBeenCalled()
  })

  it('creates an environment-scoped API key', async () => {
    const user = userEvent.setup()
    await renderDialog(environmentScope)

    await user.click(screen.getByText('appApi.apiKeyModal.createNewSecretKey'))

    await waitFor(() => {
      expect(apiMocks.createEnvironment).toHaveBeenCalledWith({
        params: {
          app_id: 'app-123',
          environment_id: 'staging',
        },
      })
    })
    expect(
      await screen.findByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' }),
    ).toHaveValue('env-created-secret-key-abcdefghijklmnopqrst')
  })

  it.each(['cancel', 'escape'] as const)(
    'cancels deletion with %s without closing key management, then targets another key',
    async (dismiss) => {
      const user = userEvent.setup()
      apiMocks.appKeys = [
        { id: 'first', token: 'app-first', type: 'app', created_at: 1 },
        { id: 'second', token: 'app-second', type: 'app', created_at: 1 },
      ]
      await renderDialog(appScope)
      const firstTrigger = screen.getByRole('button', {
        name: 'common.operation.delete app-f...irst',
      })
      await user.click(firstTrigger)
      const dialog = await screen.findByRole('alertdialog', {
        name: 'appApi.actionMsg.deleteConfirmTitle',
      })
      expect(dialog).toHaveAccessibleDescription('app-f...irst appApi.actionMsg.deleteConfirmTips')

      if (dismiss === 'cancel')
        await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
      else await user.keyboard('{Escape}')

      await waitFor(() => expect(dialog).not.toBeInTheDocument())
      expect(firstTrigger).toHaveFocus()
      expect(
        screen.getByRole('dialog', { name: 'appApi.apiKeyModal.apiSecretKey' }),
      ).toBeInTheDocument()
      expect(apiMocks.deleteApp).not.toHaveBeenCalled()

      await confirmKeyDeletion('common.operation.delete app-s...cond')
      await waitFor(() =>
        expect(apiMocks.deleteApp).toHaveBeenCalledWith({
          params: { resource_id: 'app-123', api_key_id: 'second' },
        }),
      )
    },
  )

  it.each([
    {
      scope: appScope,
      keys: 'appKeys',
      remove: 'deleteApp',
      list: 'listApp',
      params: { resource_id: 'app-123', api_key_id: 'key-1' },
    },
    {
      scope: datasetScope,
      keys: 'datasetKeys',
      remove: 'deleteDataset',
      list: 'listDataset',
      params: { api_key_id: 'key-1' },
    },
    {
      scope: environmentScope,
      keys: 'environmentKeys',
      remove: 'deleteEnvironment',
      list: 'listEnvironment',
      params: { app_id: 'app-123', environment_id: 'staging', api_key_id: 'key-1' },
    },
  ] as const)(
    'keeps $scope.type deletion pending, allows retry after failure, and refreshes after success',
    async ({ scope, keys, remove, list, params }) => {
      const user = userEvent.setup()
      apiMocks[keys] = [
        {
          id: 'key-1',
          token: scope.type === 'dataset' ? 'key-s...cret' : 'key-secret',
          type: 'api',
          created_at: 1,
        },
      ]
      let rejectDeletion!: (reason: Error) => void
      const request = new Promise<void>((_resolve, reject) => {
        rejectDeletion = reject
      })
      apiMocks[remove].mockReturnValueOnce(request)
      await renderDialog(scope)
      const manager = screen.getByRole('dialog', { name: 'appApi.apiKeyModal.apiSecretKey' })
      await confirmKeyDeletion('common.operation.delete key-s...cret')
      const dialog = screen.getByRole('alertdialog')
      const confirm = screen.getByRole('button', { name: 'common.operation.delete' })
      const cancel = screen.getByRole('button', { name: 'common.operation.cancel' })
      expect(confirm).toHaveAttribute('aria-disabled', 'true')
      expect(cancel).toBeDisabled()
      await user.click(confirm)
      await user.click(cancel)
      await user.keyboard('{Escape}')
      expect(dialog).toBeInTheDocument()
      expect(manager).toBeInTheDocument()
      expect(apiMocks[remove]).toHaveBeenCalledExactlyOnceWith({ params })

      await act(async () => rejectDeletion(new Error('Deletion failed')))
      await waitFor(() => expect(cancel).toBeEnabled())
      expect(dialog).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'common.operation.delete' })).not.toHaveAttribute(
        'aria-disabled',
        'true',
      )

      apiMocks[remove].mockImplementationOnce(async () => {
        apiMocks[keys] = []
      })
      const previousFetches = apiMocks[list].mock.calls.length
      await user.click(confirm)
      await waitFor(() => expect(dialog).not.toBeInTheDocument())
      await waitFor(() => expect(apiMocks[list].mock.calls.length).toBeGreaterThan(previousFetches))
      expect(
        screen.queryByRole('button', { name: 'common.operation.delete key-s...cret' }),
      ).not.toBeInTheDocument()
      expect(screen.getByRole('dialog')).toBeInTheDocument()
      await waitFor(() =>
        expect(
          screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
        ).toHaveFocus(),
      )
      expect(apiMocks[remove]).toHaveBeenCalledTimes(2)
    },
  )

  it('exposes an accessible close button', async () => {
    await renderDialog(datasetScope)
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })
  it.each([
    { scope: appScope, keys: 'appKeys' },
    { scope: datasetScope, keys: 'datasetKeys' },
  ] as const)(
    'keeps the create action discoverable at the $scope.type limit and enables it after deletion',
    async ({ scope, keys }) => {
      const user = userEvent.setup()
      apiMocks[keys] = Array.from({ length: 10 }, (_, index) => ({
        id: `key-${index}`,
        token: `app-key-${index}`,
        type: 'app',
        created_at: 1,
      }))
      await renderDialog(scope)
      const create = screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' })
      expect(create).toHaveAttribute('aria-disabled', 'true')
      expect(create).not.toBeDisabled()
      expect(create).toHaveAccessibleDescription(/appApi.apiKeyModal.keyLimitReached/)
      act(() => create.focus())
      await user.keyboard('{Enter}')
      await user.click(create)
      expect(apiMocks.createApp).not.toHaveBeenCalled()
      expect(apiMocks.createDataset).not.toHaveBeenCalled()
      expect(
        screen.queryByRole('dialog', { name: 'appApi.apiKeyModal.addTitle' }),
      ).not.toBeInTheDocument()
      const remove = scope.type === 'app' ? apiMocks.deleteApp : apiMocks.deleteDataset
      remove.mockImplementationOnce(async () => {
        apiMocks[keys] = apiMocks[keys].slice(1)
      })
      await user.click(screen.getByRole('button', { name: 'common.operation.delete app-k...ey-0' }))
      await user.click(await screen.findByRole('button', { name: 'common.operation.delete' }))
      await waitFor(() => expect(create).not.toHaveAttribute('aria-disabled', 'true'))
    },
  )

  it('does not dismiss management while creating a secret', async () => {
    const user = userEvent.setup()
    let resolve!: (value: { token: string }) => void
    apiMocks.createApp.mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    await renderDialog(appScope)
    await user.click(screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }))
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    expect(
      screen.getByRole('dialog', { name: 'appApi.apiKeyModal.apiSecretKey' }),
    ).toBeInTheDocument()
    await act(async () => resolve({ token: 'created-secret' }))
    expect(
      await screen.findByRole('textbox', { name: 'appApi.apiKeyModal.secretKey' }),
    ).toHaveValue('created-secret')
  })

  it('blocks creation after a list failure and recovers through retry', async () => {
    apiMocks.listApp.mockRejectedValueOnce(new Error('List failed'))
    const user = userEvent.setup()
    await renderDialog(appScope)
    expect(
      screen.queryByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('appApi.apiKeyModal.emptyState')).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'common.operation.retry' }))
    expect(
      await screen.findByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
    ).toBeEnabled()
    expect(screen.getByText('appApi.apiKeyModal.emptyState')).toBeInTheDocument()
  })

  it.each([appScope, datasetScope])(
    'refreshes $type limits after the server rejects stale capacity',
    async (scope) => {
      const user = userEvent.setup()
      apiMocks.maxKeys = 1000
      await renderDialog(scope)
      const create = scope.type === 'app' ? apiMocks.createApp : apiMocks.createDataset
      create.mockImplementationOnce(async () => {
        apiMocks.maxKeys = 3
        const keys = Array.from({ length: 3 }, (_, i) => ({
          id: `key-${i}`,
          token: `token-${i}`,
          type: scope.type,
        }))
        if (scope.type === 'app') apiMocks.appKeys = keys
        else apiMocks.datasetKeys = keys
        throw Object.assign(new Error('Limit exceeded'), { code: 'max_keys_exceeded', status: 400 })
      })
      await user.click(
        screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
      )
      if (scope.type === 'dataset')
        await user.click(screen.getByRole('button', { name: 'common.operation.create' }))
      await waitFor(() => {
        const button = screen.getByRole('button', {
          name:
            scope.type === 'dataset'
              ? 'common.operation.create'
              : 'appApi.apiKeyModal.createNewSecretKey',
        })
        const disabled =
          scope.type === 'dataset'
            ? button.hasAttribute('disabled')
            : button.getAttribute('aria-disabled') === 'true'
        expect(disabled).toBe(true)
      })
      if (scope.type === 'dataset')
        await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
      await waitFor(() =>
        expect(
          screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
        ).toHaveAttribute('aria-disabled', 'true'),
      )
      expect(
        screen.queryByRole('dialog', { name: 'appApi.apiKeyModal.createdTitle' }),
      ).not.toBeInTheDocument()
    },
  )

  it('refreshes on reopen and blocks creation after a background error until retry', async () => {
    const user = userEvent.setup()
    await renderDialog(appScope)
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    apiMocks.listApp.mockRejectedValueOnce(new Error('Background failed'))
    await user.click(screen.getByRole('button', { name: /^appApi.apiKeyModal.apiSecretKey/ }))
    await screen.findByRole('button', { name: 'common.operation.retry' })
    expect(
      screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
    ).toHaveAttribute('aria-disabled', 'true')
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' }),
      ).not.toHaveAttribute('aria-disabled', 'true'),
    )
  })

  it('starts a fresh knowledge scope selection after cancelling and reopening', async () => {
    const user = userEvent.setup()
    await renderDialog(datasetScope)
    const create = screen.getByRole('button', { name: 'appApi.apiKeyModal.createNewSecretKey' })
    await user.click(create)
    await user.click(await screen.findByRole('radio', { name: /scopeSpecificDatasets/ }))
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'appApi.apiKeyModal.addTitle' }),
      ).not.toBeInTheDocument(),
    )
    await user.click(create)
    expect(await screen.findByRole('radio', { name: /scopeAllDatasets/ })).toBeChecked()
    expect(screen.getByRole('button', { name: 'common.operation.create' })).toBeEnabled()
  })
})
