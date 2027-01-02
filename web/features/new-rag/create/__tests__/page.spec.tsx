import { act, fireEvent, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import {
  createCatalogModelFixture,
  createDefaultModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { consoleQueryKey } from '@/test/console/operation-hooks'
import { createConsoleQueryClient, seedFeatures } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { CreateKnowledgePage } from '../page'

const navigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const serviceMock = vi.hoisted(() => ({
  create: vi.fn(),
  createCrawl: vi.fn(),
  createKfsSource: vi.fn(),
  getKfsSource: vi.fn(),
  getCrawlStatus: vi.fn(),
  cancelWebsitePreview: vi.fn(),
  getWebsitePreview: vi.fn(),
  previewInitialSource: vi.fn(),
  startWebsitePreview: vi.fn(),
  getDefaultModel: vi.fn(),
  getModels: vi.fn(),
  getSpace: vi.fn(),
  getSyncPolicy: vi.fn(),
  getWorkflow: vi.fn(),
  listConnections: vi.fn(),
  listMembers: vi.fn(),
  listProviders: vi.fn(),
  listWorkflowPages: vi.fn(),
  selectWorkflowPages: vi.fn(),
  startKfsCrawlPreview: vi.fn(),
  stageUpload: vi.fn(),
  discardUpload: vi.fn(),
  updateKfsSource: vi.fn(),
  updateSyncPolicy: vi.fn(),
  upload: vi.fn(),
}))

const datasourceQueryMock = vi.hoisted(() => ({
  auth: {
    data: { result: [] as Array<Record<string, unknown>> },
    error: null as Error | null,
    isPending: false,
    refetch: vi.fn(),
  },
  plugins: {
    data: [] as Array<Record<string, unknown>>,
    error: null as Error | null,
    isPending: false,
    refetch: vi.fn(),
  },
}))

const uploadQuotaMock = vi.hoisted(() => vi.fn())

vi.mock('../../upload/quota', () => ({
  getKnowledgeFsUploadQuotaFailure: uploadQuotaMock,
}))

const uploadPlanMock = vi.hoisted(() => ({
  plan: 'professional' as string | undefined,
}))

vi.mock('@/app/components/billing/upgrade-btn', () => ({
  default: ({ labelKey }: { labelKey: string }) => (
    <button type="button">{`billing.${labelKey}`}</button>
  ),
}))

const permissionStateMock = vi.hoisted(() => ({ keys: ['dataset.acl.access_config'] }))

const systemFeaturesStateMock = vi.hoisted(() => ({
  deploymentEdition: 'ENTERPRISE' as 'CLOUD' | 'ENTERPRISE',
  uploadEnabled: true,
  rbacEnabled: true,
}))
const server = vi.hoisted(() => ({ activity: 0, inflight: 0, reads: new Map<string, number>() }))

const workspaceMembers = [
  {
    id: 'account-1',
    name: 'Owner',
    email: 'owner@example.com',
    avatar_url: null,
    role: 'owner',
    status: 'active',
  },
  {
    id: 'account-2',
    name: 'Alice',
    email: 'alice@example.com',
    avatar_url: null,
    role: 'normal',
    status: 'active',
  },
]

vi.mock('@/context/workspace-state', async () => {
  const { createWorkspaceStateModuleMock } = await import('@/test/console/state-fixture')
  return createWorkspaceStateModuleMock(() => ({
    currentWorkspace: { id: 'workspace-123' },
  }))
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  const track = async <T,>(read: () => Promise<T> | T) => {
    server.activity += 1
    server.inflight += 1
    try {
      return await read()
    } finally {
      server.inflight -= 1
      server.activity += 1
    }
  }
  type Resource = {
    data: unknown
    error: Error | null | undefined
    isPending: boolean
    refetch: () => unknown
  }
  const datasource = (name: string, state: Resource) => () =>
    state.isPending
      ? new Promise<never>(() => {})
      : track(async () => {
          const reads = server.reads.get(name) ?? 0
          server.reads.set(name, reads + 1)
          if (reads > 0) await state.refetch()
          if (state.error) throw state.error
          return state.data
        })
  const space = 'knowledgeFs.spaces.byControlSpaceId'
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'knowledgeFs.sourceProviderPreview.jobs.byJobId.delete': serviceMock.cancelWebsitePreview,
      'knowledgeFs.sourceProviderPreview.jobs.byJobId.get': serviceMock.getWebsitePreview,
      'knowledgeFs.sourceProviderPreview.jobs.post': serviceMock.startWebsitePreview,
      'knowledgeFs.sourceProviderPreview.post': serviceMock.previewInitialSource,
      'knowledgeFs.spaces.post': serviceMock.create,
      [`${space}.documents.post`]: (input: never) => serviceMock.upload(input),
      [`${space}.get`]: serviceMock.getSpace,
      [`${space}.sourceConnections.get`]: serviceMock.listConnections,
      [`${space}.sourceProviders.get`]: serviceMock.listProviders,
      [`${space}.sourceWorkflows.byRunId.get`]: serviceMock.getWorkflow,
      [`${space}.sourceWorkflows.byRunId.pages.get`]: serviceMock.listWorkflowPages,
      [`${space}.sourceWorkflows.byRunId.selection.post`]: serviceMock.selectWorkflowPages,
      [`${space}.sources.bySourceId.crawlPreview.post`]: serviceMock.startKfsCrawlPreview,
      [`${space}.sources.bySourceId.get`]: serviceMock.getKfsSource,
      [`${space}.sources.bySourceId.patch`]: serviceMock.updateKfsSource,
      [`${space}.sources.bySourceId.syncPolicy.get`]: serviceMock.getSyncPolicy,
      [`${space}.sources.bySourceId.syncPolicy.put`]: serviceMock.updateSyncPolicy,
      [`${space}.sources.post`]: serviceMock.createKfsSource,
      'website.crawl.post': serviceMock.createCrawl,
      'website.crawl.status.byJobId.get': serviceMock.getCrawlStatus,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.defaultModel.get': (input) =>
        track(() => serviceMock.getDefaultModel(input)),
      'workspaces.current.models.modelTypes.byModelType.get': (input) =>
        track(() => serviceMock.getModels(input)),
      'auth.plugin.datasource.list.get': datasource('auth', datasourceQueryMock.auth),
      'features.get': () =>
        track(() => ({ billing: { subscription: { plan: uploadPlanMock.plan } } })),
      'rag.pipelines.datasourcePlugins.get': datasource('plugins', datasourceQueryMock.plugins),
      'workspaces.current.members.get': () => track(() => serviceMock.listMembers()),
    }),
  }
})

const firecrawlDatasourcePlugin = {
  declaration: {
    credentials_schema: [],
    datasources: [
      {
        description: { en_US: 'Firecrawl', zh_Hans: 'Firecrawl' },
        identity: {
          author: 'langgenius',
          label: { en_US: 'Firecrawl', zh_Hans: 'Firecrawl' },
          name: 'crawl',
          provider: 'firecrawl',
        },
        parameters: [],
      },
    ],
    identity: {
      author: 'langgenius',
      description: { en_US: 'Firecrawl', zh_Hans: 'Firecrawl' },
      icon: 'icon.svg',
      label: { en_US: 'Firecrawl', zh_Hans: 'Firecrawl' },
      name: 'firecrawl',
      tags: [],
    },
    provider_type: 'website_crawl',
  },
  is_authorized: true,
  plugin_id: 'langgenius/firecrawl_datasource',
  plugin_unique_identifier: 'langgenius/firecrawl_datasource:1.0.0@local',
  provider: 'firecrawl',
}

const firecrawlDatasourceAuth = {
  author: 'langgenius',
  credentials_list: [
    {
      avatar_url: '',
      credential: {},
      id: 'firecrawl-credential-1',
      is_default: true,
      name: 'Default Firecrawl',
      type: 'api-key',
    },
  ],
  description: { en_US: 'Firecrawl' },
  icon: 'icon.svg',
  label: { en_US: 'Firecrawl' },
  name: 'firecrawl',
  plugin_id: 'langgenius/firecrawl_datasource',
  plugin_unique_identifier: 'langgenius/firecrawl_datasource:1.0.0@local',
  provider: 'firecrawl',
}

const jinaDatasourcePlugin = {
  ...firecrawlDatasourcePlugin,
  declaration: {
    ...firecrawlDatasourcePlugin.declaration,
    identity: {
      ...firecrawlDatasourcePlugin.declaration.identity,
      label: { en_US: 'Jina Reader', zh_Hans: 'Jina Reader' },
      name: 'jinareader',
    },
  },
  plugin_id: 'langgenius/jina_datasource',
  plugin_unique_identifier: 'langgenius/jina_datasource:1.0.0@local',
  provider: 'jinareader',
}

const jinaDatasourceAuth = {
  ...firecrawlDatasourceAuth,
  credentials_list: [
    {
      ...firecrawlDatasourceAuth.credentials_list[0],
      id: 'jina-credential-1',
      name: 'Default Jina Reader',
    },
  ],
  label: { en_US: 'Jina Reader' },
  name: 'jinareader',
  plugin_id: 'langgenius/jina_datasource',
  plugin_unique_identifier: 'langgenius/jina_datasource:1.0.0@local',
  provider: 'jinareader',
}

const tavilyDatasourcePlugin = {
  ...firecrawlDatasourcePlugin,
  declaration: {
    ...firecrawlDatasourcePlugin.declaration,
    datasources: [
      {
        description: { en_US: 'Search and extract', zh_Hans: '搜索与提取' },
        identity: {
          author: 'langgenius',
          label: { en_US: 'Tavily', zh_Hans: 'Tavily' },
          name: 'search_extract',
          provider: 'tavily',
        },
        parameters: [
          {
            label: { en_US: 'Search query', zh_Hans: '搜索词' },
            name: 'query',
            required: true,
            type: 'string',
          },
          {
            default: 'basic',
            label: { en_US: 'Search depth', zh_Hans: '搜索深度' },
            name: 'search_depth',
            options: [
              { label: { en_US: 'Basic', zh_Hans: '基础' }, value: 'basic' },
              { label: { en_US: 'Advanced', zh_Hans: '高级' }, value: 'advanced' },
            ],
            type: 'select',
          },
        ],
      },
    ],
    identity: {
      ...firecrawlDatasourcePlugin.declaration.identity,
      label: { en_US: 'Tavily', zh_Hans: 'Tavily' },
      name: 'tavily',
    },
  },
  plugin_id: 'langgenius/tavily_datasource',
  plugin_unique_identifier: 'langgenius/tavily_datasource:1.0.0@local',
  provider: 'tavily',
}

const tavilyDatasourceAuth = {
  ...firecrawlDatasourceAuth,
  credentials_list: [
    {
      ...firecrawlDatasourceAuth.credentials_list[0],
      id: 'tavily-credential-1',
      name: 'Default Tavily',
    },
  ],
  label: { en_US: 'Tavily' },
  name: 'tavily',
  plugin_id: 'langgenius/tavily_datasource',
  plugin_unique_identifier: 'langgenius/tavily_datasource:1.0.0@local',
  provider: 'tavily',
}

const notionDatasourcePlugin = {
  ...firecrawlDatasourcePlugin,
  declaration: {
    ...firecrawlDatasourcePlugin.declaration,
    datasources: [
      {
        description: { en_US: 'Notion', zh_Hans: 'Notion' },
        identity: {
          author: 'langgenius',
          label: { en_US: 'Notion', zh_Hans: 'Notion' },
          name: 'notion',
          provider: 'notion',
        },
        parameters: [],
      },
    ],
    identity: {
      ...firecrawlDatasourcePlugin.declaration.identity,
      label: { en_US: 'Notion', zh_Hans: 'Notion' },
      name: 'notion',
    },
    provider_type: 'online_document',
  },
  plugin_id: 'langgenius/notion_datasource',
  plugin_unique_identifier: 'langgenius/notion_datasource:1.0.0@local',
  provider: 'notion',
}

const notionDatasourcePluginWithParameters = {
  ...notionDatasourcePlugin,
  declaration: {
    ...notionDatasourcePlugin.declaration,
    datasources: [
      {
        ...notionDatasourcePlugin.declaration.datasources[0],
        parameters: [
          {
            label: { en_US: 'Workspace', zh_Hans: '工作区' },
            name: 'workspace',
            required: true,
            type: 'string',
          },
        ],
      },
    ],
  },
}

const notionDatasourceAuth = {
  ...firecrawlDatasourceAuth,
  credentials_list: [
    {
      ...firecrawlDatasourceAuth.credentials_list[0],
      id: 'notion-credential-1',
      name: 'Default Notion',
    },
  ],
  label: { en_US: 'Notion' },
  name: 'notion',
  plugin_id: 'langgenius/notion_datasource',
  plugin_unique_identifier: 'langgenius/notion_datasource:1.0.0@local',
  provider: 'notion',
}

const githubDatasourcePlugin = {
  ...notionDatasourcePlugin,
  declaration: {
    ...notionDatasourcePlugin.declaration,
    datasources: [
      {
        ...notionDatasourcePlugin.declaration.datasources[0],
        identity: {
          ...notionDatasourcePlugin.declaration.datasources[0]?.identity,
          label: { en_US: 'GitHub Repository', zh_Hans: 'GitHub Repository' },
          name: 'github',
          provider: 'github',
        },
      },
    ],
    identity: {
      ...notionDatasourcePlugin.declaration.identity,
      label: { en_US: 'GitHub Repository', zh_Hans: 'GitHub Repository' },
      name: 'github',
    },
  },
  plugin_id: 'langgenius/github_datasource',
  plugin_unique_identifier: 'langgenius/github_datasource:0.4.12@local',
  provider: 'github',
}

const githubDatasourceAuth = {
  ...notionDatasourceAuth,
  credentials_list: [
    {
      ...notionDatasourceAuth.credentials_list[0],
      id: 'github-credential-1',
      name: 'GitHub token',
    },
  ],
  label: { en_US: 'GitHub Repository' },
  name: 'github',
  plugin_id: 'langgenius/github_datasource',
  plugin_unique_identifier: 'langgenius/github_datasource:0.4.12@local',
  provider: 'github',
}

const outlineDatasourcePlugin = {
  ...notionDatasourcePlugin,
  declaration: {
    ...notionDatasourcePlugin.declaration,
    datasources: [
      {
        ...notionDatasourcePlugin.declaration.datasources[0]!,
        description: { en_US: 'Outline', zh_Hans: 'Outline' },
        identity: {
          ...notionDatasourcePlugin.declaration.datasources[0]!.identity,
          label: { en_US: 'Outline', zh_Hans: 'Outline' },
          name: 'outline',
          provider: 'outline',
        },
      },
    ],
    identity: {
      ...notionDatasourcePlugin.declaration.identity,
      label: { en_US: 'Outline', zh_Hans: 'Outline' },
      name: 'outline',
    },
  },
  plugin_id: 'langgenius/outline_datasource',
  plugin_unique_identifier: 'langgenius/outline_datasource:1.0.0@local',
  provider: 'outline',
}

const outlineDatasourceAuth = {
  ...notionDatasourceAuth,
  credentials_list: [
    {
      ...notionDatasourceAuth.credentials_list[0],
      id: 'outline-credential-1',
      name: 'Default Outline',
    },
  ],
  label: { en_US: 'Outline' },
  name: 'outline',
  plugin_id: 'langgenius/outline_datasource',
  plugin_unique_identifier: 'langgenius/outline_datasource:1.0.0@local',
  provider: 'outline',
}

const googleDriveDatasourcePlugin = {
  ...firecrawlDatasourcePlugin,
  declaration: {
    ...firecrawlDatasourcePlugin.declaration,
    datasources: [
      {
        description: { en_US: 'Google Drive', zh_Hans: 'Google Drive' },
        identity: {
          author: 'langgenius',
          label: { en_US: 'Google Drive', zh_Hans: 'Google Drive' },
          name: 'google_drive',
          provider: 'google_drive',
        },
        parameters: [],
      },
    ],
    identity: {
      ...firecrawlDatasourcePlugin.declaration.identity,
      label: { en_US: 'Google Drive', zh_Hans: 'Google Drive' },
      name: 'google_drive',
    },
    provider_type: 'online_drive',
  },
  plugin_id: 'langgenius/google_drive',
  plugin_unique_identifier: 'langgenius/google_drive:1.0.0@local',
  provider: 'google_drive',
}

const googleDriveDatasourceAuth = {
  ...firecrawlDatasourceAuth,
  credentials_list: [
    {
      ...firecrawlDatasourceAuth.credentials_list[0],
      id: 'google-drive-credential-1',
      name: 'Default Google Drive',
    },
  ],
  label: { en_US: 'Google Drive' },
  name: 'google_drive',
  plugin_id: 'langgenius/google_drive',
  plugin_unique_identifier: 'langgenius/google_drive:1.0.0@local',
  provider: 'google_drive',
}

const createdKnowledge = {
  control_space_id: 'e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084',
  model_setup_required: false,
  operation_id: 'operation-1',
  state: 'provisioning' as const,
}

const modelCatalogs = [
  createModelCatalogFixture({
    provider: 'kurokobo/fake_models/fake_models',
    models: ['echo', 'reasoning-custom'].map((model) =>
      createCatalogModelFixture({
        model,
        label: { en_US: model },
        model_type: 'llm',
      }),
    ),
  }),
  createModelCatalogFixture({
    provider: 'langgenius/cohere/cohere',
    models: [
      ...['embed', 'embedding-custom'].map((model) =>
        createCatalogModelFixture({
          model,
          label: { en_US: model },
          model_type: 'text-embedding',
        }),
      ),
      ...['rerank', 'rerank-custom'].map((model) =>
        createCatalogModelFixture({
          model,
          label: { en_US: model },
          model_type: 'rerank',
        }),
      ),
    ],
  }),
]

const kfsSourceResponse = (overrides: Record<string, unknown> = {}) => ({
  connection_id: 'firecrawl-connection-1',
  created_at: '2026-08-06T10:00:00Z',
  credential_configured: true,
  id: 'source-1',
  knowledge_space_id: createdKnowledge.control_space_id,
  metadata: {},
  name: 'Dify docs',
  permission_scope: [],
  status: 'disabled',
  type: 'web',
  updated_at: '2026-08-06T10:00:00Z',
  uri: 'https://docs.dify.ai',
  version: 1,
  ...overrides,
})

const workflowResponse = (overrides: Record<string, unknown> = {}) => ({
  canceled_at: null,
  checkpoint: 'complete',
  completed_at: '2026-08-06T10:01:00Z',
  created_at: '2026-08-06T10:00:00Z',
  cursor: null,
  execution_attempts: 1,
  id: 'run-1',
  knowledge_space_id: createdKnowledge.control_space_id,
  kind: 'crawl-preview',
  last_error_code: null,
  max_execution_attempts: 3,
  progress_completed: 1,
  progress_failed: 0,
  progress_skipped: 0,
  progress_total: 1,
  source_id: 'source-1',
  state: 'completed',
  updated_at: '2026-08-06T10:01:00Z',
  ...overrides,
})

vi.mock('../../upload/knowledge-fs-upload', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../upload/knowledge-fs-upload')>()),
  discardKnowledgeFsStagedUpload: serviceMock.discardUpload,
  stageKnowledgeFsDocument: async (file: File) => {
    const result = await serviceMock.stageUpload({ body: { file } })
    return result.id
  },
}))

const workspacePermissions = (datasetKeys: string[]) => ({
  agent: { default_permission_keys: [], overrides: [] },
  app: { default_permission_keys: [], overrides: [] },
  dataset: { default_permission_keys: datasetKeys, overrides: [] },
  workspace: { permission_keys: [] },
})

function uploadInput() {
  return document.querySelector<HTMLInputElement>('input[type="file"]')!
}

async function renderPage(
  queryClient = createConsoleQueryClient(),
  { preloadMembers = true }: { preloadMembers?: boolean } = {},
) {
  seedModelProviderQueries(queryClient, modelCatalogs)
  for (const model_type of ['llm', 'text-embedding', 'rerank'] as const) {
    queryClient.removeQueries({
      queryKey: consoleQuery.workspaces.current.defaultModel.get.queryKey({
        input: { query: { model_type } },
      }),
    })
    queryClient.removeQueries({
      queryKey: consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
        input: { params: { model_type } },
      }),
    })
  }
  queryClient.setQueryData(
    consoleQueryKey('workspaces.current.rbac.myPermissions.get'),
    workspacePermissions(permissionStateMock.keys),
  )
  if (preloadMembers)
    queryClient.setQueryData(consoleQuery.workspaces.current.members.get.queryKey({ input: {} }), {
      accounts: workspaceMembers,
    })
  const view = renderWithConsoleQuery(
    <QueryTestingAdapter>
      <CreateKnowledgePage />
    </QueryTestingAdapter>,
    {
      features: null,
      accountProfile: {
        ...workspaceMembers[0],
        avatar: '',
        is_password_set: false,
        timezone: 'Asia/Shanghai',
      },
      knowledgeFsFeatures: { upload_enabled: systemFeaturesStateMock.uploadEnabled },
      queryClient,
      systemFeatures: {
        enable_marketplace: false,
        deployment_edition: systemFeaturesStateMock.deploymentEdition,
        rbac_enabled: systemFeaturesStateMock.rbacEnabled,
      },
    },
  )
  await settle()
  return view
}

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, vi.isFakeTimers() ? options : { interval: 1, ...options })

/** Waits until no request is in flight, including requests that depend on earlier responses. */
async function settle() {
  for (
    let turns = 0, quiet = 0, lastActivity = server.activity;
    turns < 400 && quiet < 2;
    turns += 1
  ) {
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
    if (server.activity === lastActivity) {
      quiet += 1
    } else {
      lastActivity = server.activity
      quiet = 0
    }
  }
}

async function fillInput(
  user: ReturnType<typeof userEvent.setup>,
  element: HTMLElement,
  value: string,
) {
  await user.click(element)
  await user.paste(value)
}

async function fillRequiredFields(user: ReturnType<typeof userEvent.setup>) {
  await fillInput(
    user,
    screen.getByRole('textbox', { name: 'knowledgeSpace.name' }),
    '  Product handbook  ',
  )
  await fillInput(
    user,
    screen.getByRole('textbox', { name: /knowledgeCreate\.description/ }),
    '  Internal answers  ',
  )
}

async function choosePermission(user: ReturnType<typeof userEvent.setup>, optionName: string) {
  await user.click(screen.getByRole('button', { name: /^knowledgeSpace\.permission/ }))
  await user.click(await screen.findByRole('radio', { name: (name) => name.endsWith(optionName) }))
}

describe('CreateKnowledgePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    server.inflight = 0
    server.reads.clear()
    globalThis.sessionStorage.clear()
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin]
    datasourceQueryMock.plugins.error = null
    datasourceQueryMock.plugins.isPending = false
    datasourceQueryMock.auth.data = { result: [firecrawlDatasourceAuth] }
    datasourceQueryMock.auth.error = null
    datasourceQueryMock.auth.isPending = false
    serviceMock.create.mockResolvedValue(createdKnowledge)
    serviceMock.listMembers.mockResolvedValue({ accounts: workspaceMembers })
    serviceMock.startWebsitePreview.mockResolvedValue({ job_id: 'website-preview-1' })
    serviceMock.getWebsitePreview.mockResolvedValue({
      job_id: 'website-preview-1',
      status: 'completed',
      result: {
        configuration_fingerprint: 'a'.repeat(64),
        kind: 'website_crawl',
        pages: [
          {
            description: 'Getting started',
            page_id: 'page-getting-started',
            source_url: 'https://docs.dify.ai/getting-started',
            title: 'Getting started',
          },
        ],
      },
    })
    serviceMock.cancelWebsitePreview.mockResolvedValue({
      job_id: 'website-preview-1',
      status: 'canceled',
    })
    serviceMock.createCrawl.mockResolvedValue({ job_id: 'crawl-job-1' })
    serviceMock.createKfsSource.mockResolvedValue(kfsSourceResponse())
    serviceMock.getKfsSource.mockResolvedValue(kfsSourceResponse({ status: 'active', version: 3 }))
    serviceMock.getCrawlStatus.mockResolvedValue({
      data: [
        {
          description: 'Getting started',
          markdown: '# Getting started',
          source_url: 'https://docs.dify.ai/getting-started',
          title: 'Getting started',
        },
      ],
      status: 'completed',
    })
    serviceMock.getSyncPolicy.mockRejectedValue(
      createHttpError(new Response(null, { status: 404 })),
    )
    serviceMock.getWorkflow.mockResolvedValue(workflowResponse())
    serviceMock.listConnections.mockResolvedValue({
      data: [
        {
          auth_kind: 'endpoint',
          configuration: {},
          created_at: '2026-08-06T10:00:00Z',
          error_code: null,
          expires_at: null,
          id: 'firecrawl-connection-1',
          knowledge_space_id: createdKnowledge.control_space_id,
          name: 'Firecrawl',
          provider_id: 'plugin-daemon-website',
          scopes: [],
          status: 'active',
          updated_at: '2026-08-06T10:00:00Z',
          version: 1,
        },
      ],
      next_cursor: null,
    })
    serviceMock.listProviders.mockResolvedValue({
      data: [
        {
          auth_kinds: ['endpoint'],
          available: true,
          capabilities: ['website-crawl'],
          configuration: [],
          display_name: 'Firecrawl',
          id: 'plugin-daemon-website',
          unavailable_reason: null,
        },
      ],
    })
    serviceMock.listWorkflowPages.mockResolvedValue({
      data: [
        {
          description: 'Getting started',
          etag: null,
          page_id: 'kfs-page-1',
          source_url: 'https://docs.dify.ai/getting-started',
          title: 'Getting started',
        },
      ],
      next_cursor: null,
    })
    serviceMock.selectWorkflowPages.mockResolvedValue(
      workflowResponse({ id: 'import-run-1', kind: 'import', state: 'completed' }),
    )
    serviceMock.startKfsCrawlPreview.mockResolvedValue(workflowResponse())
    serviceMock.updateKfsSource.mockResolvedValue(
      kfsSourceResponse({ status: 'active', version: 2 }),
    )
    serviceMock.updateSyncPolicy.mockResolvedValue({
      created_at: '2026-08-06T10:00:00Z',
      custom_interval_seconds: null,
      enabled: true,
      expected_source_version: 3,
      id: 'policy-1',
      knowledge_space_id: createdKnowledge.control_space_id,
      mode: 'interval',
      next_run_at: null,
      revision: 1,
      source_id: 'source-1',
      updated_at: '2026-08-06T10:00:00Z',
    })
    serviceMock.getDefaultModel.mockImplementation(({ query }: { query: { model_type: string } }) =>
      Promise.resolve({
        data: {
          model:
            query.model_type === 'llm'
              ? 'echo'
              : query.model_type === 'rerank'
                ? 'rerank'
                : 'embed',
          model_type: query.model_type,
          provider: {
            provider:
              query.model_type === 'llm'
                ? 'kurokobo/fake_models/fake_models'
                : 'langgenius/cohere/cohere',
          },
        },
      }),
    )
    serviceMock.getModels.mockImplementation(({ params }: { params: { model_type: string } }) =>
      Promise.resolve({
        data: modelCatalogs
          .map((provider) => ({
            ...provider,
            models: provider.models.filter((model) => model.model_type === params.model_type),
          }))
          .filter((provider) => provider.models.length),
      }),
    )
    serviceMock.getSpace.mockResolvedValue({
      control_space_id: createdKnowledge.control_space_id,
      created_at: '2026-08-10T09:45:02Z',
      knowledge_space_id: 'knowledge-space-1',
      owner_account_id: 'account-1',
      permission_keys: ['knowledge_space_read'],
      resource_version: 1,
      state: 'active',
      technical_status: 'available',
      technical_summary: null,
      updated_at: '2026-08-10T09:45:38Z',
      visibility: 'all_team_members',
    })
    serviceMock.upload.mockResolvedValue({
      id: 'document-1',
    })
    serviceMock.stageUpload.mockImplementation(({ body }: { body: { file: File } }) =>
      Promise.resolve({ id: `staged-${body.file.name}` }),
    )
    serviceMock.discardUpload.mockResolvedValue(undefined)
    permissionStateMock.keys = ['dataset.acl.access_config']
    uploadPlanMock.plan = 'professional'
    systemFeaturesStateMock.uploadEnabled = true
    systemFeaturesStateMock.rbacEnabled = true
    systemFeaturesStateMock.deploymentEdition = 'ENTERPRISE'
    uploadQuotaMock.mockReset().mockResolvedValue(undefined)
    navigation.navigate('?')
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(
      'a9c36c57-2d84-44d6-a36d-841f0d92a179',
    )
  })

  afterEach(() => {
    globalThis.sessionStorage.clear()
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('lets form validation explain a missing knowledge name', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()

    const createButton = screen.getByRole('button', {
      name: 'knowledgeCreate.createTitle',
    })
    expect(createButton).toBeEnabled()
    await user.click(createButton)

    expect(screen.getByText('knowledgeCreate.nameRequired')).toBeInTheDocument()
    expect(
      screen.queryByText('datasetCreation.stepOne.modal.nameLengthInvalid'),
    ).not.toBeInTheDocument()
    expect(serviceMock.create).not.toHaveBeenCalled()

    const nameInput = screen.getByRole('textbox', { name: 'knowledgeSpace.name' })
    expect(nameInput).toHaveAccessibleDescription('knowledgeCreate.nameRequired')
    expect(nameInput).toHaveFocus()
    await user.type(nameInput, 'Handbook')
    await waitFor(() =>
      expect(screen.queryByText('knowledgeCreate.nameRequired')).not.toBeInTheDocument(),
    )
    expect(createButton).toBeEnabled()
  })

  it('keeps model settings collapsed and preselects the workspace defaults', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    const toggle = screen.getByRole('button', { name: 'knowledgeCreate.modelSettings' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(
      screen.queryByRole('button', { name: /knowledgeSettings.settings.embeddingModelLabel/ }),
    ).not.toBeInTheDocument()
    await user.click(toggle)
    expect(
      screen.getByRole('button', {
        name: /knowledgeSettings.settings.systemReasoningModelLabel.*echo/,
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /knowledgeSettings.settings.embeddingModelLabel.*embed/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: /modelProvider.modelProvider.rerankModel.key.*rerank/ }),
    ).toBeInTheDocument()
    expect(serviceMock.create).not.toHaveBeenCalled()
  })

  it('preserves custom models across collapsing and mode changes and submits all three selections', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.modelSettings' }))
    for (const [label, model] of [
      [/knowledgeSettings.settings.systemReasoningModelLabel/, 'reasoning-custom'],
      [/knowledgeSettings.settings.embeddingModelLabel/, 'embedding-custom'],
      [/modelProvider.modelProvider.rerankModel.key/, 'rerank-custom'],
    ] as const) {
      await user.click(screen.getByRole('button', { name: label }))
      await user.click(await screen.findByRole('button', { name: model }))
    }
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.modelSettings' }))
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.uploadFiles' }))
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.startEmpty' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.modelSettings' }))
    expect(
      screen.getByRole('button', {
        name: /knowledgeSettings.settings.embeddingModelLabel.*embedding-custom/,
      }),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() =>
      expect(serviceMock.create).toHaveBeenCalledWith({
        body: expect.objectContaining({
          embedding: {
            model: 'embedding-custom',
            plugin_id: 'langgenius/cohere',
            provider: 'cohere',
          },
          retrieval: expect.objectContaining({
            reasoning_model: {
              model: 'reasoning-custom',
              plugin_id: 'kurokobo/fake_models',
              provider: 'fake_models',
            },
            rerank: {
              enabled: true,
              model: { model: 'rerank-custom', plugin_id: 'langgenius/cohere', provider: 'cohere' },
            },
          }),
        }),
      }),
    )
  })

  it.each([
    ['disabled', 'modelProvider.modelProvider.selector.disabled'],
    ['no-permission', 'knowledgeCreate.modelPermissionDenied'],
  ] as const)(
    'reports a %s default before creation and lets the user replace it',
    async (status, reason) => {
      const user = userEvent.setup({ delay: null })
      serviceMock.getModels.mockImplementation(({ params }: { params: { model_type: string } }) =>
        Promise.resolve({
          data: modelCatalogs
            .map((provider) => ({
              ...provider,
              models: provider.models
                .filter((model) => model.model_type === params.model_type)
                .map((model) => ({
                  ...model,
                  status: model.model === 'echo' ? status : model.status,
                })),
            }))
            .filter((provider) => provider.models.length),
        }),
      )
      await renderPage()
      await fillRequiredFields(user)
      expect(screen.getByText('knowledgeCreate.modelsNeedAttention')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
      expect(serviceMock.create).not.toHaveBeenCalled()
      expect(screen.getByRole('button', { name: 'knowledgeCreate.modelSettings' })).toHaveAttribute(
        'aria-expanded',
        'true',
      )
      const reasoning = screen.getByRole('button', {
        name: /knowledgeSettings.settings.systemReasoningModelLabel/,
      })
      expect(reasoning).toHaveAccessibleDescription(
        `knowledgeCreate.modelUnavailable:${JSON.stringify({ reason })}`,
      )
      await waitFor(() => expect(reasoning).toHaveFocus())
      await user.click(reasoning)
      await user.click(await screen.findByRole('button', { name: 'reasoning-custom' }))
      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
      await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    },
  )

  it('accepts a 40-character name and submits the exact value', async () => {
    const user = userEvent.setup({ delay: null })
    const boundaryName = '😀'.repeat(40)
    await renderPage()

    await fillInput(
      user,
      screen.getByRole('textbox', { name: 'knowledgeSpace.name' }),
      boundaryName,
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({ name: boundaryName }),
    })
  })

  // spec: knowledge-spaces/name-of-41-characters
  it('keeps a 41-character name visible, identifies the field, and blocks the request', async () => {
    const user = userEvent.setup({ delay: null })
    const invalidName = '知'.repeat(41)
    await renderPage()

    const nameInput = screen.getByRole('textbox', { name: 'knowledgeSpace.name' })
    await fillInput(user, nameInput, invalidName)

    expect(nameInput).toHaveValue(invalidName)
    const createButton = screen.getByRole('button', {
      name: 'knowledgeCreate.createTitle',
    })
    expect(createButton).toBeEnabled()
    await user.click(createButton)
    expect(nameInput).toHaveAttribute('aria-invalid', 'true')
    expect(nameInput).toHaveAccessibleDescription('datasetCreation.stepOne.modal.nameLengthInvalid')
    expect(screen.queryByText('knowledgeCreate.nameRequired')).not.toBeInTheDocument()
    expect(serviceMock.create).not.toHaveBeenCalled()

    await user.clear(nameInput)
    await user.type(nameInput, 'Handbook')
    await waitFor(() => expect(nameInput).not.toHaveAttribute('aria-invalid', 'true'))
    await user.click(createButton)
    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
  })

  // spec: knowledge-spaces/name-made-only-of-spaces
  it('rejects a whitespace-only name and submits trimmed fields after correction', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    const nameInput = screen.getByRole('textbox', { name: 'knowledgeSpace.name' })
    const createButton = screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })
    await user.type(nameInput, '   ')
    await user.click(createButton)
    expect(await screen.findByText('knowledgeCreate.nameRequired')).toBeVisible()
    expect(
      screen.queryByText('datasetCreation.stepOne.modal.nameLengthInvalid'),
    ).not.toBeInTheDocument()
    expect(serviceMock.create).not.toHaveBeenCalled()

    await user.type(nameInput, 'Handbook  ')
    await fillInput(
      user,
      screen.getByRole('textbox', { name: 'knowledgeCreate.description' }),
      '  Team guide  ',
    )
    await user.click(createButton)
    await waitFor(() =>
      expect(serviceMock.create).toHaveBeenCalledWith({
        body: expect.objectContaining({ name: 'Handbook', description: 'Team guide' }),
      }),
    )
  })

  // spec: knowledge-spaces/description-at-the-boundary
  it('blocks an overlong description and accepts its Unicode boundary after correction', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await user.type(screen.getByRole('textbox', { name: 'knowledgeSpace.name' }), 'Handbook')
    const descriptionInput = screen.getByRole('textbox', { name: 'knowledgeCreate.description' })
    const createButton = screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })
    await user.click(descriptionInput)
    await user.paste('😀'.repeat(2001))
    await user.click(createButton)
    expect(descriptionInput).toHaveAttribute('aria-invalid', 'true')
    expect(descriptionInput).toHaveAccessibleDescription(
      /workflow.chatVariable.modal.descriptionTooLong/,
    )
    expect(serviceMock.create).not.toHaveBeenCalled()

    await user.clear(descriptionInput)
    await user.paste(`  ${'😀'.repeat(2000)}  `)
    await waitFor(() => expect(descriptionInput).not.toHaveAttribute('aria-invalid', 'true'))
    await user.click(createButton)
    await waitFor(() =>
      expect(serviceMock.create).toHaveBeenCalledWith({
        body: expect.objectContaining({ description: '😀'.repeat(2000) }),
      }),
    )
  })

  // spec: knowledge-spaces/create-an-empty-knowledge-base
  it('creates a private empty knowledge space, invalidates the list, and navigates', async () => {
    const user = userEvent.setup({ delay: null })
    const queryClient = createConsoleQueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
    await renderPage(queryClient)
    await fillRequiredFields(user)
    await choosePermission(user, 'datasetSettings.form.permissionsOnlyMe')

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => {
      expect(serviceMock.create).toHaveBeenCalledWith({
        body: {
          description: 'Internal answers',
          embedding: {
            model: 'embed',
            plugin_id: 'langgenius/cohere',
            provider: 'cohere',
          },
          idempotency_key: 'a9c36c57-2d84-44d6-a36d-841f0d92a179',
          name: 'Product handbook',
          retrieval: {
            default_mode: 'fast',
            reasoning_model: {
              model: 'echo',
              plugin_id: 'kurokobo/fake_models',
              provider: 'fake_models',
            },
            rerank: {
              enabled: true,
              model: {
                model: 'rerank',
                plugin_id: 'langgenius/cohere',
                provider: 'cohere',
              },
            },
            score_threshold: { enabled: false, stage: 'rerank' },
            top_k: 10,
          },
          slug: 'product-handbook-a9c36c572d84',
          visibility: 'only_me',
        },
      })
    })
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: consoleQuery.knowledgeFs.spaces.get.key(),
    })
    expect(navigation.router.replace).toHaveBeenCalledWith(
      '/datasets/new/e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084/sources',
    )
  })

  // spec: knowledge-spaces/creator-who-may-configure-access-under-role-based-access-control
  it('creates the default all-members visibility atomically', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await fillRequiredFields(user)
    expect(screen.getByRole('button', { name: /^knowledgeSpace\.permission/ })).toHaveTextContent(
      'datasetSettings.form.permissionsAllMember',
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => {
      expect(serviceMock.create).toHaveBeenCalledWith({
        body: expect.objectContaining({ visibility: 'all_team_members' }),
      })
    })
  })

  // spec: knowledge-spaces/selected-members-without-a-selection
  it('requires another member and creates partial access in the same request, retaining it on retry', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.create.mockRejectedValueOnce(createHttpError(new Response(null, { status: 503 })))
    await renderPage()
    await fillRequiredFields(user)
    await choosePermission(user, 'datasetSettings.form.permissionsInvitedMembers')

    expect(screen.getByText('knowledgeSettings.settings.membersRequired')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeDisabled()
    expect(serviceMock.create).not.toHaveBeenCalled()

    await user.click(screen.getByRole('option', { name: /Alice alice@example.com/ }))
    expect(screen.getByRole('option', { name: /Alice alice@example.com/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.queryByText('knowledgeSettings.settings.membersRequired')).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('knowledgeCreate.createFailed')
    expect(screen.getByRole('button', { name: /^knowledgeSpace\.permission/ })).toBeDisabled()
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        visibility: 'partial_members',
        members: [{ account_id: 'account-2', role: 'viewer' }],
      }),
    })
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledTimes(2))
    expect(serviceMock.create.mock.calls[1]?.[0]).toEqual(serviceMock.create.mock.calls[0]?.[0])
    expect(navigation.router.replace).toHaveBeenCalled()
  })

  // spec: knowledge-spaces/switching-back-to-private
  it('does not grant selected members when switching back to private access', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await fillRequiredFields(user)
    await choosePermission(user, 'datasetSettings.form.permissionsInvitedMembers')
    await user.click(screen.getByRole('option', { name: /Alice alice@example.com/ }))
    await user.click(
      screen.getByRole('radio', { name: /datasetSettings\.form\.permissionsOnlyMe/ }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create.mock.calls[0]?.[0].body.visibility).toBe('only_me')
    expect(serviceMock.create.mock.calls[0]?.[0].body).not.toHaveProperty('members')
  })

  it('can retry loading members before selecting partial access', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.listMembers.mockRejectedValueOnce(new Error('members unavailable'))
    await renderPage(undefined, { preloadMembers: false })

    expect(await screen.findByRole('alert')).toHaveTextContent('common.api.actionFailed')
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    await choosePermission(user, 'datasetSettings.form.permissionsInvitedMembers')
    expect(screen.getByRole('option', { name: /Alice alice@example.com/ })).toBeInTheDocument()
  })

  // spec: knowledge-spaces/workspace-without-role-based-access-control
  it('keeps the legacy private default editable when RBAC is disabled', async () => {
    const user = userEvent.setup({ delay: null })
    permissionStateMock.keys = []
    systemFeaturesStateMock.rbacEnabled = false
    await renderPage()
    await fillRequiredFields(user)

    const permission = screen.getByRole('button', {
      name: /^knowledgeSpace\.permission/,
    })
    expect(permission).toBeEnabled()
    expect(permission).toHaveTextContent('datasetSettings.form.permissionsOnlyMe')
    expect(screen.queryByText('knowledgeSpace.permissionRestricted')).not.toBeInTheDocument()

    await choosePermission(user, 'datasetSettings.form.permissionsAllMember')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({ visibility: 'all_team_members' }),
    })
  })

  // spec: knowledge-spaces/creator-without-access-configuration-permission
  it('forces RBAC users without access-config permission to create a private space', async () => {
    const user = userEvent.setup({ delay: null })
    permissionStateMock.keys = []
    await renderPage()
    await fillRequiredFields(user)

    const permission = screen.getByRole('button', {
      name: /^knowledgeSpace\.permission/,
    })
    expect(permission).toBeDisabled()
    expect(permission).toHaveTextContent('datasetSettings.form.permissionsOnlyMe')
    expect(permission).toHaveAccessibleDescription('knowledgeSpace.permissionRestricted')
    expect(screen.getByText('knowledgeSpace.permissionRestricted')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({ visibility: 'only_me' }),
    })
  })

  // spec: knowledge-spaces/double-submission
  it('prevents duplicate pending submissions', async () => {
    const user = userEvent.setup({ delay: null })
    let resolveCreate: (value: typeof createdKnowledge) => void = () => undefined
    serviceMock.create.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveCreate = resolve
        }),
    )
    await renderPage()
    await fillRequiredFields(user)
    const createButton = screen.getByRole('button', {
      name: 'knowledgeCreate.createTitle',
    })

    await user.dblClick(createButton)

    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(createButton).toHaveAttribute('aria-disabled', 'true')
    resolveCreate(createdKnowledge)
  })

  // spec: knowledge-spaces/fields-are-locked-after-submission
  // spec: knowledge-spaces/other-failure
  it('keeps the same idempotency key for a safe retry after failure', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.create.mockRejectedValueOnce(new Error('upstream unavailable'))
    await renderPage()
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('knowledgeCreate.createFailed')
    expect(screen.getByRole('textbox', { name: 'knowledgeSpace.name' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledTimes(2))
    expect(serviceMock.create.mock.calls[0]?.[0].body.idempotency_key).toBe(
      serviceMock.create.mock.calls[1]?.[0].body.idempotency_key,
    )
  })

  // spec: knowledge-spaces/workspace-has-no-default-rerank-model
  it('requires missing defaults to be selected before creating an empty knowledge base', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.getDefaultModel.mockResolvedValue({ data: null })
    await renderPage()
    await fillRequiredFields(user)
    expect(screen.getByText('knowledgeCreate.modelsNeedAttention')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(
      screen.getByText('knowledgeSettings.settings.systemReasoningModelRequired'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('knowledgeSettings.settings.embeddingModelRequired'),
    ).toBeInTheDocument()
    expect(screen.getByText('knowledgeSettings.settings.rerankModelRequired')).toBeInTheDocument()
  })

  // spec: knowledge-spaces/model-catalogue-fails-to-load
  it('keeps the draft when model loading fails and retries before creation', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.getModels.mockRejectedValueOnce(new Error('model service unavailable'))
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(screen.getByText('knowledgeCreate.modelsLoadFailed')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    await waitFor(() =>
      expect(screen.queryByText('knowledgeCreate.modelsNeedAttention')).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('textbox', { name: 'knowledgeSpace.name' })).toHaveValue(
      '  Product handbook  ',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
  })

  // spec: knowledge-spaces/models-need-setup-before-the-first-upload
  it('creates the space but prompts for model setup before uploading', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    serviceMock.create.mockResolvedValueOnce({
      ...createdKnowledge,
      model_setup_required: true,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.upload(uploadInput(), new File(['content'], 'guide.txt', { type: 'text/plain' }))

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    expect(
      await screen.findByRole('dialog', {
        name: 'knowledgeSpace.overview.attention.modelReadiness.title',
      }),
    ).toBeInTheDocument()
    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(serviceMock.upload).not.toHaveBeenCalled()

    await user.click(
      screen.getByRole('button', { name: 'modelProvider.modelProvider.selector.configure' }),
    )
    expect(navigation.router.replace).toHaveBeenCalledWith(
      `/datasets/new/${createdKnowledge.control_space_id}/settings`,
    )
  })

  it.each([400, 401, 403, 422])(
    'unlocks editable fields and rotates the idempotency key after a definitive %s rejection',
    async (status) => {
      const user = userEvent.setup({ delay: null })
      vi.mocked(globalThis.crypto.randomUUID)
        .mockReturnValueOnce('11111111-1111-4111-8111-111111111111')
        .mockReturnValueOnce('22222222-2222-4222-8222-222222222222')
      serviceMock.create.mockRejectedValueOnce(createHttpError(new Response(null, { status })))
      await renderPage()
      await fillRequiredFields(user)

      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('knowledgeCreate.createFailed')
      const nameInput = screen.getByRole('textbox', { name: 'knowledgeSpace.name' })
      expect(nameInput).toBeEnabled()
      await user.clear(nameInput)
      await fillInput(user, nameInput, 'Updated handbook')
      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

      await waitFor(() => expect(serviceMock.create).toHaveBeenCalledTimes(2))
      expect(serviceMock.create.mock.calls[0]?.[0].body.idempotency_key).toBe(
        '11111111-1111-4111-8111-111111111111',
      )
      expect(serviceMock.create.mock.calls[1]?.[0].body).toMatchObject({
        idempotency_key: '22222222-2222-4222-8222-222222222222',
        name: 'Updated handbook',
      })
    },
  )

  it.each([409, 429, 503])(
    'keeps request identity frozen after an ambiguous %s response',
    async (status) => {
      const user = userEvent.setup({ delay: null })
      serviceMock.create.mockRejectedValueOnce(createHttpError(new Response(null, { status })))
      const view = await renderPage()
      await fillRequiredFields(user)

      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('knowledgeCreate.createFailed')
      expect(screen.getByRole('textbox', { name: 'knowledgeSpace.name' })).toBeDisabled()
      expect(screen.getByRole('button', { name: /^knowledgeSpace\.permission/ })).toBeDisabled()
      act(() => {
        view.queryClient.setQueryData(
          consoleQuery.workspaces.current.defaultModel.get.queryKey({
            input: { query: { model_type: 'llm' } },
          }),
          {
            data: createDefaultModelFixture({
              model: 'reasoning-custom',
              provider: { provider: 'kurokobo/fake_models/fake_models' },
            }),
          },
        )
      })
      await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

      await waitFor(() => expect(serviceMock.create).toHaveBeenCalledTimes(2))
      expect(serviceMock.create.mock.calls[1]?.[0].body).toEqual(
        serviceMock.create.mock.calls[0]?.[0].body,
      )
    },
  )

  it('safely resumes a downstream upload after the control space is created', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    const queryClient = createConsoleQueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
    serviceMock.upload.mockRejectedValueOnce(new Error('upload unavailable'))
    await renderPage(queryClient)
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )
    await waitFor(() =>
      expect(serviceMock.stageUpload).toHaveBeenCalledWith({
        body: { file: expect.objectContaining({ name: 'handbook.md' }) },
      }),
    )
    expect(serviceMock.create).not.toHaveBeenCalled()
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeSpace.documentUploadFailed',
    )
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: consoleQuery.knowledgeFs.spaces.get.key(),
    })
    expect(invalidate).not.toHaveBeenCalledWith(
      { queryKey: consoleQuery.features.get.key() },
      { cancelRefetch: false },
    )
    expect(invalidate).not.toHaveBeenCalledWith(
      { queryKey: consoleQuery.features.vectorSpace.get.key() },
      { cancelRefetch: false },
    )
    const nameInput = screen.getByRole('textbox', { name: 'knowledgeSpace.name' })
    expect(nameInput).toBeDisabled()
    expect(screen.getByRole('button', { name: /^knowledgeSpace\.permission/ })).toBeDisabled()
    await user.type(nameInput, ' changed')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledTimes(2))
    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(navigation.router.replace).toHaveBeenCalledWith(
      '/datasets/new/e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084/documents',
    )
    expect(invalidate).toHaveBeenCalledWith(
      { queryKey: consoleQuery.features.get.key() },
      { cancelRefetch: false },
    )
    expect(invalidate).toHaveBeenCalledWith(
      { queryKey: consoleQuery.features.vectorSpace.get.key() },
      { cancelRefetch: false },
    )
  })

  it('shows a quota failure after a partial upload and retries only the remaining file', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryData(consoleQuery.features.get.key(), {
      documents_upload_quota: { size: 0, limit: 10 },
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.key(), { size: 0, limit: 10 })
    vi.mocked(crypto.randomUUID)
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000002')
    serviceMock.upload.mockResolvedValueOnce({}).mockRejectedValueOnce(
      Response.json(
        {
          failure: {
            code: 'DOCUMENT_COUNT_QUOTA_EXCEEDED',
            category: 'configuration',
            retryPolicy: 'after_configuration',
            message: 'Private billing diagnostic',
          },
        },
        { status: 413 },
      ),
    )
    await renderPage(queryClient)
    await user.upload(uploadInput(), [
      new File(['first'], 'first.md'),
      new File(['second'], 'second.md'),
    ])
    await waitFor(() => expect(serviceMock.stageUpload).toHaveBeenCalledTimes(2))
    expect(screen.queryByText('knowledgeCreate.uploadCompleted')).not.toBeInTheDocument()
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('knowledgeDocuments.documentUploadIncomplete')
    expect(alert).toHaveTextContent('knowledgeErrors.taskFailure.documentCountQuotaExceeded')
    expect(alert).toHaveTextContent('"completed":1')
    expect(alert).toHaveTextContent('"remaining":1')
    expect(alert).not.toHaveTextContent('Private billing diagnostic')
    expect(screen.getAllByText('knowledgeCreate.uploadCompleted')).toHaveLength(1)
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(queryClient.getQueryState(consoleQuery.features.get.key())?.isInvalidated).toBe(true)
    expect(
      queryClient.getQueryState(consoleQuery.features.vectorSpace.get.key())?.isInvalidated,
    ).toBe(true)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    await waitFor(() => expect(navigation.router.replace).toHaveBeenCalled())
    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(serviceMock.upload.mock.calls.map(([input]) => input.body.upload_id)).toEqual([
      'staged-first.md',
      'staged-second.md',
      'staged-second.md',
    ])
  })

  // spec: knowledge-spaces/the-response-to-a-successful-creation-is-lost
  it('converges after an atomic creation response is lost', async () => {
    const user = userEvent.setup({ delay: null })
    serviceMock.create.mockRejectedValueOnce(new Error('response lost'))
    await renderPage()
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('knowledgeCreate.createFailed')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(navigation.router.replace).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledTimes(2)
    expect(serviceMock.create.mock.calls[0]?.[0].body.idempotency_key).toBe(
      serviceMock.create.mock.calls[1]?.[0].body.idempotency_key,
    )
  })

  it('enables every atomic source type and only lists installed providers', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()

    const startEmpty = screen.getByRole('radio', { name: 'knowledgeSpace.startEmpty' })
    expect(startEmpty).toBeChecked()
    expect(startEmpty).toHaveAccessibleDescription('knowledgeSpace.startEmptyDescription')
    const connectSource = screen.getByRole('radio', {
      name: 'knowledgeSpace.connectSource',
    })
    const uploadFiles = screen.getByRole('radio', { name: 'knowledgeSpace.uploadFiles' })
    expect(connectSource).toBeEnabled()
    expect(uploadFiles).toBeEnabled()

    await user.click(connectSource)
    expect(connectSource).toBeChecked()
    expect(screen.getByRole('radio', { name: 'knowledgeSpace.websiteCrawl' })).toBeEnabled()
    expect(screen.getByRole('radio', { name: 'knowledgeSpace.websiteCrawl' })).toBeChecked()
    const onlineDocuments = screen.getByRole('radio', {
      name: 'knowledgeSpace.onlineDocuments',
    })
    expect(onlineDocuments).toBeEnabled()
    expect(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDrive' })).toBeEnabled()
    expect(screen.getByRole('radio', { name: 'Firecrawl' })).toBeChecked()
    expect(screen.queryByRole('radio', { name: 'Jina Reader' })).not.toBeInTheDocument()
    expect(screen.queryByRole('radio', { name: 'WaterCrawl' })).not.toBeInTheDocument()
    await user.click(onlineDocuments)
    expect(onlineDocuments).toBeChecked()
    expect(screen.queryByRole('radio', { name: 'Notion' })).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('plugin.list.notFound')
    expect(screen.queryByText('workflow.nodes.common.pluginNotInstalled')).not.toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.websiteCrawl' }))
    expect(screen.getByRole('button', { name: 'knowledgeSpace.moreProviders' })).toBeEnabled()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' })).toBeDisabled()
    expect(screen.getByText('knowledgeSpace.pagesAppearTitle')).toBeInTheDocument()
    const rootUrl = screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder')
    const sourceName = screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder')
    expect(rootUrl).toBeEnabled()
    expect(sourceName).toBeEnabled()
    await fillInput(user, rootUrl, 'https://docs.dify.ai')
    await user.type(sourceName, 'Dify docs')
    const crawlAndPreview = screen.getByRole('button', {
      name: 'knowledgeSpace.crawlAndPreview',
    })
    expect(crawlAndPreview).toBeEnabled()
    await user.click(crawlAndPreview)
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(await screen.findByText('Getting started')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByText(/^knowledgeSources\.pagesCrawled/)).toBeInTheDocument()
    expect(screen.getByText(/^knowledgeSources\.pagesSelected/)).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'Getting started' }))
    expect(screen.getByText(/^knowledgeSources\.pagesSelected/)).toHaveTextContent('1')
    await user.click(uploadFiles)
    expect(uploadFiles).toBeChecked()
    const uploadTrigger = screen.getByRole('button', {
      name: /knowledgeCreate\.uploadDropZoneTitle/,
    })
    await user.tab()
    expect(uploadTrigger).toHaveFocus()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })).toBeDisabled()
  })

  it('prompts for provider installation when source setup has no installed integration', async () => {
    const user = userEvent.setup({ delay: null })
    datasourceQueryMock.plugins.data = []
    datasourceQueryMock.auth.data = { result: [] }

    await renderPage()

    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.connectSource' }))

    expect(screen.getByRole('status')).toHaveTextContent('plugin.list.notFound')
    expect(screen.queryByRole('radio', { name: 'Firecrawl' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeSpace.moreProviders' })).toBeEnabled()
  })

  it('clears a completed crawl when the installed provider changes during setup', async () => {
    const user = userEvent.setup({ delay: null })
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, jinaDatasourcePlugin]
    datasourceQueryMock.auth.data = { result: [firecrawlDatasourceAuth, jinaDatasourceAuth] }
    const view = await renderPage()

    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.connectSource' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Getting started' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeEnabled(),
    )

    datasourceQueryMock.plugins.data = [jinaDatasourcePlugin]
    datasourceQueryMock.auth.data = { result: [jinaDatasourceAuth] }
    await act(() =>
      Promise.all([
        view.queryClient.invalidateQueries({
          queryKey: consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
        }),
        view.queryClient.invalidateQueries({
          queryKey: consoleQuery.auth.plugin.datasource.list.get.key(),
        }),
      ]),
    )

    expect(await screen.findByRole('radio', { name: 'Jina Reader' })).toBeChecked()
    expect(screen.queryByText('Getting started')).not.toBeInTheDocument()
    expect(screen.getByText('knowledgeSpace.pagesAppearTitle')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeDisabled()
  })

  // spec: knowledge-spaces/upload-start-requested-where-upload-is-unavailable
  it('disables upload before creating a space when direct upload is unavailable', async () => {
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.uploadEnabled = false

    await renderPage()

    expect(screen.getByRole('radio', { name: 'knowledgeSpace.startEmpty' })).toBeChecked()
    const uploadFiles = screen.getByRole('radio', { name: 'knowledgeSpace.uploadFiles' })
    expect(uploadFiles).toBeDisabled()
    expect(uploadFiles).toHaveAccessibleDescription(
      'knowledgeCreate.uploadFilesDescription dataset.cornerLabel.unavailable',
    )
    expect(serviceMock.create).not.toHaveBeenCalled()
  })

  it.each([
    'taskFailure.documentCountQuotaExceeded',
    'taskFailure.documentCountQuotaUnavailable',
    'taskFailure.vectorSpaceQuotaExceeded',
    'taskFailure.vectorSpaceQuotaUnavailable',
  ])('blocks file transfer before creating a space when preflight returns %s', async (failure) => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadQuotaMock.mockResolvedValue(failure)
    await renderPage()

    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )

    expect(await screen.findByRole('alert')).toHaveTextContent(`knowledgeErrors.${failure}`)
    expect(serviceMock.stageUpload).not.toHaveBeenCalled()
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(serviceMock.upload).not.toHaveBeenCalled()
    expect(uploadQuotaMock).toHaveBeenCalledOnce()
  })

  it('rechecks quota before creation and keeps the staged files for retry after quota recovers', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    let finishQuotaCheck: (failure: string) => void = () => undefined
    uploadQuotaMock
      .mockResolvedValueOnce(undefined)
      .mockImplementationOnce(
        () =>
          new Promise<string>((resolve) => {
            finishQuotaCheck = resolve
          }),
      )
      .mockResolvedValueOnce(undefined)
    await renderPage()
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )
    await waitFor(() => expect(serviceMock.stageUpload).toHaveBeenCalledOnce())
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    expect(screen.getByRole('textbox', { name: 'knowledgeSpace.name' })).toBeDisabled()
    expect(serviceMock.create).not.toHaveBeenCalled()
    await act(async () => {
      finishQuotaCheck('taskFailure.vectorSpaceQuotaExceeded')
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeErrors.taskFailure.vectorSpaceQuotaExceeded',
    )
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(serviceMock.upload).not.toHaveBeenCalled()
    expect(screen.getByRole('textbox', { name: 'knowledgeSpace.name' })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(serviceMock.stageUpload).toHaveBeenCalledOnce()
    expect(uploadQuotaMock).toHaveBeenCalledTimes(3)
  })

  it('allows selecting the file again after the upload quota recovers', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadQuotaMock.mockResolvedValueOnce('taskFailure.documentCountQuotaExceeded')
    await renderPage()
    const input = uploadInput()
    const file = new File(['content'], 'handbook.md', { type: 'text/markdown' })

    await user.upload(input, file)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeErrors.taskFailure.documentCountQuotaExceeded',
    )
    await waitFor(() => expect(input).toBeEnabled())
    await user.upload(input, file)

    await waitFor(() => expect(serviceMock.stageUpload).toHaveBeenCalledOnce())
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the translated error code when staging a file fails', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    serviceMock.stageUpload.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 409 }), {
        code: 'invalid_input',
        message: 'Server says why',
      }),
    )
    await renderPage()

    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('requestErrors.code.invalid_input')
  })

  it('does not check document or vector quota when creating an empty space', async () => {
    const user = userEvent.setup({ delay: null })
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadQuotaMock.mockResolvedValue('taskFailure.documentCountQuotaExceeded')
    await renderPage()
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(uploadQuotaMock).not.toHaveBeenCalled()
  })

  it('finishes a partial upload without another quota check after removing the failed file', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    vi.mocked(crypto.randomUUID)
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000002')
    serviceMock.upload.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('Quota full'))
    await renderPage()
    await user.upload(uploadInput(), [new File(['one'], 'one.txt'), new File(['two'], 'two.txt')])
    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    await screen.findByRole('alert')
    expect(serviceMock.upload).toHaveBeenCalledTimes(2)

    uploadQuotaMock.mockResolvedValue('taskFailure.documentCountQuotaExceeded')
    const checksBeforeFinishing = uploadQuotaMock.mock.calls.length
    await user.click(screen.getByRole('button', { name: /two\.txt/ }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        `/datasets/new/${createdKnowledge.control_space_id}/documents`,
      ),
    )
    expect(uploadQuotaMock).toHaveBeenCalledTimes(checksBeforeFinishing)
    expect(serviceMock.upload).toHaveBeenCalledTimes(2)
    expect(serviceMock.create).toHaveBeenCalledOnce()
  })

  // spec: knowledge-spaces/landing-page-per-start-mode
  it('continues from the upload mode after real creation succeeds', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()

    expect(screen.getByRole('radio', { name: 'knowledgeSpace.uploadFiles' })).toBeChecked()
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )
    await fillRequiredFields(user)
    await choosePermission(user, 'datasetSettings.form.permissionsOnlyMe')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        '/datasets/new/e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084/documents',
      ),
    )
    expect(serviceMock.upload).toHaveBeenCalledWith({
      body: { upload_id: 'staged-handbook.md' },
      params: { control_space_id: createdKnowledge.control_space_id },
    })
    expect(uploadQuotaMock).toHaveBeenCalled()
  })

  // spec: knowledge-spaces/upload-mode-with-staged-files
  it('shows the model cost notice beside the upload action without starting processing', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()

    const notice = screen.getByRole('region', { name: 'knowledgeSpace.modelCost.title' })
    expect(notice).toHaveTextContent('knowledgeSpace.modelCost.uploadDescription')
    expect(screen.queryByText(/knowledgeSpace\.modelCost\.uploadSummary/)).toBeNull()
    const createButton = screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })
    expect(createButton).toHaveAccessibleDescription(
      expect.stringContaining('knowledgeSpace.modelCost.uploadDescription'),
    )

    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )
    expect(await screen.findByText(/knowledgeSpace\.modelCost\.uploadSummary/)).toBeVisible()
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(serviceMock.upload).not.toHaveBeenCalled()

    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.startEmpty' }))
    expect(screen.queryByRole('region', { name: 'knowledgeSpace.modelCost.title' })).toBeNull()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.upload).not.toHaveBeenCalled()
  })

  it('queues uploads when native random UUID generation is unavailable', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    vi.restoreAllMocks()
    const descriptor = Object.getOwnPropertyDescriptor(globalThis.crypto, 'randomUUID')
    Object.defineProperty(globalThis.crypto, 'randomUUID', {
      configurable: true,
      value: undefined,
    })

    try {
      await renderPage()
      await user.upload(
        uploadInput(),
        new File(['content'], 'handbook.md', { type: 'text/markdown' }),
      )

      expect(screen.getByText('handbook.md')).toBeInTheDocument()
    } finally {
      if (descriptor) Object.defineProperty(globalThis.crypto, 'randomUUID', descriptor)
      else Reflect.deleteProperty(globalThis.crypto, 'randomUUID')
    }
  })

  it('previews a configured website in place without creating a knowledge space', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    await renderPage()
    await fillRequiredFields(user)
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    expect(screen.getByRole('combobox', { name: 'knowledgeSources.syncPolicy' })).toHaveTextContent(
      'knowledgeSources.syncPolicyDaily',
    )
    await user.keyboard('{Enter}')
    expect(serviceMock.create).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'knowledgeSources.crawlOptions' }))
    await user.click(screen.getByRole('checkbox', { name: 'knowledgeSources.includeSubpages' }))
    const maxPages = screen.getByRole('spinbutton', { name: 'knowledgeSources.maxPages' })
    await user.clear(maxPages)
    await user.type(maxPages, '25')
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))

    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(serviceMock.startWebsitePreview).toHaveBeenCalledWith({
      body: expect.objectContaining({
        kind: 'website_crawl',
        parameters: expect.objectContaining({
          crawl_subpages: false,
          limit: 25,
          url: 'https://docs.dify.ai',
        }),
      }),
    })
    expect(await screen.findByText('Getting started')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'knowledgeSources.selectAll' })).toBeEnabled()
    expect(screen.getByRole('checkbox', { name: 'Getting started' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'knowledgeSources.reCrawl' })).toBeEnabled()
    const syncPolicy = screen.getByRole('combobox', {
      name: 'knowledgeSources.syncPolicy',
    })
    expect(syncPolicy).toHaveTextContent('knowledgeSources.syncPolicyDaily')
    await user.click(syncPolicy)
    await user.click(
      await screen.findByRole('option', { name: 'knowledgeSources.syncPolicyManual' }),
    )
    expect(syncPolicy).toHaveTextContent('knowledgeSources.syncPolicyManual')
    expect(screen.getByText('Getting started')).toBeInTheDocument()
  })

  it('lets users edit website parameters after a successful preview', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    await renderPage()
    await fillRequiredFields(user)
    const rootUrl = screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder')
    await fillInput(user, rootUrl, 'https://docs.dify.ai')
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))
    await screen.findByText('Getting started')

    expect(rootUrl).toBeEnabled()
    await user.clear(rootUrl)

    expect(screen.queryByText('Getting started')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' })).toBeDisabled()
  })

  it('creates an initial source from a Jina Reader preview job', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, jinaDatasourcePlugin]
    datasourceQueryMock.auth.data = { result: [firecrawlDatasourceAuth, jinaDatasourceAuth] }
    serviceMock.getWebsitePreview.mockResolvedValueOnce({
      job_id: 'website-preview-1',
      status: 'completed',
      result: {
        kind: 'website_crawl',
        pages: [
          {
            description: 'Introduction',
            source_url: 'https://docs.dify.ai/introduction',
            title: 'Dify introduction',
          },
        ],
      },
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'Jina Reader' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai/introduction',
    )
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify introduction',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))

    await user.click(await screen.findByRole('checkbox', { name: 'Dify introduction' }))
    expect(serviceMock.getCrawlStatus).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: expect.objectContaining({
          credentialId: 'jina-credential-1',
          pluginId: 'langgenius/jina_datasource',
          provider: 'jinareader',
          selection: [
            expect.objectContaining({
              source_url: 'https://docs.dify.ai/introduction',
              title: 'Dify introduction',
            }),
          ],
        }),
      }),
    })
  })

  it('previews and persists a declaration-driven website datasource without a root URL', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, tavilyDatasourcePlugin]
    datasourceQueryMock.auth.data = { result: [firecrawlDatasourceAuth, tavilyDatasourceAuth] }
    serviceMock.getWebsitePreview.mockResolvedValueOnce({
      job_id: 'website-preview-1',
      status: 'completed',
      result: {
        kind: 'website_crawl',
        pages: [
          {
            description: 'Tavily result',
            source_url: 'https://example.com/result',
            title: 'Tavily result',
          },
        ],
      },
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'Tavily' }))
    await user.type(screen.getByRole('textbox', { name: /Search query/ }), 'agentic RAG')
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Tavily research',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))

    expect(serviceMock.startWebsitePreview).toHaveBeenCalledWith({
      body: {
        credentialId: 'tavily-credential-1',
        datasource: 'search_extract',
        kind: 'website_crawl',
        parameters: { query: 'agentic RAG', search_depth: 'basic' },
        pluginId: 'langgenius/tavily_datasource',
        provider: 'tavily',
        providerDisplayName: 'Tavily',
      },
    })
    await user.click(await screen.findByRole('checkbox', { name: 'Tavily result' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create.mock.calls[0]?.[0].body.initial_source).toEqual(
      expect.objectContaining({
        parameters: { query: 'agentic RAG', search_depth: 'basic' },
        root_url: expect.stringMatching(/^datasource:\/\//),
      }),
    )
  })

  it('shows and can stop an ongoing website crawl', async () => {
    const user = userEvent.setup({ delay: null })
    let resolveCancellation: ((value: { job_id: string; status: 'canceled' }) => void) | undefined
    serviceMock.cancelWebsitePreview.mockReturnValue(
      new Promise((resolve) => {
        resolveCancellation = resolve
      }),
    )
    navigation.navigate('?start=source')
    serviceMock.getWebsitePreview.mockResolvedValue({
      job_id: 'website-preview-1',
      status: 'running',
    })
    await renderPage()
    await fillRequiredFields(user)
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))

    expect(await screen.findByRole('status')).toHaveTextContent('knowledgeSpace.crawlingPages')
    const crawlingButton = screen.getByRole('button', { name: 'knowledgeSpace.crawling' })
    expect(crawlingButton).toHaveAttribute('aria-disabled', 'true')
    expect(crawlingButton).not.toHaveAttribute('disabled')
    const stopButton = screen.getByRole('button', { name: 'knowledgeSpace.stopCrawl' })
    expect(stopButton).toBeEnabled()

    await user.click(stopButton)
    expect(serviceMock.cancelWebsitePreview).toHaveBeenCalledWith({
      params: { job_id: 'website-preview-1' },
    })
    expect(screen.getByRole('status')).toHaveTextContent('knowledgeSpace.crawlingPages')

    resolveCancellation?.({ job_id: 'website-preview-1', status: 'canceled' })
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent('knowledgeSpace.crawlStopped'),
    )
  })

  it('reports a failed stop and keeps the preview job available so cancellation can be retried', async () => {
    const user = userEvent.setup({ delay: null })
    const toastError = vi.spyOn(toast, 'error')
    navigation.navigate('?start=source')
    serviceMock.getWebsitePreview.mockResolvedValue({
      job_id: 'website-preview-1',
      status: 'running',
    })
    serviceMock.cancelWebsitePreview
      .mockRejectedValueOnce(
        createHttpError(new Response(null, { status: 502 }), { message: 'Cancel failed' }),
      )
      .mockResolvedValueOnce({
        job_id: 'website-preview-1',
        status: 'canceled',
      })
    await renderPage()
    await fillRequiredFields(user)
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))

    const stopButton = await screen.findByRole('button', {
      name: 'knowledgeSpace.stopCrawl',
    })
    await user.click(stopButton)
    await waitFor(() => expect(stopButton).toBeEnabled())
    expect(toastError).toHaveBeenCalledWith('Cancel failed')

    await user.click(stopButton)

    await waitFor(() => expect(serviceMock.cancelWebsitePreview).toHaveBeenCalledTimes(2))
    expect(serviceMock.cancelWebsitePreview).toHaveBeenNthCalledWith(2, {
      params: { job_id: 'website-preview-1' },
    })
    expect(screen.getByRole('status')).toHaveTextContent('knowledgeSpace.crawlStopped')
    toastError.mockRestore()
  })

  it('submits selected preview URLs for the server-side crawl import', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    await renderPage()
    await fillRequiredFields(user)
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Getting started' }))
    await waitFor(() =>
      expect(screen.getByText(/^knowledgeSources\.pagesSelected/)).toHaveTextContent('1'),
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        '/datasets/new/e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084/sources?awaitInitialSource=operation-1',
      ),
    )
    expect(navigation.router.replace).not.toHaveBeenCalledWith(
      expect.stringContaining('/sources/new'),
    )
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: {
          crawl_options: {
            include_subpages: true,
            limit: 100,
          },
          credentialId: 'firecrawl-credential-1',
          datasource: 'crawl',
          kind: 'website_crawl',
          name: 'Dify docs',
          parameters: {
            crawl_subpages: true,
            limit: 100,
            url: 'https://docs.dify.ai',
          },
          pluginId: 'langgenius/firecrawl_datasource',
          previewJobId: 'website-preview-1',
          previewConfigurationFingerprint: 'a'.repeat(64),
          provider: 'firecrawl',
          providerDisplayName: 'Firecrawl',
          root_url: 'https://docs.dify.ai/',
          selection: [
            {
              pageId: 'page-getting-started',
              source_url: 'https://docs.dify.ai/getting-started',
              title: 'Getting started',
            },
          ],
          sync_policy: 'daily',
        },
      }),
    })
    expect(serviceMock.createKfsSource).not.toHaveBeenCalled()
    expect(serviceMock.startKfsCrawlPreview).not.toHaveBeenCalled()
    expect(serviceMock.selectWorkflowPages).not.toHaveBeenCalled()
  })

  it('does not cancel a preview job after creation hands it to the initial-source worker', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    const view = await renderPage()
    await fillRequiredFields(user)
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Getting started' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() => expect(navigation.router.replace).toHaveBeenCalled())

    view.unmount()

    expect(serviceMock.cancelWebsitePreview).not.toHaveBeenCalled()
  })

  it('still cancels an unused preview job when the creation page unmounts', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    const view = await renderPage()
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder'),
      'https://docs.dify.ai',
    )
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Dify docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.crawlAndPreview' }))
    await screen.findByText('Getting started')

    view.unmount()

    expect(serviceMock.cancelWebsitePreview).toHaveBeenCalledWith({
      params: { job_id: 'website-preview-1' },
    })
  })

  it('distinguishes an installed document provider with no credential', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, notionDatasourcePlugin]
    await renderPage()

    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))

    expect(
      screen.getByText('knowledgeSources.providerNotConfigured:{"provider":"Notion"}'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: 'knowledgeSources.connectProvider:{"provider":"Notion"}',
      }),
    ).toBeEnabled()
    expect(screen.queryByText('workflow.nodes.common.pluginNotInstalled')).not.toBeInTheDocument()
  })

  it('creates a knowledge space with selected online documents after renaming the source', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, notionDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, notionDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockResolvedValue({
      documents: [
        {
          last_edited_time: '2026-08-10T08:00:00Z',
          name: 'Product handbook',
          page_id: 'page-1',
          provider_item_id: '["workspace-1","page-1"]',
          type: 'page',
          workspace_id: 'workspace-1',
          workspace_name: 'Dify',
        },
      ],
      kind: 'online_document',
      next_page_parameters: null,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    const sourceName = screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder')
    await fillInput(user, sourceName, 'Notion handbook')
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Product handbook' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeEnabled(),
    )
    await user.clear(sourceName)
    await fillInput(user, sourceName, 'Renamed handbook')
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeEnabled(),
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: {
          credentialId: 'notion-credential-1',
          datasource: 'notion',
          kind: 'online_document',
          name: 'Renamed handbook',
          parameters: {},
          pluginId: 'langgenius/notion_datasource',
          provider: 'notion',
          providerDisplayName: 'Notion',
          selection: [
            {
              lastEditedTime: '2026-08-10T08:00:00Z',
              name: 'Product handbook',
              pageId: 'page-1',
              providerItemId: '["workspace-1","page-1"]',
              type: 'page',
              workspaceId: 'workspace-1',
            },
          ],
          sync_policy: 'daily',
        },
      }),
    })
  })

  it('previews GitHub branches lazily and imports only explicitly selected pages', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [
      firecrawlDatasourcePlugin,
      notionDatasourcePlugin,
      githubDatasourcePlugin,
    ]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, notionDatasourceAuth, githubDatasourceAuth],
    }
    const page = (pageId: string, name: string, type: string, parentId?: string) => ({
      has_children:
        type === 'repository' || type === 'github_collection' || type === 'github_directory',
      last_edited_time: '2026-11-10T00:00:00Z',
      name,
      page_id: pageId,
      parent_id: parentId ?? null,
      provider_item_id: JSON.stringify(['github-user-1', pageId]),
      type,
      workspace_id: 'github-user-1',
      workspace_name: "FFXN's GitHub",
    })
    serviceMock.previewInitialSource.mockImplementation(
      async ({ body }: { body: { parameters: Record<string, unknown> } }) => {
        const { parent_id: parentId, cursor } = body.parameters
        const documents =
          parentId === 'repo:FFXN/dify'
            ? [page('contents:FFXN/dify', 'Contents', 'github_collection', parentId)]
            : parentId === 'contents:FFXN/dify'
              ? [page('dir:FFXN/dify:src', 'src', 'github_directory', parentId)]
              : parentId === 'dir:FFXN/dify:src'
                ? cursor
                  ? [page('file:FFXN/dify:src/extra.ts', 'extra.ts', 'file', parentId)]
                  : [page('file:FFXN/dify:src/index.ts', 'index.ts', 'file', parentId)]
                : [page('repo:FFXN/dify', 'dify', 'repository')]
        return {
          documents,
          kind: 'online_document',
          next_cursor: parentId === 'dir:FFXN/dify:src' && !cursor ? '100' : null,
        }
      },
    )

    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    await user.click(screen.getByRole('radio', { name: 'GitHub Repository' }))
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'GitHub code',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    await user.click(await screen.findByRole('button', { name: 'dify' }))
    await user.click(await screen.findByRole('button', { name: 'Contents' }))
    await user.click(await screen.findByRole('button', { name: 'src' }))
    await user.click(await screen.findByRole('checkbox', { name: 'src' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    await screen.findByRole('checkbox', { name: 'extra.ts' })

    expect(screen.getByRole('checkbox', { name: 'index.ts' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'extra.ts' })).not.toBeChecked()
    expect(
      serviceMock.previewInitialSource.mock.calls.map(([request]) => request.body.parameters),
    ).toEqual([
      { limit: 10, view: 'tree' },
      { limit: 30, parent_id: 'repo:FFXN/dify', view: 'tree' },
      { limit: 100, parent_id: 'contents:FFXN/dify', view: 'tree' },
      { limit: 100, parent_id: 'dir:FFXN/dify:src', view: 'tree' },
      { cursor: '100', limit: 100, parent_id: 'dir:FFXN/dify:src', view: 'tree' },
    ])

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: expect.objectContaining({
          datasource: 'github',
          kind: 'online_document',
          name: 'GitHub code',
          parameters: {},
          pluginId: 'langgenius/github_datasource',
          selection: [
            expect.objectContaining({
              pageId: 'file:FFXN/dify:src/index.ts',
              type: 'file',
            }),
          ],
        }),
      }),
    })
  })

  it('lets users retry a failed GitHub repository preview', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, githubDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, githubDatasourceAuth],
    }
    serviceMock.previewInitialSource
      .mockRejectedValueOnce(new Error('GitHub is temporarily unavailable'))
      .mockResolvedValueOnce({
        documents: [
          {
            has_children: true,
            last_edited_time: '2026-11-10T00:00:00Z',
            name: 'dify',
            page_id: 'repo:FFXN/dify',
            parent_id: null,
            provider_item_id: '["github-user-1","repo:FFXN/dify"]',
            type: 'repository',
            workspace_id: 'github-user-1',
            workspace_name: "FFXN's GitHub",
          },
        ],
        kind: 'online_document',
        next_cursor: null,
      })

    await renderPage()
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    await user.click(screen.getByRole('radio', { name: 'GitHub Repository' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    const failure = await screen.findByRole('alert')
    expect(failure).toHaveTextContent('knowledgeSpace.providerLoadFailed')
    await user.click(
      within(failure).getByRole('button', { name: 'knowledgeSpace.retryProviderLoad' }),
    )

    expect(await screen.findByRole('checkbox', { name: 'dify' })).toBeInTheDocument()
    expect(
      serviceMock.previewInitialSource.mock.calls.map(([request]) => request.body.parameters),
    ).toEqual([
      { limit: 10, view: 'tree' },
      { limit: 10, view: 'tree' },
    ])
  })

  it('does not inject website defaults when switching connected document providers', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [
      firecrawlDatasourcePlugin,
      notionDatasourcePlugin,
      outlineDatasourcePlugin,
    ]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, notionDatasourceAuth, outlineDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockResolvedValue({
      documents: [],
      files: [],
      kind: 'online_document',
      next_page_parameters: null,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    await user.click(screen.getByRole('radio', { name: 'Outline' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Outline handbook',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    await waitFor(() => expect(serviceMock.previewInitialSource).toHaveBeenCalledOnce())
    expect(serviceMock.previewInitialSource).toHaveBeenCalledWith({
      body: expect.objectContaining({
        datasource: 'outline',
        parameters: {},
        pluginId: 'langgenius/outline_datasource',
        provider: 'outline',
      }),
    })
  })

  it('resets a connected-source preview when datasource parameters change', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [
      firecrawlDatasourcePlugin,
      notionDatasourcePluginWithParameters,
    ]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, notionDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockResolvedValue({
      documents: [
        {
          last_edited_time: '2026-08-10T08:00:00Z',
          name: 'Product handbook',
          page_id: 'page-1',
          provider_item_id: '["workspace-1","page-1"]',
          type: 'page',
          workspace_id: 'workspace-1',
          workspace_name: 'Dify',
        },
      ],
      kind: 'online_document',
      next_page_parameters: null,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    await user.type(screen.getByRole('textbox', { name: 'Workspace' }), 'Product')
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Notion handbook',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))
    await screen.findByRole('checkbox', { name: 'Product handbook' })

    const workspace = screen.getByRole('textbox', { name: 'Workspace' })
    expect(workspace).toBeEnabled()
    await user.clear(workspace)

    expect(screen.queryByRole('checkbox', { name: 'Product handbook' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeSpace.preview' })).toBeDisabled()
  })

  it('creates a knowledge space atomically with a selected drive file', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, googleDriveDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, googleDriveDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockResolvedValue({
      files: [
        {
          bucket: null,
          id: 'file-1',
          mime_type: 'application/pdf',
          name: 'Runbook.pdf',
          provider_item_id: '["","file-1"]',
          size: 2048,
          type: 'application/pdf',
        },
      ],
      kind: 'online_drive',
      next_page_parameters: null,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDrive' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Drive runbook',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Runbook.pdf' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeEnabled(),
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: {
          credentialId: 'google-drive-credential-1',
          datasource: 'google_drive',
          kind: 'online_drive',
          name: 'Drive runbook',
          parameters: {},
          pluginId: 'langgenius/google_drive',
          provider: 'google_drive',
          providerDisplayName: 'Google Drive',
          selection: [
            {
              bucket: undefined,
              id: 'file-1',
              mimeType: 'application/pdf',
              name: 'Runbook.pdf',
              providerItemId: '["","file-1"]',
            },
          ],
          sync_policy: 'daily',
        },
      }),
    })
  })

  it('uses the online-drive transport when creating with Google Docs', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [
      firecrawlDatasourcePlugin,
      notionDatasourcePlugin,
      googleDriveDatasourcePlugin,
    ]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, notionDatasourceAuth, googleDriveDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockResolvedValue({
      files: [
        {
          bucket: null,
          id: 'doc-1',
          mime_type: 'application/vnd.google-apps.document',
          name: 'Launch plan',
          provider_item_id: '["","doc-1"]',
          size: 1024,
          type: 'application/vnd.google-apps.document',
        },
      ],
      kind: 'online_drive',
      next_page_parameters: null,
    })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDocuments' }))
    await user.click(screen.getByRole('radio', { name: 'Google Docs' }))
    await user.type(
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Team docs',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    await waitFor(() =>
      expect(serviceMock.previewInitialSource).toHaveBeenCalledWith({
        body: expect.objectContaining({ kind: 'online_drive' }),
      }),
    )
    await user.click(await screen.findByRole('checkbox', { name: 'Launch plan' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledWith({
      body: expect.objectContaining({
        initial_source: expect.objectContaining({
          kind: 'online_drive',
          selection: [expect.objectContaining({ id: 'doc-1' })],
        }),
      }),
    })
  })

  it('preserves root pagination while expanding a drive folder', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, googleDriveDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, googleDriveDatasourceAuth],
    }
    serviceMock.previewInitialSource.mockImplementation(
      ({ body }: { body: { parameters: Record<string, unknown> } }) => {
        if (body.parameters.prefix === 'folder-1') {
          return Promise.resolve({
            files: [
              {
                bucket: null,
                id: 'child-1',
                mime_type: 'application/pdf',
                name: 'Folder child.pdf',
                provider_item_id: '["","child-1"]',
                size: 128,
                type: 'application/pdf',
              },
            ],
            kind: 'online_drive',
            next_page_parameters: null,
          })
        }
        if (body.parameters.next_page_parameters) {
          return Promise.resolve({
            files: [
              {
                bucket: null,
                id: 'root-2',
                mime_type: 'application/pdf',
                name: 'Second root file.pdf',
                provider_item_id: '["","root-2"]',
                size: 256,
                type: 'application/pdf',
              },
            ],
            kind: 'online_drive',
            next_page_parameters: null,
          })
        }
        return Promise.resolve({
          files: [
            {
              bucket: null,
              id: 'folder-1',
              mime_type: null,
              name: 'Plans',
              provider_item_id: '["","folder-1"]',
              size: 0,
              type: 'folder',
            },
          ],
          kind: 'online_drive',
          next_page_parameters: { cursor: 'root-next' },
        })
      },
    )
    await renderPage()
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDrive' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    const folderButton = await screen.findByRole('button', { name: 'Plans' })
    expect(folderButton).toHaveAttribute('aria-expanded', 'false')
    await user.click(folderButton)
    await waitFor(() => expect(folderButton).toHaveAttribute('aria-expanded', 'true'))
    expect(await screen.findByRole('checkbox', { name: 'Folder child.pdf' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))

    expect(
      await screen.findByRole('checkbox', { name: 'Second root file.pdf' }),
    ).toBeInTheDocument()
    expect(serviceMock.previewInitialSource).toHaveBeenLastCalledWith({
      body: expect.objectContaining({
        parameters: { next_page_parameters: { cursor: 'root-next' } },
      }),
    })
  })

  it('clears hidden drive selections when retry replaces the preview with the first page', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, googleDriveDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, googleDriveDatasourceAuth],
    }
    const firstFile = {
      bucket: null,
      id: 'file-1',
      mime_type: 'application/pdf',
      name: 'First.pdf',
      provider_item_id: '["","file-1"]',
      size: 128,
      type: 'application/pdf',
    }
    const firstPage = {
      files: [firstFile],
      kind: 'online_drive',
      next_page_parameters: { cursor: 'second' },
    }
    serviceMock.previewInitialSource
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce({
        files: [
          { ...firstFile, id: 'file-2', name: 'Second.pdf', provider_item_id: '["","file-2"]' },
        ],
        kind: 'online_drive',
        next_page_parameters: { cursor: 'third' },
      })
      .mockRejectedValueOnce(new Error('Page unavailable'))
      .mockResolvedValueOnce(firstPage)
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDrive' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Drive archive',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))
    await user.click(await screen.findByRole('button', { name: 'knowledgeSpace.loadMore' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Second.pdf' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    await user.click(
      await screen.findByRole('button', { name: 'knowledgeSpace.retryProviderLoad' }),
    )

    await screen.findByRole('checkbox', { name: 'First.pdf' })
    expect(screen.queryByRole('checkbox', { name: 'Second.pdf' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeDisabled()
    await user.click(screen.getByRole('checkbox', { name: 'First.pdf' }))
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create.mock.calls[0]?.[0].body.initial_source.selection).toEqual([
      expect.objectContaining({ id: 'file-1' }),
    ])
  })

  it('limits a paginated drive selection to the backend maximum', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    datasourceQueryMock.plugins.data = [firecrawlDatasourcePlugin, googleDriveDatasourcePlugin]
    datasourceQueryMock.auth.data = {
      result: [firecrawlDatasourceAuth, googleDriveDatasourceAuth],
    }
    const files = Array.from({ length: 200 }, (_, index) => ({
      bucket: null,
      id: `file-${index + 1}`,
      mime_type: 'application/pdf',
      name: `File ${index + 1}.pdf`,
      provider_item_id: `["","file-${index + 1}"]`,
      size: 128,
      type: 'application/pdf',
    }))
    serviceMock.previewInitialSource
      .mockResolvedValueOnce({
        files,
        kind: 'online_drive',
        next_page_parameters: { cursor: 'next' },
      })
      .mockResolvedValueOnce({
        files: [
          {
            bucket: null,
            id: 'file-201',
            mime_type: 'application/pdf',
            name: 'File 201.pdf',
            provider_item_id: '["","file-201"]',
            size: 128,
            type: 'application/pdf',
          },
        ],
        kind: 'online_drive',
        next_page_parameters: null,
      })
    await renderPage()
    await fillRequiredFields(user)
    await user.click(screen.getByRole('radio', { name: 'knowledgeSpace.onlineDrive' }))
    await fillInput(
      user,
      screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder'),
      'Drive archive',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))
    await user.click(await screen.findByRole('button', { name: 'knowledgeSpace.loadMore' }))
    await screen.findByRole('checkbox', { name: 'File 201.pdf' })
    await user.click(screen.getByRole('checkbox', { name: 'knowledgeSources.selectAll' }))

    expect(screen.getByRole('checkbox', { name: 'File 201.pdf' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(screen.getByText(/^knowledgeSources\.pagesSelected/)).toHaveTextContent('200')
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))

    await waitFor(() => expect(serviceMock.create).toHaveBeenCalledOnce())
    expect(serviceMock.create.mock.calls[0]?.[0].body.initial_source.selection).toHaveLength(200)
  })

  // spec: knowledge-spaces/source-mode-without-a-complete-selection
  it('requires a selected website preview page before creating with an initial source', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=source')
    await renderPage()
    await fillRequiredFields(user)
    const rootUrl = screen.getByPlaceholderText('knowledgeSources.rootUrlPlaceholder')
    const sourceName = screen.getByPlaceholderText('knowledgeSources.sourceNamePlaceholder')
    expect(rootUrl).toHaveAttribute('maxlength', '2048')
    expect(sourceName).toHaveAttribute('maxlength', '200')

    await fillInput(user, rootUrl, 'https://user:secret@docs.dify.ai')
    await user.type(sourceName, 'Dify docs')
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
    expect(serviceMock.create).not.toHaveBeenCalled()

    await user.clear(rootUrl)
    await fillInput(user, rootUrl, 'https://docs.dify.ai')
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeDisabled()

    const crawlAndPreview = screen.getByRole('button', {
      name: 'knowledgeSpace.crawlAndPreview',
    })
    expect(crawlAndPreview).toBeEnabled()
    await user.click(crawlAndPreview)
    await user.click(await screen.findByRole('checkbox', { name: 'Getting started' }))

    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeEnabled()
  })

  // spec: knowledge-spaces/upload-mode-without-a-valid-file
  it('keeps an invalid upload visible and prevents creating the knowledge space', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()
    await fillRequiredFields(user)
    const oversizedFile = new File(['content'], 'oversized.pdf', { type: 'application/pdf' })
    Object.defineProperty(oversizedFile, 'size', { value: 16 * 1024 * 1024 })
    await user.upload(uploadInput(), oversizedFile)

    expect(screen.getByText('oversized.pdf')).toBeInTheDocument()
    expect(
      screen.getByText(/knowledgeSpace\.documentUploadExclusion\.fileSize/),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'knowledgeSpace.preview' })).toBeNull()
    expect(serviceMock.create).not.toHaveBeenCalled()
  })

  const prepareUploadRulesForPlan = async (plan: string) => {
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = plan
    await renderPage()
    expect(serviceMock.stageUpload).not.toHaveBeenCalled()
    expect(screen.getByText(/knowledgeSpace\.documentUploadFormats:.*"size":15/)).toBeVisible()
  }

  it('shows the upload rules and upgrade notice before file selection for the sandbox plan', async () => {
    await prepareUploadRulesForPlan('sandbox')
    const title = screen.getByText('billing.upgrade.uploadMultiplePages.title')
    expect(title).toBeVisible()
    const notice = title.parentElement!.parentElement!
    expect(
      within(notice).getByText(
        /datasetCreation\.stepOne\.uploader\.tip:.*"size":15.*"batchCount":1/,
      ),
    ).toBeVisible()
    expect(
      within(notice).getByRole('button', { name: 'billing.triggerLimitModal.upgrade' }),
    ).toBeVisible()
    expect(notice).not.toHaveTextContent('50')
  })

  it.each(['professional', 'team'])(
    'shows the upload rules without the upgrade notice before file selection for the %s plan',
    async (plan) => {
      await prepareUploadRulesForPlan(plan)
      expect(
        screen.queryByText('billing.upgrade.uploadMultiplePages.title'),
      ).not.toBeInTheDocument()
    },
  )

  it.each(['picker', 'drop'])('blocks Sandbox multi-file creation through %s', async (entry) => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = 'sandbox'
    await renderPage()
    await fillRequiredFields(user)
    const input = uploadInput()
    expect(input).not.toHaveAttribute('multiple')
    const files = [new File(['one'], 'one.md'), new File(['two'], 'two.md')]
    if (entry === 'picker') fireEvent.change(input, { target: { files } })
    else
      fireEvent.drop(screen.getByRole('button', { name: /knowledgeCreate\.uploadDropZoneTitle/ }), {
        dataTransfer: { types: ['Files'], files },
      })
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'datasetCreation.stepOne.uploader.validation.filesNumber',
    )
    expect(serviceMock.stageUpload).not.toHaveBeenCalled()
    expect(serviceMock.create).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })).toBeDisabled()
  })

  it('lists supported and unsupported files from one drop together', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()
    await fillRequiredFields(user)
    fireEvent.drop(screen.getByRole('button', { name: /knowledgeCreate\.uploadDropZoneTitle/ }), {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['ok'], 'ok.md'), new File(['bad'], 'bad.exe')],
      },
    })

    expect(await screen.findByText('ok.md')).toBeInTheDocument()
    expect(screen.getByText('bad.exe')).toBeInTheDocument()
    expect(
      screen.getByText(/knowledgeSpace\.documentUploadExclusion\.fileType/),
    ).toBeInTheDocument()
  })

  it('allows one Sandbox file and blocks accumulated selections before staging', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = 'sandbox'
    await renderPage()
    await fillRequiredFields(user)
    const input = uploadInput()
    await user.upload(input, new File(['one'], 'one.md'))
    await waitFor(() => expect(input).toBeEnabled())
    await user.upload(input, new File(['two'], 'two.md'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'datasetCreation.stepOne.uploader.validation.filesNumber',
    )
    expect(serviceMock.stageUpload).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('two.md')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledTimes(1))
  })

  it('recovers single-file creation by removing queued files after a paid-to-Sandbox query refresh', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryDefaults(consoleQuery.features.get.queryKey(), { staleTime: Infinity })
    seedFeatures(queryClient, { billing: { subscription: { plan: 'professional' } } })
    vi.mocked(crypto.randomUUID)
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000002')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000003')
    await renderPage(queryClient)
    await fillRequiredFields(user)
    const input = uploadInput()
    const createButton = screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })
    await user.upload(input, [
      new File(['one'], 'one.md'),
      new File(['two'], 'two.md'),
      new File(['three'], 'three.md'),
    ])
    await waitFor(() => expect(createButton).toBeEnabled())
    expect(serviceMock.stageUpload).toHaveBeenCalledTimes(3)

    act(() => seedFeatures(queryClient, { billing: { subscription: { plan: 'sandbox' } } }))
    await waitFor(() => expect(createButton).toBeDisabled())
    expect(input).not.toHaveAttribute('multiple')
    await user.click(screen.getByRole('button', { name: 'common.operation.remove one.md' }))
    expect(screen.queryByText('one.md')).not.toBeInTheDocument()
    expect(screen.getByText('two.md')).toBeVisible()
    expect(screen.getByText('three.md')).toBeVisible()
    expect(createButton).toBeDisabled()
    expect(serviceMock.discardUpload).toHaveBeenCalledWith('staged-one.md')

    await user.click(screen.getByRole('button', { name: 'common.operation.remove two.md' }))
    expect(screen.queryByText('two.md')).not.toBeInTheDocument()
    expect(screen.getByText('three.md')).toBeVisible()
    expect(createButton).toBeEnabled()
    expect(serviceMock.discardUpload).toHaveBeenCalledWith('staged-two.md')
    expect(serviceMock.discardUpload).toHaveBeenCalledTimes(2)

    await user.upload(input, new File(['four'], 'four.md'))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'datasetCreation.stepOne.uploader.validation.filesNumber',
    )
    expect(screen.queryByText('four.md')).not.toBeInTheDocument()
    expect(serviceMock.stageUpload).toHaveBeenCalledTimes(3)
    expect(createButton).toBeEnabled()
    await user.click(createButton)
    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledTimes(1))
    expect(serviceMock.upload).toHaveBeenCalledWith({
      body: { upload_id: 'staged-three.md' },
      params: { control_space_id: createdKnowledge.control_space_id },
    })
  })

  it('keeps a pending Sandbox quota check from staging a second selection', async () => {
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = 'sandbox'
    let resolveQuota!: (value: undefined) => void
    uploadQuotaMock.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveQuota = resolve
        }),
    )
    await renderPage()
    const input = uploadInput()
    fireEvent.change(input, { target: { files: [new File(['one'], 'one.md')] } })
    fireEvent.change(input, { target: { files: [new File(['two'], 'two.md')] } })
    await act(async () => resolveQuota(undefined))
    await waitFor(() => expect(serviceMock.stageUpload).toHaveBeenCalledTimes(1))
    expect(screen.getByText('one.md')).toBeVisible()
    expect(screen.queryByText('two.md')).not.toBeInTheDocument()
  })

  it.each(['professional', 'team'])('allows multi-file creation for the %s plan', async (plan) => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = plan
    vi.mocked(crypto.randomUUID)
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000001')
      .mockReturnValueOnce('00000000-0000-4000-8000-000000000002')
    await renderPage()
    await fillRequiredFields(user)
    const input = uploadInput()
    expect(input).toHaveAttribute('multiple')
    await user.upload(input, [new File(['one'], 'one.md'), new File(['two'], 'two.md')])
    await waitFor(() => expect(input).toBeEnabled())
    expect(serviceMock.stageUpload).toHaveBeenCalledTimes(2)
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledTimes(2))
  })

  const uploadCreationBoundaryFile = async (plan: string, extraBytes: number) => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    systemFeaturesStateMock.deploymentEdition = 'CLOUD'
    uploadPlanMock.plan = plan
    await renderPage()
    await fillRequiredFields(user)
    const file = new File(['content'], 'boundary.pdf', { type: 'application/pdf' })
    Object.defineProperty(file, 'size', { value: 15 * 1024 * 1024 + extraBytes })
    await user.upload(uploadInput(), file)
  }

  it.each(['sandbox', 'professional'] as const)(
    'allows the %s 15MB creation boundary despite legacy 50MB configuration',
    async (plan) => {
      await uploadCreationBoundaryFile(plan, 0)
      await waitFor(() => expect(serviceMock.stageUpload).toHaveBeenCalledTimes(1))
      await waitFor(() =>
        expect(
          screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }),
        ).toBeEnabled(),
      )
    },
  )

  it.each(['sandbox', 'professional'] as const)(
    'rejects the %s 15MB+1 creation boundary despite legacy 50MB configuration',
    async (plan) => {
      await uploadCreationBoundaryFile(plan, 1)
      expect(serviceMock.stageUpload).not.toHaveBeenCalled()
      expect(
        screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }),
      ).toBeDisabled()
      expect(screen.getByText(/knowledgeSpace\.documentUploadExclusion\.fileSize/)).toBeVisible()
    },
  )

  it('keeps the new RAG limit at 15MB when the legacy workspace limit is 50MB', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()
    await fillRequiredFields(user)
    const file = new File(['content'], 'handbook.pdf', { type: 'application/pdf' })
    Object.defineProperty(file, 'size', { value: 16 * 1024 * 1024 })
    expect(screen.getByText(/knowledgeSpace\.documentUploadFormats:.*"size":15/)).toBeVisible()
    await user.upload(uploadInput(), file)
    expect(serviceMock.stageUpload).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })).toBeDisabled()
    expect(
      screen.getByText(/knowledgeSpace\.documentUploadExclusion\.fileSize:.*"size":15/),
    ).toBeVisible()
  })

  it('rejects an empty upload before staging or creating the knowledge space', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    await renderPage()
    await fillRequiredFields(user)
    const emptyFile = new File([], 'empty.txt', { type: 'text/plain' })

    await user.upload(uploadInput(), emptyFile)

    expect(screen.getByText('empty.txt')).toBeInTheDocument()
    expect(screen.getByText('knowledgeSpace.documentUploadExclusion.fileEmpty')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' })).toBeDisabled()
    expect(serviceMock.stageUpload).not.toHaveBeenCalled()
    expect(serviceMock.upload).not.toHaveBeenCalled()
    expect(serviceMock.create).not.toHaveBeenCalled()
  })

  it('rejects empty files locally while staging a one-byte file from a mixed selection', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    vi.mocked(globalThis.crypto.randomUUID)
      .mockReturnValueOnce('11111111-1111-4111-8111-111111111111')
      .mockReturnValueOnce('22222222-2222-4222-8222-222222222222')
    await renderPage()
    await fillRequiredFields(user)
    const emptyFile = new File([], 'empty.txt', { type: 'text/plain' })
    const oneByteFile = new File(['x'], 'one-byte.txt', { type: 'text/plain' })

    await user.upload(uploadInput(), [emptyFile, oneByteFile])

    expect(screen.getByText('empty.txt')).toBeInTheDocument()
    expect(screen.getByText(/knowledgeCreate\.selectedFiles:.*"total":2.*"valid":1/)).toBeVisible()
    expect(screen.getByText('knowledgeSpace.documentUploadExclusion.fileEmpty')).toBeVisible()
    await waitFor(() =>
      expect(serviceMock.stageUpload).toHaveBeenCalledWith({
        body: { file: expect.objectContaining({ name: 'one-byte.txt', size: 1 }) },
      }),
    )
    expect(serviceMock.stageUpload).toHaveBeenCalledTimes(1)
    const createButton = screen.getByRole('button', {
      name: 'knowledgeCreate.createAndProcess',
    })
    await waitFor(() => expect(createButton).not.toHaveAttribute('data-disabled'))
    await user.click(createButton)

    await waitFor(() =>
      expect(serviceMock.upload).toHaveBeenCalledWith({
        body: { upload_id: 'staged-one-byte.txt' },
        params: { control_space_id: createdKnowledge.control_space_id },
      }),
    )
    expect(serviceMock.upload).toHaveBeenCalledTimes(1)
  })

  it('marks only the file currently being uploaded as pending', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    vi.mocked(globalThis.crypto.randomUUID)
      .mockReturnValueOnce('11111111-1111-4111-8111-111111111111')
      .mockReturnValueOnce('22222222-2222-4222-8222-222222222222')
      .mockReturnValue('33333333-3333-4333-8333-333333333333')
    serviceMock.upload.mockImplementation(() => new Promise(() => {}))
    await renderPage()
    await fillRequiredFields(user)
    fireEvent.change(uploadInput(), {
      target: {
        files: [
          new File(['content'], 'handbook.md', { type: 'text/markdown' }),
          new File(['content'], 'policy.pdf', { type: 'application/pdf' }),
        ],
      },
    })
    const queue = await screen.findByRole('list', { name: 'knowledgeSpace.uploadFiles' })
    const handbookRow = within(queue).getByText('handbook.md').closest('li')
    const policyRow = within(queue).getByText('policy.pdf').closest('li')
    expect(handbookRow).not.toBeNull()
    expect(policyRow).not.toBeNull()
    await waitFor(() =>
      expect(within(queue).getAllByRole('button', { name: 'knowledgeSpace.preview' })).toHaveLength(
        2,
      ),
    )
    expect(screen.queryByText('knowledgeSpace.previewUnavailable')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    expect(
      await within(handbookRow as HTMLElement).findByText('knowledgeCreate.uploadingFiles'),
    ).toBeVisible()
    expect(
      within(handbookRow as HTMLElement).queryByRole('button', {
        name: 'knowledgeSpace.preview',
      }),
    ).toBeNull()
    expect(
      within(policyRow as HTMLElement).queryByText('knowledgeCreate.uploadingFiles'),
    ).not.toBeInTheDocument()
    expect(
      within(policyRow as HTMLElement).getByRole('button', {
        name: 'knowledgeSpace.preview',
      }),
    ).toBeEnabled()
  })

  it('waits for first-time space provisioning before uploading the selected file', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    let resolveReadiness: (value: Awaited<ReturnType<typeof serviceMock.getSpace>>) => void = () =>
      undefined
    serviceMock.getSpace.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveReadiness = resolve
        }),
    )
    await renderPage()
    await fillRequiredFields(user)
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() => expect(serviceMock.getSpace).toHaveBeenCalledOnce())
    expect(serviceMock.upload).not.toHaveBeenCalled()

    resolveReadiness({
      control_space_id: createdKnowledge.control_space_id,
      created_at: '2026-08-10T09:45:02Z',
      knowledge_space_id: 'knowledge-space-1',
      owner_account_id: 'account-1',
      permission_keys: ['knowledge_space_read'],
      resource_version: 1,
      state: 'active',
      technical_status: 'available',
      technical_summary: null,
      updated_at: '2026-08-10T09:45:38Z',
      visibility: 'all_team_members',
    })

    await waitFor(() => expect(serviceMock.upload).toHaveBeenCalledOnce())
    expect(serviceMock.create).toHaveBeenCalledOnce()
  })

  it('previews a selected file locally without claiming it', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    const file = new File(['# 让状态可分析'], 'handbook.md', { type: 'text/markdown' })
    const open = vi.spyOn(globalThis, 'open').mockReturnValue(null)
    await renderPage()

    await user.upload(uploadInput(), file)
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.preview' }))

    const preview = await screen.findByRole('dialog', { name: 'handbook.md' })
    expect(await within(preview).findByLabelText('handbook.md')).toHaveTextContent('# 让状态可分析')
    expect(open).not.toHaveBeenCalled()
    expect(serviceMock.upload).not.toHaveBeenCalled()
  })

  it('retries upload without creating a duplicate knowledge space', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    serviceMock.upload.mockRejectedValueOnce(new Error('KnowledgeFS unavailable'))
    await renderPage()
    await fillRequiredFields(user)
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeSpace.documentUploadFailed',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))

    await waitFor(() => expect(navigation.router.replace).toHaveBeenCalled())
    expect(serviceMock.create).toHaveBeenCalledOnce()
    expect(serviceMock.upload).toHaveBeenCalledTimes(2)
  })

  it('renders the approved creation modal and exposes both dismiss actions', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()

    const dialog = screen.getByRole('dialog', {
      name: 'knowledgeCreate.createTitle',
    })
    expect(
      within(dialog).getByRole('heading', { name: 'knowledgeCreate.createTitle' }),
    ).toBeInTheDocument()
    expect(screen.getByPlaceholderText('knowledgeCreate.namePlaceholder')).toBeInTheDocument()
    expect(
      screen.getByPlaceholderText('knowledgeCreate.descriptionPlaceholder'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('textbox', { name: /^knowledgeCreate\.description$/ }),
    ).toBeInTheDocument()
    expect(screen.getByText('knowledgeCreate.descriptionHelp')).toBeInTheDocument()
    expect(screen.getByText('knowledgeCreate.startWithHelp')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'knowledgeCreate.createTitle' })).toBeInTheDocument()
    expect(screen.getByText('knowledgeCreate.illustrationHeadline')).toBeInTheDocument()
    expect(document.querySelector('.bg-background-overlay-backdrop')).toBeInTheDocument()

    await user.keyboard('{Escape}')
    expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent')
    navigation.router.replace.mockClear()

    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent')
    navigation.router.replace.mockClear()

    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent')
  })

  it('closes an unsaved draft without confirmation', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await user.type(screen.getByRole('textbox', { name: 'knowledgeSpace.name' }), 'Draft knowledge')

    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))

    expect(navigation.router.replace).toHaveBeenCalledWith('/datasets?view=agent')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('does not protect an unsaved draft from browser unload', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    await user.type(screen.getByRole('textbox', { name: 'knowledgeSpace.name' }), 'Draft knowledge')
    const event = new Event('beforeunload', { cancelable: true })

    act(() => window.dispatchEvent(event))

    expect(event.defaultPrevented).toBe(false)
  })

  // spec: knowledge-spaces/closing-after-the-knowledge-base-exists
  it('leaves a partially created knowledge space without confirmation', async () => {
    const user = userEvent.setup({ delay: null })
    navigation.navigate('?start=upload')
    serviceMock.upload.mockRejectedValueOnce(new Error('upload unavailable'))
    await renderPage()
    await user.upload(
      uploadInput(),
      new File(['content'], 'handbook.md', { type: 'text/markdown' }),
    )
    await fillRequiredFields(user)

    await user.click(screen.getByRole('button', { name: 'knowledgeCreate.createAndProcess' }))
    expect(await screen.findByText('knowledgeSpace.documentUploadFailed')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))

    expect(navigation.router.replace).toHaveBeenCalledWith(
      '/datasets/new/e735c1dc-d2b8-4dc4-86dc-abaf2fb7d084/sources',
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})
