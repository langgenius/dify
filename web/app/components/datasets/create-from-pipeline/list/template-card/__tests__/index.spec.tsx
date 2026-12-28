import type { PipelineTemplate } from '@/models/pipeline'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChunkingMode } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import TemplateCard from '../index'

const testNavigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)

// Mock amplitude tracking
vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: vi.fn(),
}))

const { mockToastSuccess, mockToastError } = vi.hoisted(() => ({
  mockToastSuccess: vi.fn(),
  mockToastError: vi.fn(),
}))

vi.mock('@/app/notifications', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/app/notifications')>()
  return {
    ...actual,
    toast: {
      ...actual.toast,
      success: mockToastSuccess,
      error: mockToastError,
    },
  }
})

// Mock download utilities
vi.mock('@/utils/download', () => ({
  downloadBlob: vi.fn(),
  downloadUrl: vi.fn(),
}))

vi.mock('@/app/components/workflow/workflow-preview', () => ({
  default: () => <div>Workflow preview</div>,
}))

const mockCreateDataset = vi.fn()
const getDraft = vi.fn()
const saveDraft = vi.fn()
const mockGetPipelineTemplateInfo = vi.fn()
const mockExportPipelineDSL = vi.fn()
const mockHandleCheckPluginDependencies = vi.fn()

// Configurable isPending for export

// Mock plugin dependencies hook
vi.mock('@/app/components/workflow/plugin-dependency/hooks', () => ({
  usePluginDependencies: () => ({
    handleCheckPluginDependencies: mockHandleCheckPluginDependencies,
  }),
}))

const createPipelineTemplate = (overrides: Partial<PipelineTemplate> = {}): PipelineTemplate => ({
  id: 'pipeline-1',
  name: 'Test Pipeline',
  description: 'Test pipeline description',
  icon: {
    icon_type: 'emoji',
    icon: '📊',
    icon_background: '#FFF4ED',
    icon_url: '',
  },
  chunk_structure: ChunkingMode.text,
  position: 1,
  ...overrides,
})

// boundary: control template and draft requests while keeping authorization reset and navigation ordering real.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'rag.pipelines.byPipelineId.workflows.draft.get': (input) => getDraft(input),
      'rag.pipelines.byPipelineId.workflows.draft.post': (input) => saveDraft(input),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'rag.pipeline.dataset.post': (input) => mockCreateDataset(input),
      'rag.pipeline.templates.byTemplateId.get': (input) => mockGetPipelineTemplateInfo(input),
      'rag.pipeline.customized.templates.byTemplateId.post': (input) =>
        mockExportPipelineDSL(input),
    }),
  }
})
const template = createPipelineTemplate()
const detailIcon = { ...template.icon, icon: '📈' }
const datasetListKey = consoleQuery.datasets.get.queryKey({ input: { query: { page: 1 } } })
const templateListKey = consoleQuery.rag.pipeline.templates.get.queryKey({
  input: { query: { type: 'customized' } },
})
function setup() {
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(datasetListKey, {
    data: [],
    total: 0,
    page: 1,
    limit: 20,
    has_more: false,
  })
  queryClient.setQueryData(templateListKey, { pipeline_templates: [] })
  render(<TemplateCard pipeline={template} type="customized" onDelete={vi.fn()} />, { queryClient })
  return queryClient
}
async function action(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  await user.click(await screen.findByRole('menuitem', { name }))
}
beforeEach(() => {
  getDraft.mockReset().mockResolvedValue({
    graph: {
      nodes: [{ id: 'tool', data: { type: 'tool', credential_source: 'end_user' } }],
      edges: [],
    },
    hash: 'initial',
  })
  saveDraft.mockReset().mockResolvedValue({ hash: 'saved', updated_at: 1 })
  mockCreateDataset
    .mockReset()
    .mockResolvedValue({ dataset_id: 'created-dataset', pipeline_id: 'created-pipeline' })
  mockExportPipelineDSL.mockReset().mockResolvedValue({ data: 'yaml_export' })
  mockHandleCheckPluginDependencies.mockReset().mockResolvedValue(undefined)
  mockGetPipelineTemplateInfo.mockReset().mockResolvedValue({
    id: 'pipeline-1',
    name: 'Test Pipeline',
    description: 'Description',
    export_data: 'yaml_template',
    icon_info: detailIcon,
    chunk_structure: 'text_model',
    graph: { nodes: [], edges: [] },
  })
})

// spec: credential-management/import-tools-into-a-knowledge-pipeline-or-snippet
it.each(['card', 'details'])(
  'creates a dataset from the %s entry and checks dependencies before navigating',
  async (entry) => {
    const user = userEvent.setup()
    const dependencies = createDeferred()
    mockHandleCheckPluginDependencies.mockReturnValueOnce(dependencies.promise)
    const queryClient = setup()
    if (entry === 'details') {
      await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.details' }))
      await user.click(
        await screen.findByRole('button', { name: 'datasetPipeline.operations.useTemplate' }),
      )
    } else
      await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.choose' }))
    await waitFor(() =>
      expect(mockHandleCheckPluginDependencies).toHaveBeenCalledWith('created-pipeline', true),
    )
    expect(mockGetPipelineTemplateInfo).toHaveBeenCalledWith({
      params: { template_id: 'pipeline-1' },
      query: { type: 'customized' },
    })
    expect(mockCreateDataset).toHaveBeenCalledExactlyOnceWith({
      body: { yaml_content: 'yaml_template', icon_info: detailIcon },
    })
    expect(queryClient.getQueryState(datasetListKey)?.isInvalidated).toBe(true)
    expect(testNavigation.router.push).not.toHaveBeenCalled()
    await act(async () => dependencies.resolve())
    await waitFor(() =>
      expect(testNavigation.router.push).toHaveBeenCalledWith('/datasets/created-dataset/pipeline'),
    )
    expect(saveDraft).toHaveBeenCalledExactlyOnceWith({
      params: { pipeline_id: 'created-pipeline' },
      body: expect.objectContaining({
        graph: {
          nodes: [{ id: 'tool', data: { type: 'tool', credential_source: 'workspace' } }],
          edges: [],
        },
        hash: 'initial',
      }),
    })
  },
)

it('navigates without a dependency check when the created dataset has no pipeline ID', async () => {
  const user = userEvent.setup()
  mockCreateDataset.mockResolvedValueOnce({ dataset_id: 'created-dataset', pipeline_id: '' })
  setup()
  await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.choose' }))
  await waitFor(() =>
    expect(testNavigation.router.push).toHaveBeenCalledWith('/datasets/created-dataset/pipeline'),
  )
  expect(mockHandleCheckPluginDependencies).not.toHaveBeenCalled()
  expect(getDraft).not.toHaveBeenCalled()
})

it.each([
  {
    stage: 'fetch',
    failStage: () => mockGetPipelineTemplateInfo.mockRejectedValueOnce(new Error('offline')),
    expectedCreateCalls: 0,
  },
  {
    stage: 'create',
    failStage: () => mockCreateDataset.mockRejectedValueOnce(new Error('offline')),
    expectedCreateCalls: 1,
  },
])(
  'keeps the template available after a $stage failure',
  async ({ failStage, expectedCreateCalls }) => {
    const user = userEvent.setup()
    failStage()
    const queryClient = setup()
    await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.choose' }))
    await waitFor(() => expect(mockToastError).toHaveBeenCalledWith('offline'))
    expect(testNavigation.router.push).not.toHaveBeenCalled()
    expect(queryClient.getQueryState(datasetListKey)?.isInvalidated).toBe(false)
    expect(mockCreateDataset).toHaveBeenCalledTimes(expectedCreateCalls)
  },
)

it('downloads the exported YAML once while an export is pending', async () => {
  const user = userEvent.setup()
  const { downloadBlob } = await import('@/utils/download')
  const response = createDeferred<{ data: string }>()
  mockExportPipelineDSL.mockReturnValueOnce(response.promise)
  setup()
  await action(user, 'datasetPipeline.operations.exportPipeline')
  await waitFor(() =>
    expect(mockExportPipelineDSL).toHaveBeenCalledExactlyOnceWith({
      params: { template_id: 'pipeline-1' },
    }),
  )
  await action(user, 'datasetPipeline.operations.exportPipeline')
  expect(mockExportPipelineDSL).toHaveBeenCalledOnce()
  await act(async () => response.resolve({ data: 'yaml_export' }))
  await waitFor(() => expect(downloadBlob).toHaveBeenCalledOnce())
  const downloaded = vi.mocked(downloadBlob).mock.calls[0]![0]
  expect(downloaded.fileName).toBe('Test Pipeline.pipeline')
  expect(await downloaded.data.text()).toBe('yaml_export')
})

it('reports an export failure without downloading a file', async () => {
  const user = userEvent.setup()
  const { downloadBlob } = await import('@/utils/download')
  mockExportPipelineDSL.mockRejectedValueOnce(new Error('offline'))
  setup()
  await action(user, 'datasetPipeline.operations.exportPipeline')
  await waitFor(() => expect(mockToastError).toHaveBeenCalledWith('offline'))
  expect(downloadBlob).not.toHaveBeenCalled()
})

it('opens editing for the chosen template and discards canceled changes', async () => {
  const user = userEvent.setup()
  setup()
  await action(user, 'datasetPipeline.operations.editInfo')
  expect(
    await screen.findByRole('textbox', { name: 'datasetPipeline.pipelineNameAndIcon' }),
  ).toHaveValue('Test Pipeline')
  await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})
