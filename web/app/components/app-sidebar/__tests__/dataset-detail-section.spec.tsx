import type {
  DatasetDetailWithPartialMembersResponse,
  RelatedAppListResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import { screen } from '@testing-library/react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetDetailSection from '../dataset-detail-section'

const testNavigation = createTestNavigation({ url: '/datasets/dataset-1/documents' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

let mockDataset: DatasetDetailWithPartialMembersResponse | undefined
let mockRelatedApps: RelatedAppListResponse | undefined
let mockIsRbacEnabled = true
let mockDeploymentEdition: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD' = 'ENTERPRISE'
let mockEvaluationEnabled = true

const render = (ui: Parameters<typeof renderWithConsoleQuery>[0]) => {
  const queryClient = createConsoleQueryClient()
  const input = { params: { dataset_id: 'dataset-1' } }
  queryClient.setQueryData(consoleQuery.datasets.byDatasetId.get.queryKey({ input }), mockDataset)
  queryClient.setQueryData(
    consoleQuery.datasets.byDatasetId.relatedApps.get.queryKey({ input }),
    mockRelatedApps,
  )
  return renderWithConsoleQuery(ui, {
    queryClient,
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: [],
    systemFeatures: {
      rbac_enabled: mockIsRbacEnabled,
      deployment_edition: mockDeploymentEdition,
    },
    features: { evaluation_enabled: mockEvaluationEnabled },
  })
}

vi.mock('../dataset-info', () => ({
  default: () => <div>dataset info</div>,
  DatasetInfoSkeleton: () => null,
}))

vi.mock('../../datasets/extra-info', () => ({
  default: () => <div>dataset extra info</div>,
}))

const createDataset = (
  overrides: Partial<DatasetDetailWithPartialMembersResponse> = {},
): DatasetDetailWithPartialMembersResponse =>
  ({
    id: 'dataset-1',
    name: 'Camera Technical Spec',
    description: '',
    provider: 'internal',
    icon_info: {
      icon: '📙',
      icon_type: 'emoji',
      icon_background: '#F0F9FF',
      icon_url: '',
    },
    doc_form: 'hierarchical_model',
    indexing_technique: 'high_quality',
    document_count: 120,
    runtime_mode: 'general',
    retrieval_model_dict: {
      search_method: 'semantic_search',
      reranking_enable: false,
      reranking_model: {
        reranking_provider_name: '',
        reranking_model_name: '',
      },
      top_k: 5,
      score_threshold_enabled: false,
      score_threshold: 0,
    },
    enable_api: true,
    permission_keys: [DatasetACLPermission.Edit],
    ...overrides,
  }) as DatasetDetailWithPartialMembersResponse

describe('DatasetDetailSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockIsRbacEnabled = true
    mockDeploymentEdition = 'ENTERPRISE'
    mockEvaluationEnabled = true
    mockDataset = createDataset()
    mockRelatedApps = {
      data: [],
      total: 5,
    }
  })

  it('hides dataset statistics without edit permission', () => {
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.Readonly],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.queryByText('dataset extra info')).not.toBeInTheDocument()
  })

  it('should render resource access navigation when dataset access config permission is granted', () => {
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.AccessConfig],
    })

    render(<DatasetDetailSection expand />)

    expect(
      screen.getByRole('link', { name: 'navigation.settings.resourceAccess' }),
    ).toHaveAttribute('href', '/datasets/dataset-1/access-config')
  })

  it('should hide resource access navigation when dataset access config permission is missing', () => {
    render(<DatasetDetailSection expand />)

    expect(
      screen.queryByRole('link', { name: 'navigation.settings.resourceAccess' }),
    ).not.toBeInTheDocument()
  })

  it('should hide resource access navigation when RBAC is disabled', () => {
    mockIsRbacEnabled = false
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.AccessConfig],
    })

    render(<DatasetDetailSection expand />)

    expect(
      screen.queryByRole('link', { name: 'navigation.settings.resourceAccess' }),
    ).not.toBeInTheDocument()
  })

  it('should hide resource access navigation on Cloud even when RBAC is enabled', () => {
    mockDeploymentEdition = 'CLOUD'
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.AccessConfig],
    })

    render(<DatasetDetailSection expand />)

    expect(
      screen.queryByRole('link', { name: 'navigation.settings.resourceAccess' }),
    ).not.toBeInTheDocument()
  })

  it('should render hit testing navigation as a link when retrieval recall permission is granted', () => {
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.RetrievalRecall],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('link', { name: 'common.datasetMenus.hitTesting' })).toHaveAttribute(
      'href',
      '/datasets/dataset-1/hitTesting',
    )
  })

  it('should disable hit testing navigation when retrieval recall permission is missing', () => {
    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('button', { name: 'common.datasetMenus.hitTesting' })).toBeDisabled()
    expect(
      screen.queryByRole('link', { name: 'common.datasetMenus.hitTesting' }),
    ).not.toBeInTheDocument()
  })

  it('should link to the knowledge graph once the dataset has opted into it', () => {
    mockDataset = createDataset({ graph_index_setting: { enabled: true } })

    render(<DatasetDetailSection expand />)

    expect(
      screen.getByRole('link', { name: 'common.datasetMenus.knowledgeGraph' }),
    ).toHaveAttribute('href', '/datasets/dataset-1/graph')
  })

  it.each([
    ['the graph is off', createDataset({ graph_index_setting: { enabled: false } })],
    // External knowledge bases are retrieved elsewhere and never have a graph.
    [
      'the dataset is external',
      createDataset({ provider: 'external', graph_index_setting: { enabled: true } }),
    ],
  ])('should hide the knowledge graph when %s', (_case, dataset) => {
    mockDataset = dataset

    render(<DatasetDetailSection expand />)

    expect(
      screen.queryByRole('link', { name: 'common.datasetMenus.knowledgeGraph' }),
    ).not.toBeInTheDocument()
  })

  it('should render evaluation for an internal dataset with pipeline-test permission', () => {
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.PipelineTest],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('link', { name: 'evaluation.title' })).toHaveAttribute(
      'href',
      '/datasets/dataset-1/evaluation',
    )
  })

  it('should disable evaluation without pipeline-test permission', () => {
    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('button', { name: 'evaluation.title' })).toBeDisabled()
  })

  it('should disable evaluation while a RAG pipeline is unpublished', () => {
    mockDataset = createDataset({
      runtime_mode: 'rag_pipeline',
      is_published: false,
      permission_keys: [DatasetACLPermission.PipelineTest],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('button', { name: 'evaluation.title' })).toBeDisabled()
  })

  it('should hide evaluation for external datasets', () => {
    mockDataset = createDataset({
      provider: 'external',
      permission_keys: [DatasetACLPermission.PipelineTest],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.queryByText('evaluation.title')).not.toBeInTheDocument()
  })

  it('should hide evaluation when the workspace cannot use or upgrade into it', () => {
    mockEvaluationEnabled = false
    mockDataset = createDataset({
      permission_keys: [DatasetACLPermission.PipelineTest],
    })

    render(<DatasetDetailSection expand />)

    expect(screen.queryByText('evaluation.title')).not.toBeInTheDocument()
  })

  it('fills the sidebar with placeholders until the dataset is loaded', async () => {
    mockDataset = undefined
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise(() => {}))

    render(<DatasetDetailSection expand />)

    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    // The request starts asynchronously; keep the pending response in place until then.
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())
    fetchMock.mockRestore()
  })
})
