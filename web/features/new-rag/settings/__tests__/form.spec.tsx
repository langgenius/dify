import { notifyManager } from '@tanstack/query-core'
import type {
  KnowledgeFsExternalAccessPayload,
  KnowledgeFsExternalAccessResponse,
  KnowledgeFsMembersReplacePayload,
  KnowledgeFsPermissionResponse,
  KnowledgeFsProfileMigrationResponse,
  KnowledgeFsSettingsPayload,
  KnowledgeFsSettingsResponse,
  KnowledgeFsSpaceDetailResponse,
  KnowledgeFsSpaceUpdatePayload,
  KnowledgeFsTechnicalSummary,
} from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { settings as settingsContract } from '@dify/contracts/api/console/knowledge-fs/orpc.gen'
import {
  zKnowledgeFsSettingsResponse,
  zKnowledgeFsSpaceDetailResponse,
} from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { useQuery } from '@tanstack/react-query'
import { act, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { consoleQuery } from '@/service/console'
import { validateDefinedErrors } from '@/service/console/defined-errors'
import { createHttpError } from '@/service/http-error'
import {
  createCatalogModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderConsoleWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { KnowledgeSettingsPage } from '../page'

vi.mock('@tanstack/react-virtual')

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, { interval: 1, ...options })

const navigation = createTestNavigation()
const renderConsole = createRouterTestRenderer(renderConsoleWithoutRouter, navigation)

const serviceMock = vi.hoisted(() => ({
  deleteSpace: vi.fn(),
  getFileScanPolicy: vi.fn(),
  getFileScanProviders: vi.fn(),
  getMigration: vi.fn(),
  getSpace: vi.fn(),
  getSpaces: vi.fn(),
  patchExternalAccess: vi.fn(),
  patchSettings: vi.fn(),
  patchSpace: vi.fn(),
  putFileScanPolicy: vi.fn(),
  replaceMembers: vi.fn(),
}))

const toastMock = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
}))

const knowledgeQueryMock = vi.hoisted(() => ({
  externalAccess: undefined as KnowledgeFsExternalAccessResponse | undefined,
  permissions: { data: [] } as { data: KnowledgeFsPermissionResponse[] },
  settings: undefined as KnowledgeFsSettingsResponse | undefined,
  space: undefined as KnowledgeFsSpaceDetailResponse | undefined,
}))

const membersQueryMock = vi.hoisted(() => ({ accounts: [] as AccountWithRoleResponse[] }))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const space = 'knowledgeFs.spaces.byControlSpaceId'
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'fileScan.providers.get': serviceMock.getFileScanProviders,
      'knowledgeFs.spaces.get': serviceMock.getSpaces,
      [`${space}.fileScanPolicy.get`]: serviceMock.getFileScanPolicy,
      [`${space}.fileScanPolicy.put`]: serviceMock.putFileScanPolicy,
      [`${space}.delete`]: serviceMock.deleteSpace,
      [`${space}.externalAccess.get`]: async () => knowledgeQueryMock.externalAccess,
      [`${space}.externalAccess.put`]: serviceMock.patchExternalAccess,
      [`${space}.get`]: () => serviceMock.getSpace(),
      [`${space}.members.put`]: serviceMock.replaceMembers,
      [`${space}.patch`]: serviceMock.patchSpace,
      [`${space}.permissions.get`]: async () => knowledgeQueryMock.permissions,
      [`${space}.settings.get`]: async () => knowledgeQueryMock.settings,
      [`${space}.settings.migrations.byMigrationId.get`]: serviceMock.getMigration,
      [`${space}.settings.patch`]: serviceMock.patchSettings,
      'workspaces.current.members.get': async () => ({ accounts: membersQueryMock.accounts }),
    }),
  }
})

vi.mock('@/app/notifications', () => ({
  toast: toastMock,
}))

const renderWithConsoleQuery = createNuqsTestRenderer(renderConsole)
const modelCatalog = [
  createModelCatalogFixture({
    provider: 'langgenius/openai/openai',
    models: [
      createCatalogModelFixture({ model: 'gpt-4o', label: { en_US: 'gpt-4o' } }),
      ...['text-embedding-3-large', 'text-embedding-3-small'].map((model) =>
        createCatalogModelFixture({
          model,
          label: { en_US: model },
          model_type: 'text-embedding',
        }),
      ),
    ],
  }),
  createModelCatalogFixture({
    provider: 'langgenius/openrouter/openrouter',
    label: { en_US: 'OpenRouter' },
    models: [
      createCatalogModelFixture({ model: 'openrouter/auto', label: { en_US: 'openrouter/auto' } }),
    ],
  }),
  createModelCatalogFixture({
    provider: 'langgenius/cohere/cohere',
    label: { en_US: 'Cohere' },
    models: ['rerank-english-v3.0', 'rerank-v3.5'].map((model) =>
      createCatalogModelFixture({
        model,
        label: { en_US: model },
        model_type: 'rerank',
      }),
    ),
  }),
]

async function chooseModel(user: ReturnType<typeof userEvent.setup>, model = 'openrouter/auto') {
  const picker = await screen.findByRole('dialog', { name: 'plugin.detailPanel.configureModel' })
  await user.click(within(picker).getByRole('button', { name: model }))
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'plugin.detailPanel.configureModel' }),
    ).not.toBeInTheDocument(),
  )
}

async function chooseIcon(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('radio', { name: 'app.iconPicker.color.pink' }))
  await user.click(screen.getByRole('gridcell', { name: 'Video camera' }))
  await user.click(screen.getByRole('button', { name: 'app.iconPicker.ok' }))
  await waitFor(() =>
    expect(
      screen.queryByRole('radio', { name: 'app.iconPicker.color.pink' }),
    ).not.toBeInTheDocument(),
  )
}

const space = {
  control_space_id: 'space-1',
  created_at: '2026-07-28T00:00:00Z',
  knowledge_space_id: 'knowledge-1',
  owner_account_id: 'owner-1',
  permission_keys: [
    'knowledge_space_access_config',
    'knowledge_space_delete',
    'knowledge_space_edit',
    'knowledge_space_read',
  ],
  resource_version: 3,
  state: 'active' as const,
  technical_status: 'available' as const,
  technical_summary: {
    description: 'Product documentation',
    document_count: 4,
    icon: '📷',
    knowledge_space_id: 'knowledge-1',
    name: 'Camera Technical Spec',
    revision: 3,
    slug: 'camera-technical-spec',
  },
  updated_at: '2026-07-28T00:00:00Z',
  visibility: 'only_me' as const,
} satisfies KnowledgeFsSpaceDetailResponse

const settings = {
  active_profile_available: true,
  active_profile_revisions: { embedding: 1, retrieval: 1 },
  capabilities: {
    deep: true,
    index: true,
    ingest: true,
    query: true,
    research: true,
    source_sync: true,
  },
  configuration_state: 'active' as const,
  embedding: {
    model: 'text-embedding-3-large',
    plugin_id: 'langgenius/openai',
    provider: 'langgenius/openai/openai',
  },
  retrieval: {
    default_mode: 'fast' as const,
    reasoning_model: {
      model: 'gpt-4o',
      plugin_id: 'langgenius/openai',
      provider: 'langgenius/openai/openai',
    },
    rerank: {
      enabled: true,
      model: {
        model: 'rerank-english-v3.0',
        pluginId: 'langgenius/cohere',
        provider: 'cohere',
      },
    },
    score_threshold: {
      enabled: false,
      stage: 'rerank' as const,
      value: 0.5,
    },
    top_k: 3,
  },
  issues: [],
  revision: 5,
} satisfies KnowledgeFsSettingsResponse

const externalAccess = {
  agent_enabled: true,
  mcp_enabled: true,
  personal_agent_enabled: true,
  revision: 2,
  service_api_enabled: true,
  workflow_enabled: true,
}

const spaceInput = { input: { params: { control_space_id: 'space-1' } } }
const spaceQuery = consoleQuery.knowledgeFs.spaces.byControlSpaceId
const queryKeys = {
  externalAccess: () => spaceQuery.externalAccess.get.queryKey(spaceInput),
  permissions: () => spaceQuery.permissions.get.queryKey(spaceInput),
  settings: () => spaceQuery.settings.get.queryKey(spaceInput),
  space: () => spaceQuery.get.queryKey(spaceInput),
  spacesList: (keyword: string) =>
    consoleQuery.knowledgeFs.spaces.get.queryKey({ input: { query: { query: keyword } } }),
}

/** Applies a server-side edit to the space summary, bumping its version like the API does. */
function updateSummary(
  current: KnowledgeFsSpaceDetailResponse,
  patch: Partial<KnowledgeFsTechnicalSummary>,
): KnowledgeFsSpaceDetailResponse {
  if (!current.technical_summary) throw new Error('The settings fixture always has a summary')
  return {
    ...current,
    resource_version: current.resource_version + 1,
    technical_summary: { ...current.technical_summary, ...patch },
  }
}

// Query data holds the contract's parsed output, so seeds go through the same schemas.
const seedSettings = (queryClient: QueryClient, data: KnowledgeFsSettingsResponse) =>
  queryClient.setQueryData(queryKeys.settings(), zKnowledgeFsSettingsResponse.parse(data))
const seedSpace = (queryClient: QueryClient, data: KnowledgeFsSpaceDetailResponse) =>
  queryClient.setQueryData(queryKeys.space(), zKnowledgeFsSpaceDetailResponse.parse(data))

const spacesListPage = () => ({
  data: [{ ...space, linked_apps: 0, tags: [] }],
  has_more: false,
  limit: 30,
  page: 1,
})

function KnowledgeSpaceList({ keyword }: { keyword: string }) {
  const { data } = useQuery(
    consoleQuery.knowledgeFs.spaces.get.queryOptions({
      input: { query: { query: keyword } },
    }),
  )
  return (
    <output aria-label={`Knowledge list: ${keyword || 'all'}`}>
      {data?.data.map((item) => item.technical_summary?.name).join(', ')}
    </output>
  )
}

async function renderForm({
  accountProfile = {},
  externalAccess: externalAccessOverride = externalAccess,
  fileScanEnabled = false,
  members = [],
  listKeywords = [],
  permissions = [],
  queryClient: queryClientOverride,
  settings: settingsOverride = settings,
  space: spaceOverride = space,
}: {
  accountProfile?: Partial<{
    avatar: string
    avatar_url: string | null
    email: string
    id: string
    is_password_set: boolean
    name: string
    timezone: string
  }>
  externalAccess?: typeof externalAccess
  fileScanEnabled?: boolean
  members?: AccountWithRoleResponse[]
  listKeywords?: string[]
  permissions?: KnowledgeFsPermissionResponse[]
  queryClient?: QueryClient
  settings?: KnowledgeFsSettingsResponse
  space?: KnowledgeFsSpaceDetailResponse
} = {}) {
  knowledgeQueryMock.externalAccess = externalAccessOverride
  knowledgeQueryMock.permissions = { data: permissions }
  knowledgeQueryMock.settings = settingsOverride
  knowledgeQueryMock.space = spaceOverride
  membersQueryMock.accounts = members
  const queryClient = queryClientOverride ?? createConsoleQueryClient()
  queryClient.setQueryData(queryKeys.externalAccess(), externalAccessOverride)
  queryClient.setQueryData(queryKeys.permissions(), { data: permissions })
  seedModelProviderQueries(queryClient, modelCatalog)
  queryClient.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'objects',
      label: 'Objects',
      items: [
        { emoji: '📷', label: 'Camera', version: 0.6 },
        { emoji: '📹', label: 'Video camera', version: 0.6 },
      ],
    },
  ])
  seedSettings(queryClient, settingsOverride)
  seedSpace(queryClient, spaceOverride)
  for (const keyword of listKeywords)
    queryClient.setQueryData(queryKeys.spacesList(keyword), spacesListPage())
  const view = renderWithConsoleQuery(
    <>
      <KnowledgeSettingsPage knowledgeSpaceId="space-1" />
      {listKeywords.map((keyword) => (
        <KnowledgeSpaceList key={keyword} keyword={keyword} />
      ))}
    </>,
    {
      accountProfile: {
        avatar: '',
        avatar_url: null,
        email: 'test@dify.ai',
        id: 'user-1',
        is_password_set: false,
        name: 'Test User',
        timezone: 'Asia/Shanghai',
        ...accountProfile,
      },
      // The form reads the workspace features to decide whether to offer the malware scan.
      features: { enable_file_scan: fileScanEnabled },
      queryClient,
    },
  )
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  return view
}

function acceptSettingsMigration(migration: KnowledgeFsProfileMigrationResponse) {
  const save = serviceMock.patchSettings.getMockImplementation()!
  serviceMock.patchSettings.mockImplementationOnce(async (...args) => ({
    ...(await save(...args)),
    migration,
  }))
}

function expectNoWrites() {
  expect(serviceMock.patchSpace).not.toHaveBeenCalled()
  expect(serviceMock.replaceMembers).not.toHaveBeenCalled()
  expect(serviceMock.patchExternalAccess).not.toHaveBeenCalled()
  expect(serviceMock.patchSettings).not.toHaveBeenCalled()
}

async function saveChanges(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }))
}

const teamMember = {
  avatar: '',
  avatar_url: null,
  email: 'member@example.com',
  id: 'member-1',
  name: 'Team Member',
  role: 'normal',
  roles: [],
  status: 'active',
} satisfies AccountWithRoleResponse

async function fillInput(
  user: ReturnType<typeof userEvent.setup>,
  element: HTMLElement,
  value: string,
) {
  await user.click(element)
  await user.paste(value)
}

async function editAllSettings(user: ReturnType<typeof userEvent.setup>) {
  const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
  const description = screen.getByRole('textbox', { name: 'datasetSettings.form.desc' })
  await user.clear(name)
  await fillInput(user, name, 'Draft camera specs')
  expectNoWrites()
  await user.clear(description)
  await fillInput(user, description, 'Draft documentation')
  expectNoWrites()
  await user.click(screen.getByRole('button', { name: 'datasetSettings.form.nameAndIcon' }))
  await chooseIcon(user)
  expectNoWrites()
  await user.click(screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }))
  const picker = screen.getByRole('dialog', { name: 'datasetSettings.form.permissions' })
  await user.click(
    within(picker).getByRole('radio', { name: 'datasetSettings.form.permissionsInvitedMembers' }),
  )
  await user.click(within(picker).getByRole('option', { name: /Team Member/ }))
  await user.keyboard('{Escape}')
  expectNoWrites()
  for (const name of ['knowledgeSpace.apiAgentAccess', 'knowledgeSettings.workflowAccess']) {
    await user.click(screen.getByRole('switch', { name }))
    expectNoWrites()
  }
  for (const [name, model] of [
    ['knowledgeSettings.settings.systemReasoningModelLabel', 'openrouter/auto'],
    ['modelProvider.modelProvider.rerankModel.key', 'rerank-v3.5'],
  ] as const) {
    await user.click(screen.getByRole('button', { name: new RegExp(name) }))
    await chooseModel(user, model)
    expectNoWrites()
  }
  await user.click(screen.getByText('knowledgeSpace.settings.retrievalMode.deep'))
  expectNoWrites()
  const topK = screen.getByRole('textbox', { name: 'knowledgeSpace.settings.topKLabel' })
  await user.clear(topK)
  await user.type(topK, '8')
  await user.tab()
  expectNoWrites()
  await user.click(screen.getByRole('switch', { name: 'appDebug.datasetConfig.score_threshold' }))
  const threshold = screen.getByRole('textbox', { name: 'appDebug.datasetConfig.score_threshold' })
  await user.clear(threshold)
  await user.type(threshold, '0.72')
  await user.tab()
  expectNoWrites()
  return { name, description, topK, threshold }
}

describe('KnowledgeSettingsPage workflows', () => {
  beforeEach(() => {
    Object.values(serviceMock).forEach((mock) => mock.mockReset())
    serviceMock.deleteSpace.mockResolvedValue(undefined)
    serviceMock.getSpace.mockImplementation(async () => knowledgeQueryMock.space)
    serviceMock.getSpaces.mockImplementation(async () => ({
      ...spacesListPage(),
      data: [{ ...knowledgeQueryMock.space!, linked_apps: 0, tags: [] }],
    }))
    serviceMock.patchExternalAccess.mockImplementation(
      async ({ body }: { body: KnowledgeFsExternalAccessPayload }) => {
        const current = knowledgeQueryMock.externalAccess!
        const saved = {
          ...current,
          ...body,
          personal_agent_enabled: body.personal_agent_enabled ?? current.personal_agent_enabled,
          revision: current.revision + 1,
        }
        knowledgeQueryMock.externalAccess = saved
        return saved
      },
    )
    serviceMock.patchSettings.mockImplementation(
      async ({ body }: { body: KnowledgeFsSettingsPayload }) => {
        const current = knowledgeQueryMock.settings!
        const saved: KnowledgeFsSettingsResponse = {
          ...current,
          embedding: body.embedding
            ? {
                model: body.embedding.model,
                plugin_id: body.embedding.pluginId,
                provider: body.embedding.provider,
              }
            : current.embedding,
          retrieval: body.retrieval
            ? {
                default_mode: body.retrieval.defaultMode,
                reasoning_model: {
                  model: body.retrieval.reasoningModel.model,
                  plugin_id: body.retrieval.reasoningModel.pluginId,
                  provider: body.retrieval.reasoningModel.provider,
                },
                rerank: body.retrieval.rerank,
                score_threshold: body.retrieval.scoreThreshold,
                top_k: body.retrieval.topK,
              }
            : current.retrieval,
          revision: current.revision + 1,
        }
        knowledgeQueryMock.settings = saved
        return { settings: saved }
      },
    )
    serviceMock.patchSpace.mockImplementation(
      async ({ body }: { body: KnowledgeFsSpaceUpdatePayload }) => {
        const current = knowledgeQueryMock.space!
        const { name, visibility, ...basic } = body
        const saved = {
          ...updateSummary(current, { ...basic, ...(name ? { name } : {}) }),
          visibility: visibility ?? current.visibility,
        }
        knowledgeQueryMock.space = saved
        return saved
      },
    )
    serviceMock.replaceMembers.mockImplementation(
      async ({ body }: { body: KnowledgeFsMembersReplacePayload }) => {
        const saved = {
          data: body.members.map((member) => ({ ...member, revision: 1, status: 'active' })),
        }
        knowledgeQueryMock.permissions = saved
        return saved
      },
    )
  })

  it.each([0, 20, 300])('keeps the saved name after notification delay %ims', async (delay) => {
    const user = userEvent.setup()
    await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(name)
    await user.type(name, 'Saved camera specs')
    notifyManager.setScheduler(cb => setTimeout(cb, delay))
    try {
      await saveChanges(user)
      await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
      await act(async () => {})
      expect(name).toHaveValue('Saved camera specs')
    }
    finally {
      notifyManager.setScheduler(cb => setTimeout(cb, 0))
    }
  })

  // spec: knowledge-space-settings/empty-name
  it('keeps save disabled and shows an inline error when the name is empty', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await user.tab()

    expect(nameInput).toHaveAttribute('aria-invalid', 'true')
    expect(nameInput).toHaveAccessibleDescription('knowledgeSettings.settings.nameRequired')
    expect(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    ).toBeDisabled()
  })

  describe('file security scan', () => {
    const policyOff = {
      enabled: false,
      provider_id: null,
      on_unavailable: 'block',
      on_unscannable: 'block',
    }
    const pageSaveButton = () =>
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' })

    async function renderFormWithFileScan() {
      serviceMock.getFileScanPolicy.mockResolvedValue(policyOff)
      serviceMock.getFileScanProviders.mockResolvedValue({
        data: [
          {
            id: 'scanner-1',
            name: 'Office scanner',
            provider_type: 'cloudmersive',
            config: {},
            credentials_set: { api_key: true },
            status: 'active',
            last_error: null,
            last_tested_at: null,
            created_at: 1_780_000_000,
            policy_count: 0,
          },
        ],
      })
      serviceMock.putFileScanPolicy.mockImplementation(
        async ({ body }: { body: typeof policyOff }) => body,
      )
      await renderForm({ fileScanEnabled: true })
      const enable = await screen.findByRole('switch', { name: 'fileScan.policy.enable' })
      await waitFor(() => expect(enable).toBeEnabled())
      return enable
    }

    it('saves the scan policy with the page Save button and has no button of its own', async () => {
      const user = userEvent.setup({ delay: null })
      const enable = await renderFormWithFileScan()
      expect(pageSaveButton()).toBeDisabled()

      await user.click(enable)
      expect(
        screen.queryByRole('button', { name: 'common.operation.save' }),
      ).not.toBeInTheDocument()
      expect(serviceMock.putFileScanPolicy).not.toHaveBeenCalled()

      // Scanning cannot be turned on without a scanner: nothing is sent.
      await user.click(pageSaveButton())
      expect(await screen.findByText('fileScan.policy.scannerRequired')).toBeInTheDocument()
      expect(toastMock.error).toHaveBeenCalledWith('fileScan.policy.scannerRequired')
      expect(serviceMock.putFileScanPolicy).not.toHaveBeenCalled()

      await user.click(screen.getByRole('combobox', { name: 'fileScan.policy.scanner' }))
      await user.click(await screen.findByRole('option', { name: /Office scanner/ }))
      await user.click(pageSaveButton())

      await waitFor(() => {
        expect(serviceMock.putFileScanPolicy).toHaveBeenCalledWith({
          body: { ...policyOff, enabled: true, provider_id: 'scanner-1' },
          params: { control_space_id: 'space-1' },
        })
      })
      await waitFor(() =>
        expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess'),
      )
      // Only the scan policy changed, so the other settings are not written.
      expectNoWrites()
    })

    it('stops the save and keeps the other changes when the scan policy is rejected', async () => {
      const user = userEvent.setup({ delay: null })
      const enable = await renderFormWithFileScan()
      serviceMock.putFileScanPolicy.mockRejectedValue(
        createHttpError(new Response(null, { status: 400 }), { code: 'bad_request' }),
      )

      const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
      await user.clear(nameInput)
      await fillInput(user, nameInput, 'Updated camera specs')
      await user.click(enable)
      await user.click(screen.getByRole('combobox', { name: 'fileScan.policy.scanner' }))
      await user.click(await screen.findByRole('option', { name: /Office scanner/ }))
      await user.click(pageSaveButton())

      await waitFor(() =>
        expect(toastMock.error).toHaveBeenCalledWith('fileScan.policy.saveFailed'),
      )
      expect(serviceMock.patchSpace).not.toHaveBeenCalled()
      expect(nameInput).toHaveValue('Updated camera specs')
      expect(pageSaveButton()).toBeEnabled()
    })

    it('shows the translated error code when the scan policy save fails', async () => {
      const user = userEvent.setup({ delay: null })
      const enable = await renderFormWithFileScan()
      serviceMock.putFileScanPolicy.mockRejectedValue(
        createHttpError(new Response(null, { status: 400 }), {
          code: 'invalid_input',
          message: 'Server says why',
        }),
      )

      await user.click(enable)
      await user.click(screen.getByRole('combobox', { name: 'fileScan.policy.scanner' }))
      await user.click(await screen.findByRole('option', { name: /Office scanner/ }))
      await user.click(pageSaveButton())

      await waitFor(() =>
        expect(toastMock.error).toHaveBeenCalledWith('requestErrors.code.invalid_input'),
      )
    })

    it('drops the scan policy changes on Cancel', async () => {
      const user = userEvent.setup({ delay: null })
      const enable = await renderFormWithFileScan()

      await user.click(enable)
      await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

      await waitFor(() => expect(enable).not.toBeChecked())
      expect(pageSaveButton()).toBeDisabled()
      expect(serviceMock.putFileScanPolicy).not.toHaveBeenCalled()
    })
  })

  it('saves a changed knowledge name through the generated space mutation', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Updated camera specs')
    const saveButton = screen.getByRole('button', {
      name: 'knowledgeSettings.settings.saveChanges',
    })
    await user.click(saveButton)

    await waitFor(() => {
      expect(serviceMock.patchSpace).toHaveBeenCalledWith({
        body: {
          name: 'Updated camera specs',
        },
        params: { control_space_id: 'space-1' },
      })
    })
    expect(serviceMock.patchSettings).not.toHaveBeenCalled()
    expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess')
  })

  it('refreshes every subscribed knowledge-space list variant after saving basic information', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({ listKeywords: ['', 'camera'] })
    for (const label of ['all', 'camera'])
      expect(screen.getByLabelText(`Knowledge list: ${label}`)).toHaveTextContent(
        'Camera Technical Spec',
      )

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Updated camera specs')
    await saveChanges(user)

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess'))
    await waitFor(() => {
      for (const label of ['all', 'camera'])
        expect(screen.getByLabelText(`Knowledge list: ${label}`)).toHaveTextContent(
          'Updated camera specs',
        )
    })
  })

  it('keeps fields locked while Cancel refreshes the saved server data', async () => {
    const user = userEvent.setup({ delay: null })
    let finishRefresh!: () => void
    const refreshPromise = new Promise<void>((resolve) => {
      finishRefresh = resolve
    })
    const queryClient = createConsoleQueryClient()
    serviceMock.getSpace.mockReturnValueOnce(refreshPromise.then(() => knowledgeQueryMock.space))
    await renderForm({ queryClient })

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Updated without conflict flash')
    await user.click(
      screen.getByRole('button', {
        name: 'common.operation.cancel',
      }),
    )

    await waitFor(() => expect(serviceMock.getSpace).toHaveBeenCalledOnce())
    expect(nameInput).toBeDisabled()
    finishRefresh()
    await waitFor(() => expect(nameInput).toBeEnabled())
    expect(nameInput).toHaveValue('Camera Technical Spec')
    expectNoWrites()
  })

  // spec: knowledge-space-settings/name-at-the-length-limit
  it('uses the 40-character knowledge name limit from the design contract', async () => {
    await renderForm()

    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.name' })).toHaveAttribute(
      'maxlength',
      '40',
    )
    expect(screen.queryByText('40 / 40')).not.toBeInTheDocument()
  })

  it('submits the settings form when Enter is pressed in the name field', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await user.type(nameInput, 'Updated by keyboard{Enter}')

    await waitFor(() => {
      expect(serviceMock.patchSpace).toHaveBeenCalledWith({
        body: { name: 'Updated by keyboard' },
        params: { control_space_id: 'space-1' },
      })
    })
  })

  // spec: knowledge-space-settings/only-the-description-changes
  it('does not submit an unchanged emoji icon when saving a description', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const descriptionInput = screen.getByRole('textbox', {
      name: 'datasetSettings.form.desc',
    })
    await user.clear(descriptionInput)
    await fillInput(user, descriptionInput, 'Updated product documentation')
    await user.click(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    )

    await waitFor(() => {
      expect(serviceMock.patchSpace).toHaveBeenCalledWith({
        body: {
          description: 'Updated product documentation',
        },
        params: { control_space_id: 'space-1' },
      })
    })
  })

  it('saves the selected emoji background style with the knowledge icon', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const iconButton = screen.getByRole('button', {
      name: 'datasetSettings.form.nameAndIcon',
    })
    await user.click(iconButton)
    await chooseIcon(user)

    await user.click(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    )

    await waitFor(() => {
      expect(serviceMock.patchSpace).toHaveBeenCalledWith({
        body: {
          icon: '📹',
          icon_background: '#FDF2FA',
        },
        params: { control_space_id: 'space-1' },
      })
    })
    await user.click(iconButton)
    expect(screen.getByRole('radio', { name: 'app.iconPicker.color.pink' })).toBeChecked()
    expect(
      screen.getByText('app.iconPicker.currentEmoji:{"emoji":"Video camera"}'),
    ).toBeInTheDocument()
  })

  it('restores a saved emoji background style from the space detail', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      space: {
        ...space,
        technical_summary: {
          ...space.technical_summary,
          icon_background: '#F3FEE7',
        },
      },
    })

    const iconButton = screen.getByRole('button', {
      name: 'datasetSettings.form.nameAndIcon',
    })
    await user.click(iconButton)
    expect(screen.getByRole('radio', { name: 'app.iconPicker.color.green' })).toBeChecked()
  })

  // spec: knowledge-space-settings/description-of-2-001-characters
  it('accepts 2000 description characters and blocks 2001 with a field error', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const descriptionInput = screen.getByRole('textbox', {
      name: 'datasetSettings.form.desc',
    })
    const saveButton = screen.getByRole('button', {
      name: 'knowledgeSettings.settings.saveChanges',
    })
    const invalidDescription = '知'.repeat(2001)
    await user.clear(descriptionInput)
    await user.paste(invalidDescription)

    expect(descriptionInput).toHaveValue(invalidDescription)
    expect(descriptionInput).toHaveAttribute('aria-invalid', 'true')
    expect(descriptionInput).toHaveAccessibleDescription(
      'workflow.chatVariable.modal.descriptionTooLong:{"maxLength":2000}',
    )
    expect(saveButton).toBeDisabled()
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()

    const boundaryDescription = '知'.repeat(2000)
    await user.clear(descriptionInput)
    await user.paste(`${boundaryDescription} `)
    expect(descriptionInput).toHaveAttribute('aria-invalid', 'true')
    expect(saveButton).toBeDisabled()
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()

    await user.clear(descriptionInput)
    await user.paste(boundaryDescription)
    expect(descriptionInput).not.toHaveAttribute('aria-invalid', 'true')
    expect(saveButton).toBeEnabled()
    await user.click(saveButton)

    await waitFor(() => expect(serviceMock.patchSpace).toHaveBeenCalledOnce())
    expect(serviceMock.patchSpace).toHaveBeenCalledWith({
      body: { description: boundaryDescription },
      params: { control_space_id: 'space-1' },
    })
  })

  // spec: knowledge-space-settings/api-access-is-turned-off
  it('disables API access directly and preserves unrelated channels', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    await user.click(screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchExternalAccess).toHaveBeenCalledWith({
        body: {
          personal_agent_enabled: true,
          agent_enabled: false,
          mcp_enabled: true,
          service_api_enabled: false,
          workflow_enabled: true,
        },
        params: { control_space_id: 'space-1' },
      })
    })
    expect(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    ).toBeDisabled()
    expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess')
  })

  it('keeps access channels submittable before the first model profile activates', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      settings: {
        ...settings,
        active_profile_available: false,
        active_profile_revisions: {},
        embedding: null,
        retrieval: null,
        configuration_state: 'setup-required',
        capabilities: {
          deep: false,
          index: false,
          ingest: true,
          query: false,
          research: false,
          source_sync: true,
        },
      },
    })

    const apiAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSpace.apiAgentAccess',
    })
    const workflowAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSettings.workflowAccess',
    })
    expect(apiAccessSwitch).not.toHaveAttribute('aria-disabled', 'true')
    expect(workflowAccessSwitch).not.toHaveAttribute('aria-disabled', 'true')
    expect(apiAccessSwitch).toHaveAccessibleDescription(
      'knowledgeSettings.settings.apiAccessDescription',
    )

    await user.click(apiAccessSwitch)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchExternalAccess).toHaveBeenCalledWith({
        body: {
          personal_agent_enabled: true,
          agent_enabled: false,
          mcp_enabled: true,
          service_api_enabled: false,
          workflow_enabled: true,
        },
        params: { control_space_id: 'space-1' },
      })
    })
    await waitFor(() => expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'false'))
    expect(apiAccessSwitch).not.toHaveAttribute('aria-disabled', 'true')
    expect(workflowAccessSwitch).not.toHaveAttribute('aria-disabled', 'true')

    expect(serviceMock.patchSettings).not.toHaveBeenCalled()
  })

  it('enables Workflow access independently and preserves API and MCP channels', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      externalAccess: {
        ...externalAccess,
        workflow_enabled: false,
        service_api_enabled: false,
      },
    })

    const workflowAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSettings.workflowAccess',
    })
    expect(workflowAccessSwitch).toHaveAttribute('aria-checked', 'false')
    expect(workflowAccessSwitch).toHaveAccessibleDescription(
      'knowledgeSettings.settings.workflowAccessDescription',
    )
    await user.click(workflowAccessSwitch)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchExternalAccess).toHaveBeenCalledWith({
        body: {
          personal_agent_enabled: true,
          agent_enabled: true,
          mcp_enabled: true,
          service_api_enabled: false,
          workflow_enabled: true,
        },
        params: { control_space_id: 'space-1' },
      })
    })
    await waitFor(() => expect(workflowAccessSwitch).toHaveAttribute('aria-checked', 'true'))
  })

  // spec: knowledge-space-settings/personal-agents-are-turned-off
  it('blocks personal agents for this knowledge base without touching the other channels', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const personalAgentSwitch = screen.getByRole('switch', {
      name: 'knowledgeSettings.settings.personalAgentLabel',
    })
    expect(personalAgentSwitch).toHaveAttribute('aria-checked', 'true')
    expect(personalAgentSwitch).toHaveAccessibleDescription(
      'knowledgeSettings.settings.personalAgentDescription',
    )
    await user.click(personalAgentSwitch)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchExternalAccess).toHaveBeenCalledWith({
        body: {
          agent_enabled: true,
          mcp_enabled: true,
          personal_agent_enabled: false,
          service_api_enabled: true,
          workflow_enabled: true,
        },
        params: { control_space_id: 'space-1' },
      })
    })
  })

  // spec: knowledge-space-settings/partially-enabled-api-access
  it('shows a partially enabled API channel as on and disables both channels directly', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      externalAccess: {
        ...externalAccess,
        agent_enabled: false,
        service_api_enabled: true,
      },
    })

    const apiAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSpace.apiAgentAccess',
    })
    expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'true')
    await user.click(apiAccessSwitch)
    expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'false')
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchExternalAccess).toHaveBeenCalledWith({
        body: {
          personal_agent_enabled: true,
          agent_enabled: false,
          mcp_enabled: true,
          service_api_enabled: false,
          workflow_enabled: true,
        },
        params: { control_space_id: 'space-1' },
      })
    })
  })

  it('keeps the Workflow access edit and shows an error toast after failure', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchExternalAccess.mockRejectedValueOnce(new Error('network error'))
    await renderForm({
      externalAccess: {
        ...externalAccess,
        workflow_enabled: false,
      },
    })

    const workflowAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSettings.workflowAccess',
    })
    await user.click(workflowAccessSwitch)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.settings.saveFailed'),
    )
    expect(workflowAccessSwitch).toHaveAttribute('aria-checked', 'true')
    await saveChanges(user)
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    expect(serviceMock.patchExternalAccess).toHaveBeenCalledTimes(2)
    expect(workflowAccessSwitch).toHaveAttribute('aria-checked', 'true')
  })

  // spec: knowledge-space-settings/saving-a-channel-change-fails
  it('keeps the API access edit and shows an error toast after failure', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchExternalAccess.mockRejectedValueOnce(new Error('network error'))
    await renderForm({
      externalAccess: {
        ...externalAccess,
        agent_enabled: false,
        service_api_enabled: false,
      },
    })

    const apiAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSpace.apiAgentAccess',
    })
    expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'false')
    await user.click(apiAccessSwitch)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.settings.saveFailed'),
    )
    expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'true')
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    expect(apiAccessSwitch).toHaveAttribute('aria-checked', 'false')
    expect(serviceMock.patchExternalAccess).toHaveBeenCalledOnce()
  })

  // spec: knowledge-spaces/the-typed-name-differs-in-case
  it('requires the exact knowledge name before deletion', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
    const dialog = await screen.findByRole('alertdialog')
    const confirmationInput = within(dialog).getByRole('textbox')
    expect(confirmationInput).toHaveFocus()
    const confirmButton = within(dialog).getByRole('button', {
      name: 'common.operation.confirm',
    })

    expect(confirmationInput).toHaveAttribute(
      'placeholder',
      'knowledgeSettings.settings.deleteConfirmInputPlaceholder',
    )
    expect(confirmButton).toBeDisabled()
    await user.type(confirmationInput, 'Camera')
    expect(confirmButton).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.fill' }))
    expect(confirmationInput).toHaveValue('Camera Technical Spec')
    await user.click(confirmButton)

    await waitFor(() => {
      expect(serviceMock.deleteSpace).toHaveBeenCalledWith({
        params: { control_space_id: 'space-1' },
      })
    })
    expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent')
  })

  // spec: knowledge-spaces/deletion-is-confirmed-from-settings
  it('refreshes subscribed knowledge-space lists after deletion and returns to knowledge', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.getSpaces.mockResolvedValue({ ...spacesListPage(), data: [] })
    await renderForm({ listKeywords: [''] })
    expect(screen.getByLabelText('Knowledge list: all')).toHaveTextContent('Camera Technical Spec')

    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
    const dialog = await screen.findByRole('alertdialog')
    await fillInput(user, within(dialog).getByRole('textbox'), 'Camera Technical Spec')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent'),
    )
    await waitFor(() => expect(screen.getByLabelText('Knowledge list: all')).toBeEmptyDOMElement())
  })

  // spec: knowledge-spaces/deletion-fails
  it('keeps a failed deletion inline and retries with the same confirmed name', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.deleteSpace.mockRejectedValueOnce(new Error('network error'))
    await renderForm()
    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.fill' }))
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('common.api.actionFailed')
    expect(within(dialog).getByRole('textbox')).toHaveValue('Camera Technical Spec')
    expect(navigation.router.replace).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent'),
    )
    expect(serviceMock.deleteSpace).toHaveBeenCalledTimes(2)
  })

  it('shows the translated error code when deletion fails', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.deleteSpace.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 400 }), {
        code: 'invalid_input',
        message: 'Server says why',
      }),
    )
    await renderForm()
    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.fill' }))
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'requestErrors.code.invalid_input',
    )
  })

  // spec: knowledge-spaces/dismissing-while-the-deletion-is-pending
  it('keeps the deletion dialog modal until the pending deletion settles', async () => {
    const user = userEvent.setup({ delay: null })
    let finishDeletion = () => {}
    serviceMock.deleteSpace.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finishDeletion = resolve
        }),
    )
    await renderForm()

    await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
    const dialog = await screen.findByRole('alertdialog')
    await fillInput(user, within(dialog).getByRole('textbox'), 'Camera Technical Spec')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
    await waitFor(() => expect(serviceMock.deleteSpace).toHaveBeenCalledOnce())

    const cancelButton = within(dialog).getByRole('button', { name: 'common.operation.cancel' })
    expect(cancelButton).toBeDisabled()
    await user.click(cancelButton)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(navigation.router.replace).not.toHaveBeenCalled()

    finishDeletion()
    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent'),
    )
  })

  it('keeps edits and shows a standard error toast after saving fails', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchSpace.mockRejectedValueOnce(new Error('network error'))
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Camera specs draft')
    const saveButton = screen.getByRole('button', {
      name: 'knowledgeSettings.settings.saveChanges',
    })
    await user.click(saveButton)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.settings.saveFailed'),
    )
    expect(nameInput).toHaveValue('Camera specs draft')
    expect(saveButton).toBeEnabled()

    await user.click(saveButton)
    await waitFor(() => expect(serviceMock.patchSpace).toHaveBeenCalledTimes(2))
    expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess')
  })

  it('shows the server message when reloading the settings on Cancel fails', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.type(nameInput, ' draft')
    serviceMock.getSpace.mockRejectedValue(
      createHttpError(new Response(null, { status: 400 }), { message: 'Server says why' }),
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith('Server says why'))
  })

  it('shows the server message when saving fails without a mapped error', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchSpace.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 400 }), { message: 'Server says why' }),
    )
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Camera specs draft')
    await user.click(screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }))

    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith('Server says why'))
  })

  // spec: knowledge-space-settings/retrieval-settings-are-rejected
  it('shows an error toast for a failed retrieval settings update without submitting basic info', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchSettings.mockRejectedValueOnce(new Error('settings unavailable'))
    await renderForm()

    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await chooseModel(user, 'openrouter/auto')

    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.settings.saveFailed'),
    )
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()
  })

  it('preserves compilation guidance through the generated contract and lets the selected model be saved again', async () => {
    const user = userEvent.setup({ delay: null })
    const failure = {
      code: 'KNOWLEDGE_SPACE_SETTINGS_COMPILATION_IN_PROGRESS',
      category: 'conflict',
      retryPolicy: 'manual',
      message: 'Private document processing detail must not become UI copy',
    }
    serviceMock.patchSettings.mockImplementationOnce(() =>
      validateDefinedErrors({ settings: settingsContract })({
        context: {},
        input: undefined,
        path: ['settings', 'patch'],
        next: () =>
          Promise.reject(
            createHttpError(new Response(null, { status: 409 }), {
              code: 'knowledge_fs_conflict',
              status: 409,
              message: failure.message,
              details: failure,
              failure,
            }),
          ),
      }),
    )
    await renderForm()
    const selector = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
    })
    await user.click(selector)
    await chooseModel(user)
    expectNoWrites()
    await saveChanges(user)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeErrors.settings.compilationInProgress',
    )
    expect(screen.getByRole('alert')).not.toHaveTextContent(failure.message)
    expect(selector).toHaveTextContent('openrouter/auto')
    expect(selector).toBeEnabled()
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeEnabled()
    expect(serviceMock.patchSettings).toHaveBeenCalledTimes(1)
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()

    await saveChanges(user)
    await waitFor(() => expect(serviceMock.patchSettings).toHaveBeenCalledTimes(2))
    expect(serviceMock.patchSettings).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({
        body: expect.objectContaining({
          retrieval: expect.objectContaining({
            reasoningModel: {
              model: 'openrouter/auto',
              pluginId: 'langgenius/openrouter',
              provider: 'openrouter',
            },
          }),
        }),
      }),
    )
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess')
  })

  // spec: knowledge-space-settings/another-member-saved-first
  it('requires an explicit reload on revision conflict before saving against the latest settings', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchSettings.mockRejectedValueOnce(
      new Response(
        JSON.stringify({
          failure: {
            code: 'KNOWLEDGE_SPACE_SETTINGS_REVISION_CONFLICT',
            category: 'conflict',
            retryPolicy: 'manual',
            message: 'private conflict details',
          },
        }),
        { status: 409 },
      ),
    )
    await renderForm()
    const selector = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
    })
    await user.click(selector)
    await chooseModel(user)
    expectNoWrites()
    await saveChanges(user)
    const reload = await screen.findByRole('button', {
      name: 'knowledgeSettings.settings.reloadLatest',
    })
    expect(selector).toBeDisabled()
    expect(selector).toHaveTextContent('openrouter/auto')
    await user.click(selector)
    expect(serviceMock.patchSettings).toHaveBeenCalledTimes(1)

    knowledgeQueryMock.settings = {
      ...settings,
      revision: 8,
      retrieval: { ...settings.retrieval, top_k: 7 },
    }
    await user.click(reload)
    await waitFor(() => expect(selector).toBeEnabled())
    expect(selector).not.toHaveTextContent('openrouter/auto')
    expect(serviceMock.patchSettings).toHaveBeenCalledTimes(1)
    await user.click(selector)
    await chooseModel(user)
    await saveChanges(user)
    await waitFor(() => expect(serviceMock.patchSettings).toHaveBeenCalledTimes(2))
    expect(serviceMock.patchSettings.mock.calls[1]?.[0].body).toMatchObject({
      expectedRevision: 8,
      retrieval: { topK: 7 },
    })
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()
  })

  it('reuses the legacy permission picker for modes, search, and member selection', async () => {
    const user = userEvent.setup({ delay: null })
    const owner = {
      avatar: '',
      avatar_url: null,
      email: 'owner@example.com',
      id: 'owner-1',
      name: 'Workspace owner',
      role: 'owner',
      roles: [],
      status: 'active',
    } satisfies AccountWithRoleResponse
    const member = {
      ...owner,
      email: 'member@example.com',
      id: 'member-1',
      name: 'Team Member',
      role: 'normal',
    } satisfies AccountWithRoleResponse
    await renderForm({
      members: [owner, member],
    })

    await user.click(
      screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    )
    const picker = screen.getByRole('dialog', { name: 'datasetSettings.form.permissions' })
    expect(
      within(picker).getByRole('radio', {
        name: 'datasetSettings.form.permissionsAllMember',
      }),
    ).toBeInTheDocument()
    await user.click(
      within(picker).getByRole('radio', {
        name: 'datasetSettings.form.permissionsInvitedMembers',
      }),
    )

    const search = within(picker).getByRole('combobox', { name: 'common.operation.search' })
    await user.type(search, 'team')
    expect(within(picker).getByRole('option', { name: /Team Member/ })).toBeInTheDocument()
    expect(
      within(picker).queryByRole('option', { name: /Workspace owner/ }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'common.operation.add' })).not.toBeInTheDocument()
  })

  // spec: knowledge-space-settings/selected-members-with-nobody-selected
  it('requires a non-owner member for partial access and disables save', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      accountProfile: {
        email: 'owner@example.com',
        id: 'owner-1',
        name: 'Workspace owner',
      },
    })

    await user.click(
      screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'datasetSettings.form.permissionsInvitedMembers',
      }),
    )

    const error = screen.getByRole('alert')
    const trigger = screen.getByRole('button', { name: /Workspace owner/ })
    expect(error).toHaveTextContent('knowledgeSettings.settings.membersRequired')
    expect(trigger).toHaveAttribute('aria-invalid', 'true')
    expect(trigger).toHaveAttribute('aria-describedby', error.id)
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
  })

  // spec: knowledge-space-settings/top-k-outside-the-range
  it('clamps retrieval values and shows their supported ranges', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const topKInput = screen.getByRole('textbox', {
      name: 'knowledgeSpace.settings.topKLabel',
    })
    const thresholdInput = screen.getByRole('textbox', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    expect(topKInput).toHaveAttribute('aria-roledescription', 'Number field')
    expect(thresholdInput).toHaveAttribute('aria-roledescription', 'Number field')
    expect(thresholdInput).toBeDisabled()
    expect(screen.getAllByRole('button', { name: 'Increment value' })).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: 'Decrement value' })).toHaveLength(2)

    await user.clear(topKInput)
    await user.type(topKInput, '99')
    await user.tab()

    expect(topKInput).toHaveValue('10')
    expect(screen.getByText('knowledgeSettings.settings.topKMinimum')).toBeInTheDocument()
    expect(screen.getByText('knowledgeSettings.settings.scoreRange')).toBeInTheDocument()
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(serviceMock.patchSettings).toHaveBeenCalledWith({
        body: {
          expectedRevision: 5,
          retrieval: expect.objectContaining({ topK: 10 }),
        },
        params: { control_space_id: 'space-1' },
      }),
    )
  })

  // spec: knowledge-space-settings/score-threshold
  it('clamps the score threshold to the standard field range', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      settings: {
        ...settings,
        retrieval: {
          ...settings.retrieval,
          score_threshold: {
            ...settings.retrieval.score_threshold,
            enabled: true,
          },
        },
      },
    })

    const thresholdInput = screen.getByRole('textbox', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    await user.clear(thresholdInput)
    await user.type(thresholdInput, '2')
    await user.tab()

    expect(thresholdInput).toHaveValue('1')
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(serviceMock.patchSettings).toHaveBeenCalledWith({
        body: {
          expectedRevision: 5,
          retrieval: expect.objectContaining({
            scoreThreshold: expect.objectContaining({ value: 1 }),
          }),
        },
        params: { control_space_id: 'space-1' },
      }),
    )
  })

  // spec: knowledge-space-settings/score-threshold
  it('adjusts Top K and the score threshold with their sliders', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const topKSlider = screen.getByRole('slider', { name: 'knowledgeSpace.settings.topKLabel' })
    const thresholdSlider = screen.getByRole('slider', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    const topKInput = screen.getByRole('textbox', { name: 'knowledgeSpace.settings.topKLabel' })
    const thresholdInput = screen.getByRole('textbox', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    expect(topKInput).toHaveValue('3')
    expect(thresholdInput).toHaveValue('0.5')
    expect(thresholdSlider).toBeDisabled()

    act(() => topKSlider.focus())
    await user.keyboard('{ArrowRight}')
    expect(topKInput).toHaveValue('4')

    const thresholdSwitch = screen.getByRole('switch', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    await user.click(thresholdSwitch)
    expect(thresholdSlider).toBeEnabled()
    act(() => thresholdSlider.focus())
    await user.keyboard('{ArrowRight}')
    expect(thresholdInput).toHaveValue('0.51')
    await user.keyboard('{PageUp}')
    expect(thresholdInput).toHaveValue('0.61')
    await user.click(thresholdSwitch)
    expect(thresholdSlider).toBeDisabled()

    await user.clear(topKInput)
    await user.type(topKInput, '8')
    await user.tab()
    expect(topKSlider).toHaveValue('8')
  })

  // spec: knowledge-space-settings/confirmed-change-is-only-staged
  // spec: knowledge-space-settings/embedding-model-changed-with-documents-present
  it('keeps a confirmed embedding model as a draft until the unified Save', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.embeddingModelLabel/,
      }),
    )
    await chooseModel(user, 'text-embedding-3-small')
    const dialog = await screen.findByRole('alertdialog')
    expect(serviceMock.patchSettings).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(serviceMock.patchSettings).toHaveBeenCalledWith({
        body: {
          embedding: {
            model: 'text-embedding-3-small',
            pluginId: 'langgenius/openai',
            provider: 'openai',
          },
          expectedRevision: 5,
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    ).toBeDisabled()
  })

  it('keeps the score threshold available in Fast and Deep because rerank is mandatory', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const thresholdSwitch = screen.getByRole('switch', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    expect(thresholdSwitch).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(thresholdSwitch)
    expect(thresholdSwitch).toHaveAttribute('aria-checked', 'true')

    await user.click(screen.getByText('knowledgeSpace.settings.retrievalMode.deep'))
    expect(thresholdSwitch).not.toHaveAttribute('aria-disabled', 'true')
    expect(thresholdSwitch).toHaveAttribute('aria-checked', 'true')
  })

  it('keeps a rejected score threshold draft and explains permission failures', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchSettings.mockRejectedValueOnce(
      new Response(
        JSON.stringify({
          code: 'knowledge_fs_access_denied',
          message: 'You do not have permission to perform this KnowledgeFS operation.',
          status: 403,
        }),
        { status: 403 },
      ),
    )
    await renderForm({
      settings: {
        ...settings,
        retrieval: {
          ...settings.retrieval,
          score_threshold: {
            ...settings.retrieval.score_threshold,
            enabled: true,
          },
        },
      },
    })

    const thresholdInput = screen.getByRole('textbox', {
      name: 'appDebug.datasetConfig.score_threshold',
    })
    await user.clear(thresholdInput)
    await user.type(thresholdInput, '0.72')
    await user.tab()
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.permissionRestricted'),
    )
    expect(thresholdInput).toHaveValue('0.72')
  })

  // spec: knowledge-space-settings/rerank-model-is-missing
  it('requires a rerank model for a legacy knowledge base and saves it as enabled', async () => {
    const user = userEvent.setup({ delay: null })
    acceptSettingsMigration({
      changed_kind: 'retrieval',
      checkpoint: 'queued',
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-rerank-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'queued',
      updated_at: '2026-07-28T00:00:00Z',
    })
    serviceMock.getMigration.mockResolvedValueOnce({
      changed_kind: 'retrieval',
      checkpoint: 'activated',
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-rerank-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'succeeded',
      updated_at: '2026-07-28T00:01:00Z',
    })
    await renderForm({
      settings: {
        ...settings,
        configuration_state: 'setup-required',
        retrieval: {
          ...settings.retrieval,
          rerank: { enabled: false, model: null },
        },
      },
    })

    expect(
      screen.queryByRole('switch', { name: /modelProvider\.modelProvider\.rerankModel\.key/ }),
    ).not.toBeInTheDocument()
    const rerankSelector = screen.getByRole('button', {
      name: /modelProvider\.modelProvider\.rerankModel\.key/,
    })
    expect(rerankSelector).toHaveAccessibleDescription(
      'knowledgeSettings.settings.rerankModelRequired',
    )
    await user.click(rerankSelector)
    await chooseModel(user, 'rerank-v3.5')
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => expect(serviceMock.patchSettings).toHaveBeenCalledOnce())
    expect(serviceMock.patchSettings).toHaveBeenCalledWith({
      body: {
        expectedRevision: 5,
        retrieval: expect.objectContaining({
          defaultMode: 'fast',
          reasoningModel: {
            model: 'gpt-4o',
            pluginId: 'langgenius/openai',
            provider: 'openai',
          },
          rerank: {
            enabled: true,
            model: {
              model: 'rerank-v3.5',
              pluginId: 'langgenius/cohere',
              provider: 'cohere',
            },
          },
          scoreThreshold: expect.objectContaining({ stage: 'rerank' }),
        }),
      },
      params: { control_space_id: 'space-1' },
    })
    expect(screen.queryByText('knowledgeSettings.settings.rerankModelRequired')).toBeNull()
    await waitFor(() => expect(serviceMock.getMigration).toHaveBeenCalledOnce())
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess'))
  })

  // spec: knowledge-space-settings/reloading-after-a-conflict
  it('blocks a stale draft after the server baseline changes and restores the latest value', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = await renderForm()
    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await user.type(nameInput, 'Version B')

    knowledgeQueryMock.space = {
      ...space,
      resource_version: space.resource_version + 1,
      technical_summary: { ...space.technical_summary, name: 'Version C' },
    }
    act(() => seedSpace(queryClient, knowledgeQueryMock.space!))
    expect(nameInput).toHaveValue('Version B')
    expect(await screen.findByRole('status')).toHaveTextContent(
      'knowledgeSettings.settings.serverConflict',
    )
    expect(
      screen.getByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    ).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

    expect(nameInput).toHaveValue('Version C')
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()
  })

  it('allows embedding and retrieval to be configured together during initial setup', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      settings: {
        active_profile_available: false,
        active_profile_revisions: {},
        capabilities: {
          deep: false,
          index: false,
          ingest: false,
          query: false,
          research: false,
          source_sync: false,
        },
        configuration_state: 'setup-required',
        embedding: null,
        issues: [
          { code: 'missing', field: 'embedding', retryable: false },
          { code: 'missing', field: 'reasoning', retryable: false },
          { code: 'missing', field: 'rerank', retryable: false },
        ],
        retrieval: null,
        revision: 1,
      },
      space: {
        ...space,
        technical_summary: {
          ...space.technical_summary,
          document_count: 0,
        },
      },
    })

    expect(screen.getByRole('status')).toHaveTextContent(
      'modelProvider.modelProvider.toBeConfigured',
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      'datasetSettings.form.embeddingModel · modelProvider.modelProvider.systemReasoningModel.key · modelProvider.modelProvider.rerankModel.key',
    )
    const reasoningSelector = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
    })
    expect(reasoningSelector).toHaveAccessibleDescription(
      'knowledgeSettings.settings.systemReasoningModelRequired',
    )
    const embeddingSelector = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.embeddingModelLabel/,
    })
    expect(embeddingSelector).toHaveAccessibleDescription(
      'knowledgeSettings.settings.embeddingModelRequired',
    )
    const rerankSelector = screen.getByRole('button', {
      name: /modelProvider\.modelProvider\.rerankModel\.key/,
    })
    expect(rerankSelector).toHaveAccessibleDescription(
      'knowledgeSettings.settings.rerankModelRequired',
    )
    expect(
      screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' }),
    ).not.toHaveAttribute('aria-disabled', 'true')
    expect(
      screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' }),
    ).not.toHaveAttribute('aria-disabled', 'true')

    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await chooseModel(user, 'openrouter/auto')
    expect(
      screen.queryByText('knowledgeSettings.settings.systemReasoningModelRequired'),
    ).not.toBeInTheDocument()
    expect(embeddingSelector).toBeEnabled()
    await user.click(embeddingSelector)
    await chooseModel(user, 'text-embedding-3-small')
    expect(
      screen.queryByText('knowledgeSettings.settings.embeddingModelRequired'),
    ).not.toBeInTheDocument()
    expect(serviceMock.patchSettings).not.toHaveBeenCalled()
    await user.click(rerankSelector)
    await chooseModel(user, 'rerank-v3.5')
    expect(
      screen.queryByText('knowledgeSettings.settings.rerankModelRequired'),
    ).not.toBeInTheDocument()

    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(serviceMock.patchSettings).toHaveBeenCalledWith({
        body: {
          embedding: expect.any(Object),
          expectedRevision: 1,
          retrieval: expect.any(Object),
        },
        params: { control_space_id: 'space-1' },
      }),
    )
  })

  it.each(['unavailable', 'binding_missing'] as const)(
    'does not show model setup warnings for an active configuration with a %s publication',
    async (code) => {
      await renderForm({
        settings: {
          ...settings,
          capabilities: {
            ...settings.capabilities,
            deep: false,
            query: false,
            research: false,
          },
          issues: [{ code, field: 'publication', retryable: code === 'unavailable' }],
        },
      })

      expect(screen.queryByRole('status')).not.toBeInTheDocument()
      expect(
        screen.getByRole('button', {
          name: /knowledgeSettings\.settings\.embeddingModelLabel/,
        }),
      ).toHaveTextContent(settings.embedding.model)
      expect(
        screen.getByRole('button', {
          name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
        }),
      ).toHaveTextContent(settings.retrieval.reasoning_model.model)
      expectNoWrites()
    },
  )

  // spec: knowledge-space-settings/a-replacement-model-fails-validation
  it('keeps active-profile controls enabled when a replacement candidate fails validation', async () => {
    await renderForm({
      settings: {
        ...settings,
        configuration_state: 'validation-failed',
        issues: [{ code: 'unavailable', field: 'embedding', retryable: false }],
      },
    })

    expect(
      screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' }),
    ).not.toHaveAttribute('aria-disabled', 'true')
    expect(
      screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' }),
    ).not.toHaveAttribute('aria-disabled', 'true')
  })

  // spec: knowledge-space-settings/complete-configuration-before-the-first-document
  it('keeps API access available without showing an idle pending-validation status', async () => {
    await renderForm({
      settings: {
        ...settings,
        configuration_state: 'pending-validation',
      },
    })

    const apiAccessSwitch = screen.getByRole('switch', {
      name: 'knowledgeSpace.apiAgentAccess',
    })

    expect(apiAccessSwitch).not.toHaveAttribute('aria-disabled', 'true')
    expect(apiAccessSwitch).toHaveAccessibleDescription(
      'knowledgeSettings.settings.apiAccessDescription',
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  // spec: knowledge-space-settings/model-validation-failed
  it('shows a recovery alert when initial model validation fails', async () => {
    await renderForm({
      settings: {
        ...settings,
        configuration_state: 'validation-failed',
        issues: [{ code: 'validation_failed', field: 'embedding', retryable: true }],
      },
    })

    expect(screen.getByRole('alert')).toHaveTextContent('common.api.actionFailed')
    expect(screen.getByRole('alert')).toHaveTextContent('datasetSettings.form.embeddingModel')
  })

  // spec: knowledge-space-settings/leaving-the-page-with-drafts
  it('does not protect unsaved changes from browser unload', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const nameInput = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(nameInput)
    await fillInput(user, nameInput, 'Unsaved camera specs')
    const event = new Event('beforeunload', { cancelable: true })
    globalThis.dispatchEvent(event)

    expect(event.defaultPrevented).toBe(false)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('normalizes split Knowledge FS provider identities for the model selector', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({
      settings: {
        ...settings,
        retrieval: {
          ...settings.retrieval,
          reasoning_model: {
            model: 'openrouter/auto',
            plugin_id: 'langgenius/openrouter',
            provider: 'openrouter',
          },
        },
      },
    })

    expect(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    ).toHaveTextContent('openrouter/auto')
    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    const picker = await screen.findByRole('dialog', { name: 'plugin.detailPanel.configureModel' })
    expect(within(picker).getByRole('button', { name: 'openrouter/auto' })).toHaveAttribute(
      'aria-current',
      'true',
    )
  })

  // spec: knowledge-space-settings/reasoning-model-is-changed
  it('changes the reasoning model without confirmation and saves its normalized provider only on Save', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()

    const selector = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
    })
    await user.click(selector)
    await chooseModel(user, 'openrouter/auto')

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(selector).toHaveTextContent('openrouter/auto')
    expect(selector).not.toHaveAccessibleDescription()
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => {
      expect(serviceMock.patchSettings).toHaveBeenCalledWith({
        body: {
          expectedRevision: 5,
          retrieval: expect.objectContaining({
            reasoningModel: {
              model: 'openrouter/auto',
              pluginId: 'langgenius/openrouter',
              provider: 'openrouter',
            },
          }),
        },
        params: { control_space_id: 'space-1' },
      })
    })
  })

  // spec: knowledge-space-settings/save-is-pending-during-the-rebuild
  it('waits for an active profile migration before reporting the settings as saved', async () => {
    const user = userEvent.setup({ delay: null })
    let resolveMigration!: (value: {
      changed_kind: 'retrieval'
      checkpoint: 'activated'
      created_at: string
      id: string
      knowledge_space_id: string
      rebuild_scope: 'clone-publication'
      run_state: 'succeeded'
      updated_at: string
    }) => void
    const migrationPromise = new Promise<Parameters<typeof resolveMigration>[0]>((resolve) => {
      resolveMigration = resolve
    })
    acceptSettingsMigration({
      changed_kind: 'retrieval',
      checkpoint: 'queued',
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'queued',
      updated_at: '2026-07-28T00:00:00Z',
    })
    serviceMock.getMigration.mockReturnValueOnce(migrationPromise)
    await renderForm()

    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await chooseModel(user, 'openrouter/auto')

    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => expect(serviceMock.getMigration).toHaveBeenCalledOnce())
    expect(screen.getByRole('button', { name: 'common.operation.cancel' })).toBeDisabled()
    expect(toastMock.success).not.toHaveBeenCalled()

    resolveMigration({
      changed_kind: 'retrieval',
      checkpoint: 'activated',
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'succeeded',
      updated_at: '2026-07-28T00:01:00Z',
    })

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess'))
    expect(screen.queryByText('common.operation.saving')).not.toBeInTheDocument()
  })

  // spec: knowledge-space-settings/re-index-fails
  it('shows an error toast when a durable profile migration fails', async () => {
    const user = userEvent.setup({ delay: null })
    acceptSettingsMigration({
      changed_kind: 'retrieval',
      checkpoint: 'evaluated',
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'running',
      updated_at: '2026-07-28T00:00:30Z',
    })
    serviceMock.getMigration.mockResolvedValueOnce({
      changed_kind: 'retrieval',
      checkpoint: 'evaluated',
      created_at: '2026-07-28T00:00:00Z',
      error_code: 'PROFILE_MIGRATION_EVALUATION_FAILED',
      id: 'migration-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication',
      run_state: 'failed',
      updated_at: '2026-07-28T00:01:00Z',
    })
    await renderForm()

    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await chooseModel(user, 'openrouter/auto')

    expectNoWrites()
    await saveChanges(user)

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith('knowledgeSpace.settings.saveFailed'),
    )
    expect(toastMock.success).not.toHaveBeenCalled()
  })

  // spec: knowledge-space-settings/several-sections-edited
  it('keeps every setting in draft and saves each changed resource once from the bottom action', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({ accountProfile: { id: 'owner-1' }, members: [teamMember] })
    const { name, description, topK, threshold } = await editAllSettings(user)
    const save = screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' })
    const cancel = screen.getByRole('button', { name: 'common.operation.cancel' })

    for (const content of [
      screen.getByRole('heading', { name: 'knowledgeSettings.settings.basicInfo' }),
      screen.getByRole('heading', { name: 'knowledgeSettings.settings.retrievalTitle' }),
      screen.getByRole('button', { name: 'common.operation.delete' }),
      threshold,
    ]) {
      expect(content.compareDocumentPosition(save) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0)
      expect(content.compareDocumentPosition(cancel) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0)
    }
    expect(
      screen.getAllByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toHaveLength(1)
    expectNoWrites()
    await user.click(save)

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    expect(serviceMock.patchSpace).toHaveBeenCalledExactlyOnceWith({
      body: {
        name: 'Draft camera specs',
        description: 'Draft documentation',
        icon: '📹',
        icon_background: '#FDF2FA',
        visibility: 'partial_members',
      },
      params: { control_space_id: 'space-1' },
    })
    expect(serviceMock.replaceMembers).toHaveBeenCalledExactlyOnceWith({
      body: { members: [{ account_id: 'member-1', role: 'viewer' }] },
      params: { control_space_id: 'space-1' },
    })
    expect(serviceMock.patchExternalAccess).toHaveBeenCalledExactlyOnceWith({
      body: {
        personal_agent_enabled: true,
        agent_enabled: false,
        service_api_enabled: false,
        workflow_enabled: false,
        mcp_enabled: true,
      },
      params: { control_space_id: 'space-1' },
    })
    expect(serviceMock.patchSettings).toHaveBeenCalledExactlyOnceWith({
      body: {
        expectedRevision: 5,
        retrieval: {
          defaultMode: 'deep',
          reasoningModel: {
            model: 'openrouter/auto',
            pluginId: 'langgenius/openrouter',
            provider: 'openrouter',
          },
          rerank: {
            enabled: true,
            model: {
              model: 'rerank-v3.5',
              pluginId: 'langgenius/cohere',
              provider: 'cohere',
            },
          },
          scoreThreshold: { enabled: true, stage: 'rerank', value: 0.72 },
          topK: 8,
        },
      },
      params: { control_space_id: 'space-1' },
    })
    expect(name).toHaveValue('Draft camera specs')
    expect(description).toHaveValue('Draft documentation')
    expect(topK).toHaveValue('8')
    expect(threshold).toHaveValue('0.72')
    expect(save).toBeDisabled()
  })

  // spec: knowledge-space-settings/cancel-discards-every-draft
  it('cancels basic, member, access, model and retrieval drafts together without writing', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm({ accountProfile: { id: 'owner-1' }, members: [teamMember] })
    const { name, description, topK, threshold } = await editAllSettings(user)
    await user.click(
      screen.getByRole('button', { name: /knowledgeSettings\.settings\.embeddingModelLabel/ }),
    )
    await chooseModel(user, 'text-embedding-3-small')
    const confirmation = await screen.findByRole('alertdialog')
    await user.click(within(confirmation).getByRole('button', { name: 'common.operation.confirm' }))
    expectNoWrites()

    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

    expect(name).toHaveValue('Camera Technical Spec')
    expect(description).toHaveValue('Product documentation')
    expect(topK).toHaveValue('3')
    expect(threshold).toHaveValue('0.5')
    expect(threshold).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    ).toHaveTextContent('gpt-4o')
    expect(
      screen.getByRole('button', { name: /knowledgeSettings\.settings\.embeddingModelLabel/ }),
    ).toHaveTextContent('text-embedding-3-large')
    expect(
      screen.getByRole('button', { name: /modelProvider\.modelProvider\.rerankModel\.key/ }),
    ).toHaveTextContent('rerank-english-v3.0')
    expect(screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
    expect(
      screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' }),
    ).toHaveAttribute('aria-checked', 'true')
    expect(
      screen.getByRole('switch', { name: 'appDebug.datasetConfig.score_threshold' }),
    ).toHaveAttribute('aria-checked', 'false')
    expect(
      screen.getByRole('button', { name: 'datasetSettings.form.nameAndIcon' }),
    ).toHaveTextContent('📷')
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
    expectNoWrites()
  })

  // spec: knowledge-space-settings/controls-while-saving
  it('locks every section until the whole save finishes', async () => {
    const user = userEvent.setup({ delay: null })
    let finishSave!: () => void
    const originalSave = serviceMock.patchSpace.getMockImplementation()!
    serviceMock.patchSpace.mockImplementationOnce(async (...args) => {
      await new Promise<void>((resolve) => {
        finishSave = resolve
      })
      return originalSave(...args)
    })
    await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(name)
    await fillInput(user, name, 'Saving camera specs')
    await user.click(screen.getByRole('button', { name: 'datasetSettings.form.nameAndIcon' }))
    expect(screen.getByRole('radio', { name: 'app.iconPicker.color.lightBlue' })).toBeChecked()
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(
        screen.queryByRole('radio', { name: 'app.iconPicker.color.lightBlue' }),
      ).not.toBeInTheDocument(),
    )
    await saveChanges(user)
    await waitFor(() => expect(serviceMock.patchSpace).toHaveBeenCalledOnce())

    for (const label of [
      'datasetSettings.form.name',
      'datasetSettings.form.desc',
      'knowledgeSpace.settings.topKLabel',
      'appDebug.datasetConfig.score_threshold',
    ])
      expect(screen.getByRole('textbox', { name: label })).toBeDisabled()
    for (const label of [
      'datasetSettings.form.nameAndIcon',
      'knowledgeSettings.settings.systemReasoningModelLabel',
      'knowledgeSettings.settings.embeddingModelLabel',
      'modelProvider.modelProvider.rerankModel.key',
      'common.operation.cancel',
      'common.operation.delete',
    ])
      expect(screen.getByRole('button', { name: new RegExp(label) })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    ).toBeDisabled()
    for (const label of [
      'knowledgeSpace.apiAgentAccess',
      'knowledgeSettings.workflowAccess',
      'appDebug.datasetConfig.score_threshold',
    ])
      expect(screen.getByRole('switch', { name: label })).toHaveAttribute('aria-disabled', 'true')
    await user.click(screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' }))
    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await user.click(screen.getByRole('button', { name: 'datasetSettings.form.nameAndIcon' }))
    expect(
      screen.queryByRole('radio', { name: 'app.iconPicker.color.pink' }),
    ).not.toBeInTheDocument()
    expect(serviceMock.patchExternalAccess).not.toHaveBeenCalled()
    expect(serviceMock.patchSettings).not.toHaveBeenCalled()
    expect(
      screen.getByRole('button', { name: 'datasetSettings.form.nameAndIcon' }),
    ).toHaveTextContent('📷')

    finishSave()
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    // The save lock test waits for the settled form. The transient snapshot is tracked separately.
    // https://github.com/langgenius/dify/issues/45658
    await waitFor(() => {
      const savedName = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
      expect(savedName).toBeEnabled()
      expect(savedName).toHaveValue('Saving camera specs')
    })
    expect(serviceMock.patchSpace).toHaveBeenCalledOnce()
  })

  it('preserves all local drafts on a retrieval refetch conflict and cancels to the latest snapshot', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    const topK = screen.getByRole('textbox', { name: 'knowledgeSpace.settings.topKLabel' })
    const workflow = screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' })
    await user.clear(name)
    await user.type(name, 'Local name')
    await user.click(workflow)
    await user.clear(topK)
    await user.type(topK, '8')
    await user.tab()
    knowledgeQueryMock.settings = {
      ...settings,
      revision: 8,
      retrieval: { ...settings.retrieval, top_k: 6 },
    }
    act(() => seedSettings(queryClient, knowledgeQueryMock.settings!))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'knowledgeSettings.settings.serverConflict',
    )
    expect(name).toHaveValue('Local name')
    expect(workflow).toHaveAttribute('aria-checked', 'false')
    expect(topK).toHaveValue('8')
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
    expectNoWrites()
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    expect(name).toHaveValue('Camera Technical Spec')
    expect(workflow).toHaveAttribute('aria-checked', 'true')
    expect(topK).toHaveValue('6')
    expectNoWrites()
  })

  // spec: knowledge-space-settings/order-of-a-save
  it('saves embedding first, waits for activation and uses the fresh revision for the remaining retrieval draft', async () => {
    const user = userEvent.setup({ delay: null })
    let finishMigration!: () => void
    const originalSave = serviceMock.patchSettings.getMockImplementation()!
    const migration = {
      changed_kind: 'embedding' as const,
      checkpoint: 'queued' as const,
      created_at: '2026-07-28T00:00:00Z',
      id: 'embedding-migration-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'full-vector-space' as const,
      run_state: 'queued' as const,
      updated_at: '2026-07-28T00:00:00Z',
    }
    serviceMock.patchSettings.mockImplementationOnce(async (...args) => ({
      ...(await originalSave(...args)),
      migration,
    }))
    serviceMock.getMigration.mockImplementationOnce(async () => {
      await new Promise<void>((resolve) => {
        finishMigration = resolve
      })
      knowledgeQueryMock.settings = {
        ...knowledgeQueryMock.settings!,
        revision: 9,
      }
      return { ...migration, checkpoint: 'activated', run_state: 'succeeded' }
    })
    await renderForm()
    await user.click(
      screen.getByRole('button', { name: /knowledgeSettings\.settings\.embeddingModelLabel/ }),
    )
    await chooseModel(user, 'text-embedding-3-small')
    const confirmation = await screen.findByRole('alertdialog')
    await user.click(within(confirmation).getByRole('button', { name: 'common.operation.confirm' }))
    expectNoWrites()
    await user.click(
      screen.getByRole('button', {
        name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
      }),
    )
    await chooseModel(user, 'openrouter/auto')
    const topK = screen.getByRole('textbox', { name: 'knowledgeSpace.settings.topKLabel' })
    await user.clear(topK)
    await user.type(topK, '8')
    await user.tab()
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => expect(serviceMock.getMigration).toHaveBeenCalledOnce())
    expect(serviceMock.patchSettings).toHaveBeenCalledExactlyOnceWith({
      body: {
        expectedRevision: 5,
        embedding: {
          model: 'text-embedding-3-small',
          pluginId: 'langgenius/openai',
          provider: 'openai',
        },
      },
      params: { control_space_id: 'space-1' },
    })
    expect(topK).toBeDisabled()
    expect(toastMock.success).not.toHaveBeenCalled()
    finishMigration()

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    expect(serviceMock.patchSettings).toHaveBeenCalledTimes(2)
    expect(serviceMock.patchSettings).toHaveBeenNthCalledWith(2, {
      body: {
        expectedRevision: 9,
        retrieval: expect.objectContaining({
          topK: 8,
          reasoningModel: {
            model: 'openrouter/auto',
            pluginId: 'langgenius/openrouter',
            provider: 'openrouter',
          },
        }),
      },
      params: { control_space_id: 'space-1' },
    })
    // The success toast fires when the save resolves; the form settles on the saved draft in a later render.
    await waitFor(() => {
      expect(topK).toHaveValue('8')
      expect(topK).toBeEnabled()
    })
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
  })

  // spec: knowledge-space-settings/a-later-step-fails
  it('retries only the unsaved resource after a partial save and keeps the desired draft', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.patchExternalAccess.mockImplementationOnce(async () => {
      knowledgeQueryMock.space = updateSummary(knowledgeQueryMock.space!, {
        description: 'Updated by another administrator',
      })
      throw new Error('access temporarily unavailable')
    })
    await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    const api = screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' })
    await user.clear(name)
    await fillInput(user, name, 'Saved before access failure')
    await user.click(api)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => expect(toastMock.error).toHaveBeenCalledOnce())
    expect(serviceMock.patchSpace).toHaveBeenCalledOnce()
    expect(serviceMock.patchExternalAccess).toHaveBeenCalledOnce()
    expect(name).toHaveValue('Saved before access failure')
    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.desc' })).toHaveValue(
      'Updated by another administrator',
    )
    expect(api).toHaveAttribute('aria-checked', 'false')
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeEnabled()
    await saveChanges(user)

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    expect(serviceMock.patchSpace).toHaveBeenCalledOnce()
    expect(serviceMock.patchExternalAccess).toHaveBeenCalledTimes(2)
    expect(name).toHaveValue('Saved before access failure')
    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.desc' })).toHaveValue(
      'Updated by another administrator',
    )
    expect(api).toHaveAttribute('aria-checked', 'false')
  })

  // spec: knowledge-space-settings/cancel-cannot-reach-the-server
  it('retains drafts when Cancel cannot refresh the saved data and discards them after a successful retry', async () => {
    const user = userEvent.setup({ delay: null })
    await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    await user.clear(name)
    await fillInput(user, name, 'Keep this draft until refresh succeeds')
    serviceMock.getSpace.mockRejectedValueOnce(new Error('refresh unavailable'))
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

    await waitFor(() => expect(toastMock.error).toHaveBeenCalledOnce())
    expect(name).toHaveValue('Keep this draft until refresh succeeds')
    expectNoWrites()
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(name).toHaveValue('Camera Technical Spec'))
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
    expectNoWrites()
  })

  // spec: knowledge-space-settings/background-refresh-without-a-real-change
  // spec: knowledge-space-settings/nothing-has-changed
  it('accepts a background refresh without conflict after every edit is restored to its saved value', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = await renderForm()
    const name = screen.getByRole('textbox', { name: 'datasetSettings.form.name' })
    const workflow = screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' })
    const topK = screen.getByRole('textbox', { name: 'knowledgeSpace.settings.topKLabel' })
    await user.clear(name)
    await fillInput(user, name, 'Temporary title')
    await user.click(workflow)
    await user.clear(topK)
    await user.type(topK, '8')
    await user.tab()
    await user.clear(name)
    await fillInput(user, name, 'Camera Technical Spec')
    await user.click(workflow)
    await user.clear(topK)
    await user.type(topK, '3')
    await user.tab()
    expectNoWrites()

    act(() => {
      seedSpace(queryClient, {
        ...space,
        resource_version: 4,
        technical_summary: { ...space.technical_summary, name: 'Latest server name' },
      })
      seedSettings(queryClient, {
        ...settings,
        revision: 6,
        retrieval: { ...settings.retrieval, top_k: 7 },
      })
    })
    await waitFor(() => expect(name).toHaveValue('Latest server name'))
    expect(topK).toHaveValue('7')
    expect(screen.queryByText('knowledgeSettings.settings.serverConflict')).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
    expectNoWrites()
  })

  it('retries observation of an accepted migration without submitting the settings mutation twice', async () => {
    const user = userEvent.setup({ delay: null })
    const migration = {
      changed_kind: 'retrieval' as const,
      checkpoint: 'queued' as const,
      created_at: '2026-07-28T00:00:00Z',
      id: 'migration-recover-1',
      knowledge_space_id: 'knowledge-1',
      rebuild_scope: 'clone-publication' as const,
      run_state: 'queued' as const,
      updated_at: '2026-07-28T00:00:00Z',
    }
    acceptSettingsMigration(migration)
    serviceMock.getMigration
      .mockRejectedValueOnce(new Error('migration poll interrupted'))
      .mockResolvedValueOnce({ ...migration, checkpoint: 'activated', run_state: 'succeeded' })
    await renderForm()
    const reasoning = screen.getByRole('button', {
      name: /knowledgeSettings\.settings\.systemReasoningModelLabel/,
    })
    await user.click(reasoning)
    await chooseModel(user)
    expectNoWrites()
    await saveChanges(user)

    await waitFor(() => expect(toastMock.error).toHaveBeenCalledOnce())
    expect(reasoning).toHaveTextContent('openrouter/auto')
    expect(serviceMock.patchSettings).toHaveBeenCalledOnce()
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeEnabled()
    await saveChanges(user)

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledOnce())
    expect(serviceMock.patchSettings).toHaveBeenCalledOnce()
    expect(serviceMock.getMigration).toHaveBeenCalledTimes(2)
    expect(serviceMock.getMigration).toHaveBeenLastCalledWith({
      params: { control_space_id: 'space-1', migration_id: 'migration-recover-1' },
    })
    expect(reasoning).toHaveTextContent('openrouter/auto')
    expect(
      screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }),
    ).toBeDisabled()
  })

  // spec: knowledge-space-settings/viewer-opens-settings
  it('fully locks the page for a view-only user', async () => {
    await renderForm({
      space: {
        ...space,
        permission_keys: ['knowledge_space_read'],
      },
    })

    expect(screen.getByText('knowledgeSpace.settings.viewOnly')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.name' })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    ).toBeDisabled()
    expect(screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(
      screen.getByRole('switch', { name: 'knowledgeSettings.workflowAccess' }),
    ).toHaveAttribute('aria-disabled', 'true')
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeSettings.settings.saveChanges',
      }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'common.operation.delete' }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-space-settings/member-who-may-only-configure-access
  it('lets an access-config-only user update members and external access', async () => {
    const user = userEvent.setup({ delay: null })
    const member = {
      avatar: '',
      avatar_url: null,
      email: 'member@example.com',
      id: 'member-1',
      name: 'Team Member',
      role: 'normal',
      roles: [],
      status: 'active',
    } satisfies AccountWithRoleResponse
    await renderForm({
      members: [member],
      space: {
        ...space,
        permission_keys: ['knowledge_space_access_config', 'knowledge_space_read'],
        visibility: 'partial_members',
      },
    })

    expect(screen.queryByText('knowledgeSpace.settings.viewOnly')).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.name' })).toBeDisabled()
    expect(
      screen.getByRole('switch', { name: 'knowledgeSpace.apiAgentAccess' }),
    ).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(screen.getByRole('button', { name: /Test User/ }))
    const picker = screen.getByRole('dialog', { name: 'datasetSettings.form.permissions' })
    expect(
      within(picker).getByRole('radio', {
        name: /datasetSettings\.form\.permissionsOnlyMe/,
      }),
    ).toBeDisabled()
    await user.click(within(picker).getByRole('option', { name: /Team Member/ }))
    await user.click(screen.getByRole('button', { name: 'knowledgeSettings.settings.saveChanges' }))

    await waitFor(() =>
      expect(serviceMock.replaceMembers).toHaveBeenCalledWith({
        body: { members: [{ account_id: 'member-1', role: 'viewer' }] },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(serviceMock.patchSpace).not.toHaveBeenCalled()
  })

  // spec: knowledge-space-settings/member-who-may-only-delete
  it('shows the destructive action to a delete-only user', async () => {
    await renderForm({
      space: {
        ...space,
        permission_keys: ['knowledge_space_delete', 'knowledge_space_read'],
      },
    })

    expect(screen.queryByText('knowledgeSpace.settings.viewOnly')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'common.operation.delete' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'datasetSettings.form.name' })).toBeDisabled()
  })
})
