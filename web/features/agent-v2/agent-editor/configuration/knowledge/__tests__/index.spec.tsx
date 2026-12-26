import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { Node, Var } from '@/app/components/workflow/types'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { zKnowledgeFsSpaceListResponse } from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { ORPCError } from '@orpc/client'
import { act, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useAtomValue } from 'jotai'
import { ReactFlowProvider } from 'reactflow'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import { WorkflowAgentMetadataFilter } from '@/app/components/workflow/nodes/agent-v2/components/knowledge-metadata-filter'
import {
  ComparisonOperator,
  LogicalOperator,
  MetadataFilteringModeEnum,
  MetadataFilteringVariableType,
} from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import { agentComposerDraftAtom } from '@/features/agent-v2/agent-composer/store'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import {
  createCatalogModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryClient, seedKnowledgeFsFeatures } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { RETRIEVE_TYPE } from '@/types/app'
import { AgentKnowledgeRetrieval } from '..'
import {
  AgentOrchestrateReadOnlyContext,
  AgentOrchestrateViewingVersionContext,
} from '../../read-only-context'
import { AgentMetadataFilterContext } from '../metadata-filter-context'

vi.mock('@/app/components/workflow/nodes/_base/hooks/use-available-var-list', () => ({
  default: vi.fn((_nodeId: string, { filterVar }: { filterVar: (value: Var) => boolean }) => ({
    availableVars: [
      {
        nodeId: 'start',
        title: 'Start',
        isStartNode: true,
        vars: [
          { variable: 'program_input', type: VarType.number },
          { variable: 'item_input', type: VarType.string },
        ].filter(filterVar),
      },
    ],
    availableNodesWithParent: [
      {
        id: 'start',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.Start, title: 'Start', desc: '' },
      } satisfies Node,
    ],
  })),
}))

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, { interval: 1, ...options })

const render = createNuqsTestRenderer(renderWithConsoleQuery)

const { getDatasets, getDataset, getSpaces, getRules } = vi.hoisted(() => ({
  getDatasets: vi.fn(),
  getDataset: vi.fn(),
  getSpaces: vi.fn(),
  getRules: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.get': getDatasets,
      'datasets.byDatasetId.get': getDataset,
      'knowledgeFs.spaces.get': getSpaces,
      'workspaces.current.modelProviders.byProvider.models.parameterRules.get': getRules,
      'workspaces.current.models.modelTypes.byModelType.get': async () => ({ data: [] }),
      'workspaces.current.defaultModel.get': async () => ({ data: null }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.modelProviders.byProvider.models.parameterRules.get': getRules,
    }),
  }
})
vi.mock('@/context/language', () => ({
  useGetLanguage: () => 'en_US',
}))
vi.mock('@/context/i18n', () => ({
  useDocLink: () => () => 'https://docs.example.com',
}))
beforeEach(() => {
  vi.mocked(useAvailableVarList).mockClear()
  getRules.mockReset().mockResolvedValue({
    data: [
      {
        name: 'temperature',
        label: { en_US: 'Temperature' },
        type: 'float',
        default: 0.7,
        min: 0,
        max: 2,
        required: false,
        options: [],
      },
    ],
  })
  getDataset
    .mockReset()
    .mockImplementation(async ({ params }: { params: { dataset_id: string } }) =>
      createDatasetFixture({ id: params.dataset_id }),
    )
  getSpaces.mockReset().mockResolvedValue({ data: [], page: 1, limit: 50, has_more: false })
  getDatasets.mockReset().mockResolvedValue({
    data: [],
    page: 1,
    limit: 50,
    total: 0,
    has_more: false,
  })
})

afterEach(() => {
  vi.useRealTimers()
})

const SPACE = '00000000-0000-4000-8000-000000000001'
const SECOND = '00000000-0000-4000-8000-000000000002'
const space = (
  id = SPACE,
  name = 'Product manual',
  available = true,
): KnowledgeFsSpaceListItemResponse => ({
  control_space_id: id,
  created_at: '2026-09-07T00:00:00Z',
  updated_at: '2026-09-07T00:00:00Z',
  knowledge_space_id: id,
  linked_apps: 0,
  owner_account_id: 'account',
  permission_keys: [
    'knowledge_space_read',
    'knowledge_space_query',
    'knowledge_space_access_config',
  ],
  resource_version: 1,
  state: 'active',
  technical_status: available ? 'available' : 'unavailable',
  visibility: 'only_me',
  technical_summary: {
    knowledge_space_id: id,
    name,
    description: 'A real knowledge space',
    revision: 1,
    slug: id,
  },
})
const binding = { id: 'docs', controlSpaceId: SPACE, name: 'Product manual' }

function Snapshot({ label = 'snapshot' }: { label?: string }) {
  const draft = useAtomValue(agentComposerDraftAtom)
  return (
    <output aria-label={label}>
      {JSON.stringify({
        prompt: draft.prompt,
        knowledge: formStateToAgentSoulConfig({ formState: draft }).knowledge,
      })}
    </output>
  )
}

function setup(
  bindings: AgentKnowledgeRetrievalItem[] = [],
  {
    enabled = true,
    viewingVersion = false,
    readOnly = false,
    label = 'snapshot',
    spaces = [space(), space(SECOND, 'Engineering')],
    hasMore = false,
    workflowNodeId = undefined as string | undefined,
  } = {},
) {
  getSpaces.mockImplementation(async (input?: { query?: { query?: string; page?: number } }) => {
    const query = input?.query
    const keyword = query?.query?.toLowerCase() ?? ''
    const filtered = keyword
      ? spaces.filter(
          (entry) =>
            entry.technical_summary?.name?.toLowerCase().includes(keyword) ||
            entry.technical_summary?.description?.toLowerCase().includes(keyword),
        )
      : spaces
    return zKnowledgeFsSpaceListResponse.parse({
      data: filtered,
      page: query?.page ?? 1,
      limit: 50,
      has_more: keyword ? false : hasMore,
    })
  })
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  const options = consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
    input: (pageParam) => ({ query: { limit: 50, page: pageParam } }),
    initialPageParam: 1,
    getNextPageParam: () => undefined,
  })
  queryClient.setQueryData(options.queryKey, {
    pages: [
      zKnowledgeFsSpaceListResponse.parse({ data: spaces, page: 1, limit: 50, has_more: hasMore }),
    ],
    pageParams: [1],
  })
  return render(
    <AgentComposerProvider
      initialDraft={{
        ...defaultAgentSoulConfigFormState,
        prompt: '[§knowledge:docs:Product manual§]',
        knowledgeRetrievals: bindings,
      }}
    >
      <AgentOrchestrateViewingVersionContext value={viewingVersion}>
        <AgentOrchestrateReadOnlyContext value={readOnly}>
          <AgentMetadataFilterContext
            value={
              workflowNodeId
                ? { nodeId: workflowNodeId, component: WorkflowAgentMetadataFilter }
                : null
            }
          >
            {workflowNodeId ? (
              <ReactFlowProvider>
                <AgentKnowledgeRetrieval />
              </ReactFlowProvider>
            ) : (
              <AgentKnowledgeRetrieval />
            )}
          </AgentMetadataFilterContext>
        </AgentOrchestrateReadOnlyContext>
      </AgentOrchestrateViewingVersionContext>
      <Snapshot label={label} />
    </AgentComposerProvider>,
    { queryClient, knowledgeFsFeatures: { agent_enabled: enabled } },
  )
}
function setupClassic(item: AgentKnowledgeRetrievalItem) {
  return setup([item], { enabled: false })
}

const snapshot = () => JSON.parse(screen.getByLabelText('snapshot').textContent ?? '{}')
const openAdd = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole('button', { name: /knowledgeRetrieval.add/ }))
  return screen.findByRole('dialog', { name: /knowledgeRetrieval.dialog.title/ })
}
const openEdit = async (user: ReturnType<typeof userEvent.setup>, name?: string) => {
  await user.click(
    screen.getByRole('button', {
      name: name ? new RegExp(`knowledgeRetrieval.edit.*${name}`) : /knowledgeRetrieval.edit/,
    }),
  )
  return screen.findByRole('dialog', name ? { name } : undefined)
}
const openPendingSettings = async (
  user: ReturnType<typeof userEvent.setup>,
  addDialog: HTMLElement,
  name: string,
) => {
  await user.click(
    within(addDialog).getByRole('button', {
      name: new RegExp(`operation.settings.*${name}`),
    }),
  )
  return screen.findByRole('dialog', { name })
}

const datasetPage = (data = [createDatasetFixture()]) => ({
  data,
  page: 1,
  limit: 50,
  total: data.length,
  has_more: false,
})

async function openDatasetPicker(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  await user.click(
    await within(dialog).findByRole('button', {
      name: /operation.add.*nodes.knowledgeRetrieval.knowledge/,
    }),
  )
  return screen.findByRole('dialog', { name: /feature.dataSet.selectTitle/ })
}

async function confirmDatasetPicker(user: ReturnType<typeof userEvent.setup>, picker: HTMLElement) {
  await user.click(within(picker).getByRole('button', { name: 'common.operation.add' }))
  await waitFor(() => expect(picker).not.toBeInTheDocument())
}

async function toggleDatasets(
  user: ReturnType<typeof userEvent.setup>,
  dialog: HTMLElement,
  names: RegExp[],
) {
  const picker = await openDatasetPicker(user, dialog)
  for (const name of names) await user.click(await within(picker).findByRole('button', { name }))
  await confirmDatasetPicker(user, picker)
}

describe('shared knowledge binding dialogs', () => {
  it.each([
    ['string', 'item_input', 'program_input', ComparisonOperator.is],
    ['number', 'program_input', 'item_input', ComparisonOperator.equal],
  ] as const)(
    'saves a matching workflow variable for %s metadata in the edit dialog',
    async (metadataType, variableName, otherTypeVariable, comparisonOperator) => {
      const user = userEvent.setup({ delay: null })
      const dataset = createDatasetFixture({
        doc_metadata: [{ id: 'guide-metadata', name: 'guide_id', type: metadataType }],
      })
      getDataset.mockResolvedValue(dataset)
      setup(
        [
          {
            id: 'classic',
            name: 'Guide retrieval',
            selectedDatasets: [dataset],
            metadataFilterMode: MetadataFilteringModeEnum.manual,
            metadataFilteringConditions: {
              logical_operator: LogicalOperator.and,
              conditions: [
                {
                  id: 'condition-1',
                  metadata_id: 'guide-metadata',
                  name: 'guide_id',
                  comparison_operator: comparisonOperator,
                  value: metadataType === 'number' ? 1 : 'previous',
                },
              ],
            },
          },
        ],
        { enabled: false, workflowNodeId: 'agent-node' },
      )
      expect(useAvailableVarList).not.toHaveBeenCalled()
      const dialog = await openEdit(user, 'Guide retrieval')
      await waitFor(() =>
        expect(useAvailableVarList).toHaveBeenCalledWith('agent-node', expect.any(Object)),
      )
      await user.click(await screen.findByRole('button', { name: /metadata.panel.conditions/ }))
      await user.click(screen.getByRole('button', { name: 'Constant' }))
      await user.click(screen.getByText('Variable', { exact: true }))
      await user.click(
        screen.getByText('workflowModels.nodes.knowledgeRetrieval.metadata.panel.select'),
      )
      expect(screen.queryByText(otherTypeVariable)).not.toBeInTheDocument()
      await user.click(screen.getByText(variableName))
      await user.keyboard('{Escape}')
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(
        snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions[0],
      ).toMatchObject({
        name: 'guide_id',
        value: `{{#start.${variableName}#}}`,
      })
    },
  )

  beforeEach(() => getDatasets.mockResolvedValue(datasetPage()))

  async function selectClassicKnowledgeAndAdd(enabled: boolean) {
    const user = userEvent.setup({ delay: null })
    setup([binding], { enabled })
    const dialog = await openAdd(user)
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Test Dataset' }))
    expect(snapshot().knowledge.sets).toEqual([])
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets[0]).toMatchObject({
      name: 'Test Dataset',
      datasets: [{ id: TEST_DATASET_ID }],
      query: { mode: 'generated_query' },
    })
    expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: binding.id })
  }

  it('selects Classic knowledge and commits only on add when KnowledgeFS is enabled', async () => {
    await selectClassicKnowledgeAndAdd(true)
    expect(screen.getAllByRole('heading')).toHaveLength(1)
  })

  it('selects Classic knowledge and commits only on add when KnowledgeFS is disabled', async () => {
    await selectClassicKnowledgeAndAdd(false)
    expect(screen.getAllByRole('heading')).toHaveLength(1)
    expect(screen.queryByText('Product manual')).not.toBeInTheDocument()
    expect(getSpaces).not.toHaveBeenCalled()
  })

  it('edits standalone metadata without a Workflow graph scope', async () => {
    const user = userEvent.setup({ delay: null })
    setupClassic({
      id: 'classic',
      name: 'Saved search',
      datasetRefs: [{ id: 'dataset-1' }],
      metadataFilterMode: MetadataFilteringModeEnum.manual,
    })
    const dialog = await openEdit(user, 'Saved search')
    expect(
      await screen.findByRole('button', { name: /metadata.panel.conditions/ }),
    ).toBeInTheDocument()
    expect(useAvailableVarList).not.toHaveBeenCalled()
    await user.click(within(dialog).getByRole('button', { name: /operation.cancel/ }))
    expect(snapshot().knowledge.sets[0].name).toBe('Saved search')
  })

  it('discards Classic edits and pending Add selections on cancel while keeping existing bindings locked as Added', async () => {
    const user = userEvent.setup({ delay: null })
    getDatasets.mockResolvedValue(
      datasetPage([
        createDatasetFixture({ id: TEST_DATASET_ID, name: 'Saved docs' }),
        createDatasetFixture({ id: 'dataset-2', name: 'Extra docs' }),
      ]),
    )
    setupClassic({ id: 'classic', name: 'Saved search', datasetRefs: [{ id: TEST_DATASET_ID }] })
    const editDialog = await openEdit(user, 'Saved search')
    const name = within(editDialog).getByRole('textbox', { name: /dialog.nameLabel/ })
    await user.clear(name)
    await user.type(name, 'Unsaved')
    await user.click(within(editDialog).getByRole('button', { name: /operation.cancel/ }))
    expect(snapshot().knowledge.sets[0].name).toBe('Saved search')

    let addDialog = await openAdd(user)
    const savedCheckbox = within(addDialog).getByRole('checkbox', { name: 'Saved search' })
    expect(savedCheckbox).toBeChecked()
    expect(savedCheckbox).toHaveAttribute('aria-disabled', 'true')
    expect(within(addDialog).getByText(/operation.added/)).toBeVisible()
    await user.click(await within(addDialog).findByRole('checkbox', { name: 'Extra docs' }))
    expect(within(addDialog).getByRole('checkbox', { name: 'Extra docs' })).toBeChecked()
    await user.click(within(addDialog).getByRole('button', { name: /operation.cancel/ }))
    expect(snapshot().knowledge.sets).toHaveLength(1)

    addDialog = await openAdd(user)
    expect(await within(addDialog).findByRole('checkbox', { name: 'Extra docs' })).not.toBeChecked()
  })

  it('preserves existing dataset groups, retrieval settings and stable prompt references', async () => {
    const user = userEvent.setup({ delay: null })
    setupClassic({
      id: 'docs',
      name: 'Product manual',
      datasetRefs: [{ id: TEST_DATASET_ID }, { id: 'dataset-2' }],
      queryMode: 'custom',
      customQuery: 'original question',
      metadataFilterMode: MetadataFilteringModeEnum.manual,
      metadataFilteringConditions: {
        logical_operator: LogicalOperator.and,
        conditions: [
          {
            id: 'condition',
            name: 'author',
            comparison_operator: ComparisonOperator.is,
            value: 'Ada',
          },
        ],
      },
      multipleRetrievalConfig: { top_k: 7, score_threshold: 0.4, reranking_enable: false },
    })
    const original = snapshot().knowledge.sets[0]
    const dialog = await openEdit(user, 'Product manual')
    expect(await within(dialog).findByRole('textbox', { name: /customInputLabel/ })).toHaveValue(
      'original question',
    )
    await user.click(
      within(dialog).getByRole('button', {
        name: /operation.add.*nodes.knowledgeRetrieval.knowledge/,
      }),
    )
    const unchangedPicker = await screen.findByRole('dialog', {
      name: /feature.dataSet.selectTitle/,
    })
    await user.click(within(unchangedPicker).getByRole('button', { name: 'common.operation.add' }))
    await waitFor(() => expect(unchangedPicker).not.toBeInTheDocument())
    const name = within(dialog).getByRole('textbox', { name: /dialog.nameLabel/ })
    await user.clear(name)
    await user.type(name, 'Renamed search')
    expect(snapshot().knowledge.sets[0]).toEqual(original)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets).toEqual([{ ...original, name: 'Renamed search' }])
    expect(snapshot().prompt).toContain('Renamed search')
  })

  it('keeps all KnowledgeFS UI and requests hidden while preserving disabled bindings', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = setupClassic({ ...binding, isMissing: true })
    queryClient.removeQueries({ queryKey: consoleQuery.knowledgeFs.spaces.get.queryKey() })
    const dialog = await openAdd(user)
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Test Dataset' }))
    expect(dialog.textContent).not.toMatch(/knowledgeFs|view.classic/)
    expect(within(dialog).queryByText('Product manual')).not.toBeInTheDocument()
    const settingsDialog = await openPendingSettings(user, dialog, 'Test Dataset')
    expect(settingsDialog.textContent).not.toMatch(/knowledgeFs/)
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets).toHaveLength(1)
    expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: 'docs', is_missing: true })
    expect(getSpaces).not.toHaveBeenCalled()
  })

  it('validates Classic settings in nested dialog and applies both sources together', async () => {
    const user = userEvent.setup({ delay: null })
    setup()
    const dialog = await openAdd(user)
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Test Dataset' }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
    const settingsDialog = await openPendingSettings(user, dialog, 'Test Dataset')
    await user.click(within(settingsDialog).getByRole('radio', { name: /dialog.query.custom$/ }))
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    expect(within(settingsDialog).getAllByRole('alert').length).toBeGreaterThan(0)
    expect(snapshot().knowledge).toEqual({ sets: [], spaces: [] })
    await user.type(
      within(settingsDialog).getByRole('textbox', { name: /customInputLabel/ }),
      'support question',
    )
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())
    expect(snapshot().knowledge).toEqual({ sets: [], spaces: [] })
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets[0].query).toEqual({
      mode: 'user_query',
      value: 'support question',
    })
    expect(snapshot().knowledge.spaces).toHaveLength(1)
  })

  it('preserves single retrieval and its model when settings are only inspected', async () => {
    const user = userEvent.setup({ delay: null })
    setupClassic({
      id: 'classic',
      name: 'Saved search',
      selectedDatasets: [createDatasetFixture()],
      retrievalMode: RETRIEVE_TYPE.oneWay,
      singleRetrievalConfig: {
        model: {
          provider: 'openai',
          name: 'gpt-4o',
          mode: 'chat',
          completion_params: { temperature: 0.2 },
        },
      },
    })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved search')
    await user.click(within(dialog).getByRole('button', { name: 'dataset.retrievalSettings' }))
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge).toEqual(original)
  })

  it('rejects names used by hidden bindings without validating their unavailable state', async () => {
    const user = userEvent.setup({ delay: null })
    setup(
      [
        { ...binding, isMissing: true },
        { id: 'classic', name: 'Saved search', selectedDatasets: [createDatasetFixture()] },
      ],
      { enabled: false },
    )
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved search')
    const name = within(dialog).getByRole('textbox', { name: /dialog.nameLabel/ })
    await user.clear(name)
    await user.type(name, '  pRoDuCt MaNuAl  ')
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(name).toHaveAttribute('aria-invalid', 'true')
    expect(name).toHaveAccessibleDescription(/keyAlreadyExists/)
    expect(snapshot().knowledge).toEqual(original)
    expect(dialog.textContent).not.toMatch(/knowledgeFs/)
    await user.clear(name)
    await user.type(name, 'Distinct search')
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].name).toBe('Distinct search')
    expect(snapshot().knowledge.spaces).toEqual(original.spaces)
    expect(getSpaces).not.toHaveBeenCalled()
  })

  it('stages changes to an existing dataset group until save', async () => {
    const user = userEvent.setup({ delay: null })
    const first = createDatasetFixture()
    const second = createDatasetFixture({ id: 'dataset-2', name: 'Second dataset' })
    getDatasets.mockResolvedValue(datasetPage([first, second]))
    setupClassic({ id: 'group', name: 'Saved group', selectedDatasets: [first] })
    const dialog = await openEdit(user, 'Saved group')
    await toggleDatasets(user, dialog, [/Second dataset/])
    expect(snapshot().knowledge.sets[0].datasets).toHaveLength(1)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets).toHaveLength(1)
    expect(snapshot().knowledge.sets[0]).toMatchObject({
      id: 'group',
      name: 'Saved group',
      datasets: [{ id: first.id }, { id: second.id }],
    })
  })

  it('edits and removes imported metadata conditions independently when their row IDs are missing', async () => {
    const user = userEvent.setup({ delay: null })
    getDataset.mockResolvedValue(
      createDatasetFixture({
        doc_metadata: ['topic', 'author', 'language'].map((name) => ({
          id: name,
          name,
          type: 'string',
        })),
      }),
    )
    const config = formStateToAgentSoulConfig({
      formState: {
        ...defaultAgentSoulConfigFormState,
        knowledgeRetrievals: [
          { id: 'classic', name: 'Imported search', datasetRefs: [{ id: TEST_DATASET_ID }] },
        ],
      },
    })
    config.knowledge!.sets![0]!.metadata_filtering = {
      mode: 'manual',
      conditions: {
        logical_operator: 'and',
        conditions: [
          { name: 'topic', comparison_operator: 'is', value: 'agents' },
          { name: 'author', comparison_operator: 'is', value: 'Ada' },
          { id: 'existing-id', name: 'language', comparison_operator: 'is', value: 'en' },
        ],
      },
    }
    setup(agentSoulConfigToFormState(config).knowledgeRetrievals, { enabled: false })
    let dialog = await openEdit(user, 'Imported search')
    const conditionsButton = await within(dialog).findByRole('button', {
      name: /metadata.panel.conditions/,
    })
    await user.click(conditionsButton)
    const author = within(screen.getByRole('group', { name: 'author' }))
    await user.clear(author.getByRole('textbox'))
    await user.type(author.getByRole('textbox'), 'Grace')
    expect(within(screen.getByRole('group', { name: 'topic' })).getByRole('textbox')).toHaveValue(
      'agents',
    )
    await user.click(
      within(screen.getByRole('group', { name: 'topic' })).getByRole('button', {
        name: 'common.operation.remove',
      }),
    )
    expect(screen.getByRole('group', { name: 'author' })).toBeVisible()
    expect(screen.queryByRole('group', { name: 'topic' })).not.toBeInTheDocument()
    await user.click(conditionsButton)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    const saved = snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions
    expect(saved).toEqual([
      expect.objectContaining({ id: expect.any(String), name: 'author', value: 'Grace' }),
      expect.objectContaining({ id: 'existing-id', name: 'language', value: 'en' }),
    ])
    expect(saved[0].id).not.toBe(saved[1].id)
    dialog = await openEdit(user, 'Imported search')
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions).toEqual(saved)
  })

  it('blocks a mixed-index group without a required reranker and allows correcting the dataset selection', async () => {
    const user = userEvent.setup({ delay: null })
    const first = createDatasetFixture()
    const second = createDatasetFixture({
      id: 'dataset-2',
      name: 'Economy docs',
      indexing_technique: 'economy',
    })
    getDatasets.mockResolvedValue(datasetPage([first, second]))
    setupClassic({ id: 'group', name: 'Saved group', selectedDatasets: [first] })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved group')
    await toggleDatasets(user, dialog, [/Economy docs/])
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert')[0]?.textContent).toMatch(/rerankModel/)
    expect(snapshot().knowledge).toEqual(original)
    await toggleDatasets(user, dialog, [/Economy docs/])
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(snapshot().knowledge.sets[0]).toMatchObject({
      datasets: [{ id: first.id }],
      retrieval: { reranking_mode: 'weighted_score', reranking_enable: true },
    })
  })

  it('requires a reranker when same-name embedding models come from different providers', async () => {
    const user = userEvent.setup({ delay: null })
    const first = createDatasetFixture()
    const second = createDatasetFixture({
      id: 'dataset-2',
      name: 'Azure docs',
      embedding_model_provider: 'azure_openai',
    })
    getDatasets.mockResolvedValue(datasetPage([first, second]))
    setupClassic({ id: 'group', name: 'Saved group', selectedDatasets: [first] })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved group')
    await toggleDatasets(user, dialog, [/Azure docs/])
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert')[0]?.textContent).toMatch(/rerankModel/)
    expect(snapshot().knowledge).toEqual(original)
  })

  it('stages retrieval limit edits and discards them when the settings dialog is cancelled', async () => {
    const user = userEvent.setup({ delay: null })
    setupClassic({
      id: 'classic',
      name: 'Saved search',
      selectedDatasets: [createDatasetFixture()],
      multipleRetrievalConfig: { top_k: 4, score_threshold: null, reranking_enable: false },
    })
    const editLimit = async (dialog: HTMLElement) => {
      await user.click(within(dialog).getByRole('button', { name: 'dataset.retrievalSettings' }))
      const topK = screen.getByRole('textbox', { name: 'appDebug.datasetConfig.top_k' })
      expect(topK).toHaveValue('4')
      await user.clear(topK)
      await user.type(topK, '8')
      await user.tab()
      await user.keyboard('{Escape}')
    }
    let dialog = await openEdit(user, 'Saved search')
    await editLimit(dialog)
    await user.click(within(dialog).getByRole('button', { name: /operation.cancel/ }))
    expect(snapshot().knowledge.sets[0].retrieval.top_k).toBe(4)
    dialog = await openEdit(user, 'Saved search')
    await editLimit(dialog)
    expect(snapshot().knowledge.sets[0].retrieval.top_k).toBe(4)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].retrieval).toMatchObject({
      mode: 'multiple',
      top_k: 8,
      reranking_mode: 'weighted_score',
      reranking_enable: true,
    })
  })

  it('removes a dataset with an unavailable embedding model before selecting a replacement', async () => {
    const user = userEvent.setup({ delay: null })
    const unavailable = createDatasetFixture({
      name: 'Unavailable docs',
      embedding_available: false,
    })
    const replacement = createDatasetFixture({ id: 'replacement', name: 'Replacement docs' })
    getDataset.mockResolvedValue(unavailable)
    getDatasets.mockResolvedValue(datasetPage([unavailable, replacement]))
    setupClassic({
      id: 'group',
      name: 'Saved group',
      datasetRefs: [{ id: unavailable.id, name: unavailable.name }],
      queryMode: 'custom',
      customQuery: 'support question',
      multipleRetrievalConfig: { top_k: 7, score_threshold: 0.4, reranking_enable: false },
    })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved group')
    await user.click(
      await within(dialog).findByRole('button', {
        name: 'common.operation.remove Unavailable docs',
      }),
    )
    const picker = await openDatasetPicker(user, dialog)
    expect(await within(picker).findByRole('button', { name: /Unavailable docs/ })).toBeDisabled()
    await user.click(within(picker).getByRole('button', { name: /Replacement docs/ }))
    await confirmDatasetPicker(user, picker)
    expect(snapshot().knowledge).toEqual(original)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets).toEqual([
      expect.objectContaining({
        id: 'group',
        name: 'Saved group',
        datasets: [expect.objectContaining({ id: replacement.id })],
        query: { mode: 'user_query', value: 'support question' },
        retrieval: expect.objectContaining({ top_k: 7, score_threshold: 0.4 }),
      }),
    ])
  })

  async function replaceMetadataFilterDataset({
    from,
    to,
    operator,
    value,
    keepOriginal = false,
  }: {
    from: 'string' | 'number' | 'time'
    to: 'string' | 'number' | 'time'
    operator: ComparisonOperator
    value: string | number | string[] | null | undefined
    keepOriginal?: boolean
  }) {
    const user = userEvent.setup({ delay: null })
    const source = createDatasetFixture({
      name: 'Original docs',
      doc_metadata: [{ id: 'old-code', name: 'code', type: from }],
    })
    const replacement = createDatasetFixture({
      id: 'replacement',
      name: 'Replacement docs',
      doc_metadata: [{ id: 'new-code', name: 'code', type: to }],
    })
    getDatasets.mockResolvedValue(datasetPage([source, replacement]))
    setupClassic({
      id: 'group',
      name: 'Saved group',
      selectedDatasets: [source],
      metadataFilterMode: MetadataFilteringModeEnum.manual,
      metadataFilteringConditions: {
        logical_operator: LogicalOperator.and,
        conditions: [
          {
            id: 'condition',
            metadata_id: 'old-code',
            name: 'code',
            comparison_operator: operator,
            value,
          },
        ],
      },
    })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved group')
    const picker = await openDatasetPicker(user, dialog)
    if (!keepOriginal)
      await user.click(await within(picker).findByRole('button', { name: /Original docs/ }))
    await user.click(await within(picker).findByRole('button', { name: /Replacement docs/ }))
    await confirmDatasetPicker(user, picker)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    return { dialog, original }
  }

  it.each([
    {
      title: 'retains compatible empty-value conditions',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.empty,
      value: undefined,
    },
    {
      title: 'retains compatible timestamp conditions',
      from: MetadataFilteringVariableType.time,
      to: MetadataFilteringVariableType.time,
      operator: ComparisonOperator.after,
      value: 1700000000,
    },
    {
      title: 'retains numeric workflow variable conditions',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.equal,
      value: '{{#start.program_input#}}',
    },
    {
      title: 'retains compatible numeric conditions',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.equal,
      value: 12,
    },
    {
      title: 'retains compatible list membership conditions',
      from: MetadataFilteringVariableType.string,
      to: MetadataFilteringVariableType.string,
      operator: ComparisonOperator.in,
      value: ['abc', 'def'],
    },
  ])('$title when changing datasets', async ({ from, to, operator, value }) => {
    const { dialog } = await replaceMetadataFilterDataset({ from, to, operator, value })
    expect(dialog).not.toBeInTheDocument()
    expect(snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions).toEqual([
      {
        id: 'condition',
        metadata_id: 'new-code',
        name: 'code',
        comparison_operator: operator,
        value,
      },
    ])
  })

  it.each([
    {
      title: 'rejects unsupported operators even when field types match',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.contains,
      value: 12,
      keepOriginal: false,
    },
    {
      title: 'requires reconfiguration when the field type changes',
      from: MetadataFilteringVariableType.string,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.empty,
      value: undefined,
      keepOriginal: false,
    },
    {
      title: 'rejects string operators on a replacement numeric field',
      from: MetadataFilteringVariableType.string,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.contains,
      value: 'abc',
      keepOriginal: false,
    },
    {
      title: 'rejects nonnumeric values on numeric fields',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.equal,
      value: 'abc',
      keepOriginal: false,
    },
    {
      title: 'rejects interpolated text on numeric fields',
      from: MetadataFilteringVariableType.number,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.equal,
      value: 'prefix-{{#start.program_input#}}',
      keepOriginal: false,
    },
    {
      title: 'rejects same-name fields with conflicting types within a group',
      from: MetadataFilteringVariableType.string,
      to: MetadataFilteringVariableType.number,
      operator: ComparisonOperator.contains,
      value: 'abc',
      keepOriginal: true,
    },
  ])('$title when changing datasets', async (caseParams) => {
    const { dialog, original } = await replaceMetadataFilterDataset(caseParams)
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert')[0]?.textContent).toMatch(
      /metadata.panel.conditions/,
    )
    expect(snapshot().knowledge).toEqual(original)
  })

  it('retains Classic bindings when dataset lookup fails and supports retry', async () => {
    const user = userEvent.setup({ delay: null })
    getDataset.mockRejectedValue(new ORPCError('FORBIDDEN', { status: 403 }))
    setupClassic({ id: 'classic', name: 'Saved search', datasetRefs: [{ id: TEST_DATASET_ID }] })
    const dialog = await openEdit(user, 'Saved search')
    expect(await within(dialog).findByRole('alert')).toBeVisible()
    expect(snapshot().knowledge.sets[0].datasets).toEqual([{ id: TEST_DATASET_ID }])
    getDataset.mockResolvedValue(createDatasetFixture())
    await user.click(within(dialog).getByRole('button', { name: /operation.retry/ }))
    expect(await within(dialog).findByRole('radio', { name: /dialog.query.agent$/ })).toBeVisible()
  })

  it.each([false, true])(
    'replaces deleted datasets without losing the group identity or saved settings (retained dataset=%s)',
    async (hasRetainedDataset) => {
      const user = userEvent.setup({ delay: null })
      const retained = createDatasetFixture({
        name: 'Retained docs',
        doc_metadata: [{ id: 'topic-retained', name: 'topic', type: 'string' }],
      })
      const replacement = createDatasetFixture({
        id: 'replacement',
        name: 'Replacement docs',
        doc_metadata: [{ id: 'topic-replacement', name: 'topic', type: 'string' }],
      })
      getDataset.mockImplementation(async ({ params }: { params: { dataset_id: string } }) => {
        if (params.dataset_id.startsWith('deleted'))
          throw new ORPCError('NOT_FOUND', { status: 404 })
        return retained
      })
      getDatasets.mockResolvedValue(datasetPage([retained, replacement]))
      setupClassic({
        id: 'saved-group',
        name: 'Saved group',
        datasetRefs: [
          ...(hasRetainedDataset ? [{ id: retained.id, name: retained.name }] : []),
          { id: 'deleted', name: 'Deleted docs' },
          { id: 'deleted-2', name: 'Other missing docs' },
        ],
        queryMode: 'custom',
        customQuery: 'support question',
        multipleRetrievalConfig: { top_k: 7, score_threshold: 0.4, reranking_enable: false },
        metadataFilterMode: MetadataFilteringModeEnum.manual,
        metadataFilteringConditions: {
          logical_operator: LogicalOperator.and,
          conditions: [
            {
              id: 'topic-condition',
              name: 'topic',
              comparison_operator: ComparisonOperator.is,
              value: 'agents',
            },
          ],
        },
      })
      const original = snapshot().knowledge
      const dialog = await openEdit(user, 'Saved group')
      await user.click(
        await within(dialog).findByRole('button', { name: 'common.operation.remove Deleted docs' }),
      )
      await user.click(
        within(dialog).getByRole('button', { name: 'common.operation.remove Other missing docs' }),
      )
      await toggleDatasets(user, dialog, [/Replacement docs/])
      expect(snapshot().knowledge).toEqual(original)
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      const retainedDatasetMatcher = expect.objectContaining({ id: retained.id })
      const replacementDatasetMatcher = expect.objectContaining({ id: replacement.id })
      const expectedDatasets = hasRetainedDataset
        ? [retainedDatasetMatcher, replacementDatasetMatcher]
        : [replacementDatasetMatcher]
      expect(snapshot().knowledge.sets).toEqual([
        expect.objectContaining({
          id: 'saved-group',
          name: 'Saved group',
          datasets: expectedDatasets,
          query: { mode: 'user_query', value: 'support question' },
          retrieval: expect.objectContaining({ top_k: 7, score_threshold: 0.4 }),
          metadata_filtering: {
            mode: 'manual',
            conditions: {
              logical_operator: 'and',
              conditions: [
                {
                  id: 'topic-condition',
                  metadata_id: hasRetainedDataset ? 'topic-retained' : 'topic-replacement',
                  name: 'topic',
                  comparison_operator: 'is',
                  value: 'agents',
                },
              ],
            },
          },
        }),
      ])
    },
  )

  async function replaceWithMetadataDatasets(hasSharedField: boolean) {
    const user = userEvent.setup({ delay: null })
    const originalDataset = createDatasetFixture({
      name: 'Original docs',
      doc_metadata: [
        { id: 'topic-old', name: 'topic', type: 'string' },
        { id: 'language-old', name: 'language', type: 'string' },
      ],
    })
    const replacement = createDatasetFixture({
      id: 'replacement',
      name: 'Replacement docs',
      doc_metadata: hasSharedField
        ? [{ id: 'language-new', name: 'language', type: 'string' }]
        : [],
    })
    getDatasets.mockResolvedValue(datasetPage([originalDataset, replacement]))
    setupClassic({
      id: 'group',
      name: 'Saved group',
      selectedDatasets: [originalDataset],
      metadataFilterMode: MetadataFilteringModeEnum.manual,
      metadataFilteringConditions: {
        logical_operator: LogicalOperator.and,
        conditions: [
          {
            id: 'topic-condition',
            metadata_id: 'topic-old',
            name: 'topic',
            comparison_operator: ComparisonOperator.is,
            value: 'agents',
          },
          {
            id: 'language-condition',
            metadata_id: 'language-old',
            name: 'language',
            comparison_operator: ComparisonOperator.is,
            value: 'en',
          },
        ],
      },
    })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved group')
    const picker = await openDatasetPicker(user, dialog)
    await user.click(await within(picker).findByRole('button', { name: /Original docs/ }))
    await user.click(within(picker).getByRole('button', { name: /Replacement docs/ }))
    await confirmDatasetPicker(user, picker)
    expect(snapshot().knowledge).toEqual(original)
    const conditions = within(dialog).getByRole('button', { name: /metadata.panel.conditions/ })
    await user.click(conditions)
    expect(screen.queryByRole('group', { name: 'topic' })).not.toBeInTheDocument()
    expect(screen.queryByDisplayValue('agents')).not.toBeInTheDocument()
    return { user, dialog, conditions, original, replacement }
  }

  it('retains compatible metadata after replacing datasets when a shared field exists', async () => {
    const { user, dialog, conditions, replacement } = await replaceWithMetadataDatasets(true)
    expect(
      within(screen.getByRole('group', { name: 'language' })).getByRole('textbox'),
    ).toHaveValue('en')
    await user.click(conditions)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions).toEqual([
      {
        id: 'language-condition',
        metadata_id: 'language-new',
        name: 'language',
        comparison_operator: 'is',
        value: 'en',
      },
    ])
    expect(snapshot().knowledge.sets[0].datasets).toEqual([
      expect.objectContaining({ id: replacement.id }),
    ])
  })

  it('cleans incompatible metadata after replacing datasets when no shared field exists', async () => {
    const { user, dialog, conditions, original, replacement } =
      await replaceWithMetadataDatasets(false)
    await user.click(conditions)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert')[0]?.textContent).toMatch(
      /metadata.panel.conditions/,
    )
    expect(snapshot().knowledge).toEqual(original)
    await user.click(within(dialog).getByRole('button', { name: /metadata.options.manual.title/ }))
    await user.click(
      await screen.findByRole('menuitemradio', { name: /metadata.options.disabled.title/ }),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].metadata_filtering).toEqual({ mode: 'disabled' })
    expect(snapshot().knowledge.sets[0].datasets).toEqual([
      expect.objectContaining({ id: replacement.id }),
    ])
  })

  it.each(['zero', 'empty operator'])(
    'blocks an unfilled metadata value and accepts correction with %s',
    async (correction) => {
      const user = userEvent.setup({ delay: null })
      const dataset = createDatasetFixture({
        doc_metadata: [{ id: 'price', name: 'price', type: 'number' }],
      })
      setupClassic({ id: 'classic', name: 'Saved search', selectedDatasets: [dataset] })
      const original = snapshot().knowledge
      const dialog = await openEdit(user, 'Saved search')
      await user.click(
        within(dialog).getByRole('button', { name: /metadata.options.disabled.title/ }),
      )
      await user.click(
        await screen.findByRole('menuitemradio', { name: /metadata.options.manual.title/ }),
      )
      const conditions = within(dialog).getByRole('button', { name: /metadata.panel.conditions/ })
      await user.click(conditions)
      await user.click(
        screen.getByRole('button', {
          name: 'workflowModels.nodes.knowledgeRetrieval.metadata.panel.add',
        }),
      )
      await user.click(
        within(await screen.findByRole('menu')).getByRole('menuitem', { name: /price/ }),
      )
      await user.click(conditions)
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      expect(dialog).toBeInTheDocument()
      expect(within(dialog).getByText(/valueOfVarRequired.*price/)).toBeVisible()
      expect(snapshot().knowledge).toEqual(original)
      await user.click(conditions)
      const price = within(screen.getByRole('group', { name: 'price' }))
      if (correction === 'zero') {
        await user.type(price.getByRole('textbox'), '0')
        await user.tab()
      } else {
        await user.click(price.getByRole('button', { name: '=' }))
        await user.click(screen.getByText('workflowLogic.nodes.ifElse.comparisonOperator.empty'))
      }
      await user.click(conditions)
      expect(within(dialog).queryByText(/valueOfVarRequired.*price/)).not.toBeInTheDocument()
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      expect(snapshot().knowledge.sets[0].metadata_filtering.conditions.conditions).toEqual([
        expect.objectContaining({
          name: 'price',
          comparison_operator: correction === 'zero' ? '=' : 'empty',
          ...(correction === 'zero' ? { value: 0 } : {}),
        }),
      ])
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    },
  )

  it('saves edited metadata conditions and their logical operator only on save', async () => {
    const user = userEvent.setup({ delay: null })
    const dataset = createDatasetFixture({
      doc_metadata: [
        { id: 'topic', name: 'topic', type: 'string' },
        { id: 'author', name: 'author', type: 'string' },
      ],
    })
    setupClassic({ id: 'classic', name: 'Saved search', selectedDatasets: [dataset] })
    const original = snapshot().knowledge
    const dialog = await openEdit(user, 'Saved search')
    await user.click(
      within(dialog).getByRole('button', { name: /metadata.options.disabled.title/ }),
    )
    await user.click(
      await screen.findByRole('menuitemradio', { name: /metadata.options.manual.title/ }),
    )
    await user.click(within(dialog).getByRole('button', { name: /metadata.panel.conditions/ }))
    const addCondition = async (name: string) => {
      await user.click(
        screen.getByRole('button', {
          name: 'workflowModels.nodes.knowledgeRetrieval.metadata.panel.add',
        }),
      )
      await user.click(
        within(await screen.findByRole('menu')).getByRole('menuitem', { name: new RegExp(name) }),
      )
    }
    await addCondition('topic')
    await user.type(
      within(screen.getByRole('group', { name: 'topic' })).getByRole('textbox'),
      'agent',
    )
    await addCondition('author')
    const author = within(screen.getByRole('group', { name: 'author' }))
    await user.type(author.getByRole('textbox'), 'Ada')
    await user.click(screen.getByText('AND'))
    await user.click(
      within(screen.getByRole('group', { name: 'topic' })).getByRole('button', {
        name: 'common.operation.remove',
      }),
    )
    await user.click(within(dialog).getByRole('button', { name: /metadata.panel.conditions/ }))
    expect(snapshot().knowledge).toEqual(original)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.sets[0].metadata_filtering).toEqual({
      mode: 'manual',
      conditions: {
        logical_operator: 'or',
        conditions: [
          expect.objectContaining({
            name: 'author',
            metadata_id: 'author',
            comparison_operator: 'is',
            value: 'Ada',
          }),
        ],
      },
    })
  })

  it.each(['single retrieval', 'automatic metadata'] as const)(
    'saves the %s model and parameters through the settings dialog',
    async (target) => {
      const user = userEvent.setup({ delay: null })
      const { queryClient } = setupClassic({
        id: 'classic',
        name: 'Saved search',
        selectedDatasets: [createDatasetFixture()],
        ...(target === 'single retrieval'
          ? {
              retrievalMode: RETRIEVE_TYPE.oneWay,
              singleRetrievalConfig: {
                model: {
                  provider: 'openai',
                  name: 'gpt-4',
                  mode: 'chat',
                  completion_params: { temperature: 0.7 },
                },
              },
            }
          : {}),
      })
      seedModelProviderQueries(queryClient, [
        createModelCatalogFixture({
          models: [
            createCatalogModelFixture({ model_properties: { mode: 'chat' } }),
            createCatalogModelFixture({
              model: 'gpt-4.1',
              label: { en_US: 'GPT-4.1' },
              model_properties: { mode: 'chat' },
            }),
          ],
        }),
      ])
      const original = snapshot().knowledge
      const dialog = await openEdit(user, 'Saved search')
      if (target === 'single retrieval') {
        await user.click(within(dialog).getByRole('button', { name: 'dataset.retrievalSettings' }))
        await user.click(screen.getByRole('button', { name: /^GPT-4 CHAT$/ }))
      } else {
        await user.click(
          within(dialog).getByRole('button', { name: /metadata.options.disabled.title/ }),
        )
        await user.click(
          await screen.findByRole('menuitemradio', { name: /metadata.options.automatic.title/ }),
        )
        await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.configureModel' }))
      }
      await user.click(
        within(
          await screen.findByRole('dialog', { name: 'plugin.detailPanel.configureModel' }),
        ).getByRole('button', { name: /^GPT-4.1/ }),
      )
      await user.click(
        screen.getByRole('button', { name: 'modelProvider.modelProvider.modelSettings' }),
      )
      const params = within(
        await screen.findByRole('dialog', { name: 'modelProvider.modelProvider.modelSettings' }),
      )
      await user.clear(params.getByRole('spinbutton', { name: 'Temperature' }))
      await user.type(params.getByRole('spinbutton', { name: 'Temperature' }), '0.2')
      await user.tab()
      await user.click(params.getByRole('button', { name: 'common.operation.close' }))
      if (target === 'single retrieval') await user.keyboard('{Escape}')
      expect(snapshot().knowledge).toEqual(original)
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      const saved = snapshot().knowledge.sets[0]
      expect(
        target === 'single retrieval' ? saved.retrieval : saved.metadata_filtering,
      ).toMatchObject({
        mode: target === 'single retrieval' ? 'single' : 'automatic',
        [target === 'single retrieval' ? 'model' : 'model_config']: {
          provider: 'openai',
          name: 'gpt-4.1',
          mode: 'chat',
          completion_params: { temperature: 0.2 },
        },
      })
    },
  )

  it('recovers the Classic catalog after an error and loads later pages without losing selections', async () => {
    const user = userEvent.setup({ delay: null })
    getDatasets.mockRejectedValueOnce(new ORPCError('INTERNAL_SERVER_ERROR'))
    setup([], { enabled: false })
    const dialog = await openAdd(user)
    expect(await within(dialog).findByRole('alert')).toBeVisible()
    getDatasets.mockResolvedValueOnce({ ...datasetPage(), has_more: true })
    await user.click(within(dialog).getByRole('button', { name: /operation.retry/ }))
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Test Dataset' }))
    getDatasets.mockResolvedValueOnce({
      ...datasetPage([createDatasetFixture({ id: 'dataset-2', name: 'More docs' })]),
      page: 2,
    })
    await user.click(within(dialog).getByRole('button', { name: /loadMore/ }))
    await user.click(await within(dialog).findByRole('checkbox', { name: 'More docs' }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets.map((item: { name: string }) => item.name)).toEqual([
      'Test Dataset',
      'More docs',
    ])
  })

  it('keeps Classic options in place without remounting while they are ticked and unticked', async () => {
    const user = userEvent.setup({ delay: null })
    getDatasets.mockResolvedValue(
      datasetPage([
        createDatasetFixture({ id: TEST_DATASET_ID, name: 'Alpha' }),
        createDatasetFixture({ id: 'dataset-2', name: 'Beta' }),
        createDatasetFixture({ id: 'dataset-3', name: 'Gamma' }),
      ]),
    )
    setupClassic({
      id: 'saved-set',
      name: 'Saved search',
      description: '',
      selectedDatasets: [createDatasetFixture({ id: 'dataset-saved', name: 'Saved docs' })],
      queryMode: 'agent',
    })
    const dialog = await openAdd(user)
    const gamma = await within(dialog).findByRole('checkbox', { name: 'Gamma' })
    const initialOrder = ['Saved search', 'Alpha', 'Beta', 'Gamma']
    const checkboxNames = () =>
      within(dialog)
        .getAllByRole('checkbox')
        .map((checkbox) => checkbox.getAttribute('aria-labelledby'))
        .map((id) => (id ? document.getElementById(id)?.textContent : null))
    expect(checkboxNames()).toEqual(initialOrder)

    await user.click(gamma)
    expect(within(dialog).getByRole('checkbox', { name: 'Gamma' })).toBe(gamma)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Beta' }))
    expect(checkboxNames()).toEqual(initialOrder)
    await user.click(gamma)
    expect(checkboxNames()).toEqual(initialOrder)

    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets.map((item: { name: string }) => item.name)).toEqual([
      'Saved search',
      'Beta',
    ])
  })

  it('debounces remote search queries for both spaces and classic datasets', async () => {
    vi.useFakeTimers({
      toFake: ['setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    getDatasets.mockImplementation(async (input?: { query?: { keyword?: string } }) => {
      const all = [
        createDatasetFixture({ id: TEST_DATASET_ID, name: 'Engineering Guide' }),
        createDatasetFixture({ id: 'dataset-2', name: 'Marketing Notes' }),
      ]
      const keyword = input?.query?.keyword?.toLowerCase() ?? ''
      return datasetPage(
        keyword ? all.filter((item) => item.name.toLowerCase().includes(keyword)) : all,
      )
    })
    setup()
    const dialog = await openAdd(user)
    const search = within(dialog).getByRole('searchbox')
    await user.type(search, 'Eng')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(getSpaces).toHaveBeenCalledWith(
        expect.objectContaining({ query: expect.objectContaining({ query: 'Eng' }) }),
      ),
    )
    await waitFor(() =>
      expect(getDatasets).toHaveBeenCalledWith(
        expect.objectContaining({ query: expect.objectContaining({ keyword: 'Eng' }) }),
      ),
    )
    expect(getSpaces.mock.calls.map((call) => call[0]?.query?.query).filter(Boolean)).toEqual([
      'Eng',
    ])
    expect(getDatasets.mock.calls.map((call) => call[0]?.query?.keyword).filter(Boolean)).toEqual([
      'Eng',
    ])
    expect(await within(dialog).findByRole('checkbox', { name: 'Engineering' })).toBeVisible()
    expect(within(dialog).getByRole('checkbox', { name: 'Engineering Guide' })).toBeVisible()
    expect(
      within(dialog).queryByRole('checkbox', { name: 'Product manual' }),
    ).not.toBeInTheDocument()
    expect(
      within(dialog).queryByRole('checkbox', { name: 'Marketing Notes' }),
    ).not.toBeInTheDocument()
  })

  it('preserves off-page selections across disjoint remote searches and keeps footer alert visible after fixing an invalid name', async () => {
    vi.useFakeTimers({
      toFake: ['setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    const alphaSpace = space(SPACE, 'Alpha Space')
    const betaSpace = space(SECOND, 'Beta Space')
    const alphaDataset = createDatasetFixture({ id: TEST_DATASET_ID, name: 'Alpha Docs' })
    const betaDataset = createDatasetFixture({ id: 'dataset-2', name: 'Beta Docs' })
    getDatasets.mockImplementation(async (input?: { query?: { keyword?: string } }) => {
      const keyword = input?.query?.keyword?.toLowerCase() ?? ''
      const all = [alphaDataset, betaDataset]
      return datasetPage(
        keyword ? all.filter((item) => item.name.toLowerCase().includes(keyword)) : all,
      )
    })
    setup([], { spaces: [alphaSpace, betaSpace] })
    const dialog = await openAdd(user)
    const search = within(dialog).getByRole('searchbox')

    await user.type(search, 'Alpha')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(
        within(dialog).queryByRole('checkbox', { name: 'Beta Space' }),
      ).not.toBeInTheDocument(),
    )
    await user.click(within(dialog).getByRole('checkbox', { name: 'Alpha Space' }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'Alpha Docs' }))

    await user.clear(search)
    await user.type(search, 'Beta')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(
        within(dialog).queryByRole('checkbox', { name: 'Alpha Space' }),
      ).not.toBeInTheDocument(),
    )
    await user.click(within(dialog).getByRole('checkbox', { name: 'Beta Space' }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'Beta Docs' }))

    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces.map((item: { name: string }) => item.name)).toEqual([
      'Alpha Space',
      'Beta Space',
    ])
    expect(snapshot().knowledge.sets.map((item: { name: string }) => item.name)).toEqual([
      'Alpha Docs',
      'Beta Docs',
    ])
  })

  it('guards stale placeholder rows and loadMore while a remote search is in flight', async () => {
    vi.useFakeTimers({
      toFake: ['setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    let resolveSearch!: (value: ReturnType<typeof zKnowledgeFsSpaceListResponse.parse>) => void
    setup([], { spaces: [space()], hasMore: true })
    getSpaces.mockImplementation(
      (input?: { query?: { query?: string } }) =>
        new Promise((resolve) => {
          if (input?.query?.query) {
            resolveSearch = resolve
            return
          }
          resolve(
            zKnowledgeFsSpaceListResponse.parse({
              data: [space()],
              page: 1,
              limit: 50,
              has_more: true,
            }),
          )
        }),
    )
    const dialog = await openAdd(user)
    const checkbox = within(dialog).getByRole('checkbox', { name: 'Product manual' })
    expect(checkbox).not.toHaveAttribute('aria-disabled', 'true')
    expect(within(dialog).getByRole('button', { name: /knowledgeFs.loadMore/ })).toBeVisible()

    await user.type(within(dialog).getByRole('searchbox'), 'Eng')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() => expect(checkbox).toHaveAttribute('aria-disabled', 'true'))
    expect(
      within(dialog).queryByRole('button', { name: /knowledgeFs.loadMore/ }),
    ).not.toBeInTheDocument()
    await user.click(checkbox)
    expect(within(dialog).getByRole('button', { name: /operation.add/ })).toBeDisabled()

    act(() => {
      resolveSearch(
        zKnowledgeFsSpaceListResponse.parse({
          data: [space(SECOND, 'Engineering')],
          page: 1,
          limit: 50,
          has_more: false,
        }),
      )
    })
    const result = await within(dialog).findByRole('checkbox', { name: 'Engineering' })
    await waitFor(() => expect(result).not.toHaveAttribute('aria-disabled', 'true'))
    await user.click(result)
    expect(result).toBeChecked()
  })

  it('shows Load more even when every page-1 space is filtered out client-side', async () => {
    const user = userEvent.setup({ delay: null })
    getDatasets.mockResolvedValue(datasetPage([]))
    setup([], {
      spaces: [space(SPACE, 'Unavailable', false)],
      hasMore: true,
    })
    getSpaces.mockResolvedValueOnce(
      zKnowledgeFsSpaceListResponse.parse({
        data: [space(SECOND, 'Page Two Space')],
        page: 2,
        limit: 50,
        has_more: false,
      }),
    )
    const dialog = await openAdd(user)
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: /knowledgeFs.loadMore/ }))
    expect(await within(dialog).findByRole('checkbox', { name: 'Page Two Space' })).toBeVisible()
  })

  it('filters sections with SegmentedControl without losing selections across tabs', async () => {
    const user = userEvent.setup({ delay: null })
    setup()
    const dialog = await openAdd(user)
    expect(await within(dialog).findByRole('checkbox', { name: 'Test Dataset' })).toBeVisible()
    expect(within(dialog).getByRole('checkbox', { name: 'Product manual' })).toBeVisible()

    await user.click(within(dialog).getByRole('radio', { name: /view.agent/ }))
    expect(within(dialog).getByRole('checkbox', { name: 'Product manual' })).toBeVisible()
    expect(within(dialog).queryByRole('checkbox', { name: 'Test Dataset' })).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))

    await user.click(within(dialog).getByRole('radio', { name: /view.classic/ }))
    expect(
      within(dialog).queryByRole('checkbox', { name: 'Product manual' }),
    ).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('checkbox', { name: 'Test Dataset' }))

    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces).toHaveLength(1)
    expect(snapshot().knowledge.sets).toHaveLength(1)
  })

  it('shows composite footer error when fixing an initially empty name still leaves a non-name issue', async () => {
    const user = userEvent.setup({ delay: null })
    setupClassic({
      id: 'classic',
      name: '',
      selectedDatasets: [createDatasetFixture()],
      queryMode: 'custom',
      customQuery: '',
    })
    const original = snapshot().knowledge
    const dialog = await openEdit(user)
    const name = within(dialog).getByRole('textbox', { name: /dialog.nameLabel/ })
    await user.type(name, 'Fixed name')
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getAllByRole('alert').length).toBeGreaterThan(0)
    expect(snapshot().knowledge).toEqual(original)
  })
})

describe('KnowledgeFS composer interaction', () => {
  it('selects multiple real names and commits only on add', async () => {
    const user = userEvent.setup({ delay: null })
    setup()
    const dialog = await openAdd(user)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
    await user.click(within(dialog).getByRole('checkbox', { name: 'Engineering' }))
    expect(snapshot().knowledge.spaces).toEqual([])
    expect(within(dialog).queryByText(/retrievalSetting/)).not.toBeInTheDocument()
    expect(
      within(dialog).queryByRole('textbox', { name: /knowledgeFs.alias/ }),
    ).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces.map((item: { name: string }) => item.name)).toEqual([
      'Product manual',
      'Engineering',
    ])
    expect(snapshot().knowledge.spaces[0].description).toBe('A real knowledge space')
    expect(snapshot().knowledge.sets).toEqual([])
  })

  it('opens nested settings for a pending Agent KB and keeps picker intact on cancel or save', async () => {
    const user = userEvent.setup({ delay: null })
    setup([], { spaces: [space()] })
    const dialog = await openAdd(user)
    const checkbox = within(dialog).getByRole('checkbox', { name: 'Product manual' })
    expect(checkbox).toHaveAccessibleDescription('A real knowledge space')
    await user.click(checkbox)
    expect(checkbox).toBeChecked()

    // Cancel nested settings via Escape leaves the parent picker open with the item still checked.
    let settingsDialog = await openPendingSettings(user, dialog, 'Product manual')
    expect(within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ })).toHaveValue(
      'Product manual',
    )
    expect(
      within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.bindingDescription/ }),
    ).toHaveValue('A real knowledge space')
    await user.clear(within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ }))
    await user.type(
      within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ }),
      'Discarded alias',
    )
    await user.keyboard('{Escape}')
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())
    expect(dialog).toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: 'Product manual' })).toBeChecked()
    expect(snapshot().knowledge.spaces).toEqual([])

    // Pressing Enter inside SearchInput must not submit the parent Add dialog.
    const search = within(dialog).getByRole('searchbox')
    await user.click(search)
    await user.keyboard('{Enter}')
    expect(dialog).toBeInTheDocument()
    expect(snapshot().knowledge.spaces).toEqual([])

    // Submitting nested settings via Enter stages the alias without submitting the parent Add form.
    settingsDialog = await openPendingSettings(user, dialog, 'Product manual')
    const alias = within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    expect(alias).toHaveValue('Product manual')
    await user.clear(alias)
    await user.type(alias, 'Custom alias{Enter}')
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())
    expect(dialog).toBeInTheDocument()
    expect(snapshot().knowledge.spaces).toEqual([])
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces).toEqual([
      expect.objectContaining({ control_space_id: SPACE, name: 'Custom alias' }),
    ])
  })

  it('slices live space names over 120 chars on direct Add', async () => {
    const user = userEvent.setup({ delay: null })
    const longName = 'A'.repeat(140)
    setup([], { spaces: [space(SPACE, longName)] })
    const dialog = await openAdd(user)
    await user.click(within(dialog).getByRole('checkbox', { name: longName }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(snapshot().knowledge.spaces[0].name).toBe('A'.repeat(120))
  })

  it('recovers the Agent KB catalog after an error and loads later pages', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = setup([], { spaces: [] })
    queryClient.removeQueries({
      queryKey: consoleQuery.knowledgeFs.spaces.get.key({ type: 'infinite' }),
    })
    getSpaces.mockRejectedValueOnce(new ORPCError('INTERNAL_SERVER_ERROR'))
    const dialog = await openAdd(user)
    expect(await within(dialog).findByRole('alert')).toBeVisible()
    getSpaces.mockResolvedValueOnce(
      zKnowledgeFsSpaceListResponse.parse({
        data: [space()],
        page: 1,
        limit: 50,
        has_more: true,
      }),
    )
    await user.click(within(dialog).getByRole('button', { name: /knowledgeFs.retry/ }))
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Product manual' }))
    getSpaces.mockResolvedValueOnce(
      zKnowledgeFsSpaceListResponse.parse({
        data: [space(SECOND, 'Engineering')],
        page: 2,
        limit: 50,
        has_more: false,
      }),
    )
    await user.click(within(dialog).getByRole('button', { name: /knowledgeFs.loadMore/ }))
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Engineering' }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces.map((item: { name: string }) => item.name)).toEqual([
      'Product manual',
      'Engineering',
    ])
  })

  it('auto-opens nested settings with visible errors when outer Add fails a non-availability check', async () => {
    const user = userEvent.setup({ delay: null })
    setup([{ ...binding, name: '', isMissing: true }])
    const dialog = await openAdd(user)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces[0].is_missing).toBe(true)
    const settingsDialog = await screen.findByRole('dialog', { name: 'docs' })
    const alias = within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    expect(alias).toHaveAttribute('aria-invalid', 'true')
    await user.type(alias, 'Recovered manual')
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces[0]).toMatchObject({
      id: 'docs',
      name: 'Recovered manual',
      is_missing: false,
    })
  })

  it.each(['pending', 'error'] as const)(
    'allows standalone editing of an Agent KB while spacesQuery is %s',
    async (mode) => {
      const user = userEvent.setup({ delay: null })
      const { queryClient } = setup([binding])
      queryClient.removeQueries({
        queryKey: consoleQuery.knowledgeFs.spaces.get.key({ type: 'infinite' }),
      })
      if (mode === 'pending') getSpaces.mockReturnValue(new Promise(() => {}))
      else getSpaces.mockRejectedValue(new ORPCError('INTERNAL_SERVER_ERROR'))
      const dialog = await openEdit(user, 'Product manual')
      expect(within(dialog).queryByText(/knowledgeFs.unavailable/)).not.toBeInTheDocument()
      const alias = within(dialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
      await user.clear(alias)
      await user.type(alias, 'Edited while offline')
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      expect(snapshot().knowledge.spaces[0].name).toBe('Edited while offline')
    },
  )

  it('limits Agent Knowledge Bases to 10 while retaining a Classic binding', async () => {
    const user = userEvent.setup({ delay: null })
    setup([{ id: 'classic', name: 'Classic Docs', datasetRefs: [{ id: TEST_DATASET_ID }] }], {
      spaces: Array.from({ length: 11 }, (_, index) =>
        space(
          `00000000-0000-4000-8000-${String(index + 1).padStart(12, '0')}`,
          `Space ${index + 1}`,
        ),
      ),
    })
    const dialog = await openAdd(user)
    for (let index = 1; index <= 10; index++) {
      await user.click(within(dialog).getByRole('checkbox', { name: `Space ${index}` }))
    }
    const space11 = within(dialog).getByRole('checkbox', { name: 'Space 11' })
    expect(space11).toHaveAttribute('aria-disabled', 'true')
    await user.click(space11)
    expect(space11).not.toBeChecked()
    await user.click(within(dialog).getByRole('checkbox', { name: 'Space 1' }))
    await user.click(space11)
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces).toHaveLength(10)
    expect(snapshot().knowledge.sets).toHaveLength(1)
    expect(
      snapshot().knowledge.spaces.some((item: { name: string }) => item.name === 'Space 11'),
    ).toBe(true)
  })

  it('blocks saving an empty alias in the settings dialog without losing input', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding])
    const dialog = await openEdit(user, 'Product manual')
    const alias = within(dialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    await user.clear(alias)
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(dialog).toBeInTheDocument()
    expect(alias).toHaveValue('')
    expect(alias).toHaveAttribute('aria-invalid', 'true')
    expect(snapshot().knowledge.spaces[0].name).toBe('Product manual')
  })

  it('discards cancelled edits and resets the next dialog draft', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding])
    let dialog = await openEdit(user, 'Product manual')
    const alias = within(dialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    await user.clear(alias)
    await user.type(alias, 'Unsaved')
    await user.click(within(dialog).getByRole('button', { name: /operation.cancel/ }))
    expect(snapshot().knowledge.spaces[0].name).toBe('Product manual')
    dialog = await openEdit(user, 'Product manual')
    expect(within(dialog).getByRole('textbox', { name: /knowledgeFs.alias/ })).toHaveValue(
      'Product manual',
    )
  })

  it('renames a stable binding and its prompt reference, then removes it', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding])
    const dialog = await openEdit(user, 'Product manual')
    expect(within(dialog).queryByText(SPACE)).not.toBeInTheDocument()
    expect(within(dialog).queryByText(binding.id)).not.toBeInTheDocument()
    const alias = within(dialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    await user.clear(alias)
    await user.type(alias, 'Support docs')
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: 'docs', name: 'Support docs' })
    expect(snapshot().prompt).toContain('Support docs')
    await user.click(screen.getByRole('button', { name: /knowledgeRetrieval.remove/ }))
    expect(snapshot().knowledge.spaces).toEqual([])
  })

  it('requires explicit rebind after import, supports untick/nested edit, and allows rebind at 10 spaces', async () => {
    const user = userEvent.setup({ delay: null })
    const otherNine = Array.from({ length: 9 }, (_, index) => {
      const id = `00000000-0000-4000-8000-${String(index + 10).padStart(12, '0')}`
      return { id: `space-${index + 10}`, controlSpaceId: id, name: `Space ${index + 10}` }
    })
    setup([{ ...binding, isMissing: true }, ...otherNine])
    const dialog = await openAdd(user)
    const addButton = within(dialog).getByRole('button', { name: /operation.add/ })
    expect(addButton).toBeDisabled()
    expect(within(dialog).getByText(/knowledgeFs.rebind/)).toBeVisible()
    expect(snapshot().knowledge.spaces[0].is_missing).toBe(true)

    const checkbox = within(dialog).getByRole('checkbox', { name: 'Product manual' })
    expect(checkbox).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(checkbox)
    expect(addButton).toBeEnabled()
    expect(within(dialog).queryByText(/knowledgeFs.rebind/)).not.toBeInTheDocument()

    // Unticking restores the rebind warning and disables Add again.
    await user.click(checkbox)
    expect(addButton).toBeDisabled()
    expect(within(dialog).getByText(/knowledgeFs.rebind/)).toBeVisible()

    // Re-ticking and editing the rebound item in nested settings updates its alias.
    await user.click(checkbox)
    const settingsDialog = await openPendingSettings(user, dialog, 'Product manual')
    const alias = within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    await user.clear(alias)
    await user.type(alias, 'Rebound manual')
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    await waitFor(() => expect(settingsDialog).not.toBeInTheDocument())

    await user.click(addButton)
    expect(snapshot().knowledge.spaces[0]).toMatchObject({
      id: 'docs',
      name: 'Rebound manual',
      is_missing: false,
    })
  })

  it.each(['all_team_members', 'partial_members'] as const)(
    'allows selecting a %s space with read and query permissions',
    async (visibility) => {
      const user = userEvent.setup({ delay: null })
      setup([], {
        spaces: [
          {
            ...space(),
            visibility,
            permission_keys: ['knowledge_space_read', 'knowledge_space_query'],
          },
        ],
      })
      const dialog = await openAdd(user)
      await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
      await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
      expect(snapshot().knowledge.spaces).toEqual([
        expect.objectContaining({ control_space_id: SPACE, name: 'Product manual' }),
      ])
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    },
  )

  it.each(['knowledge_space_read', 'knowledge_space_query'] as const)(
    'hides spaces without %s even when filtering by name',
    async (permission) => {
      vi.useFakeTimers({
        toFake: ['setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      const restricted = space(SECOND, 'Restricted')
      restricted.permission_keys = restricted.permission_keys.filter((key) => key !== permission)
      setup([], { spaces: [space(), restricted] })
      const dialog = await openAdd(user)
      expect(within(dialog).getAllByRole('checkbox')).toHaveLength(1)
      expect(within(dialog).queryByText('Restricted')).not.toBeInTheDocument()
      await user.type(within(dialog).getByRole('searchbox'), 'Restricted')
      await act(() => vi.advanceTimersByTimeAsync(300))
      await waitFor(() => expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument())
      expect(within(dialog).getByText(/knowledgeFs.empty/)).toBeVisible()
      expect(within(dialog).queryByText(/knowledgeFs.publishPermission/)).not.toBeInTheDocument()
    },
  )

  it('hides unavailable and inactive spaces from the candidate list', async () => {
    const user = userEvent.setup({ delay: null })
    setup([], {
      spaces: [space(SPACE, 'Unavailable', false), { ...space(SECOND), state: 'deleting' }],
    })
    const dialog = await openAdd(user)
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(within(dialog).getByText(/knowledgeFs.empty/)).toBeVisible()
  })

  it.each(['forbidden', 'missing'] as const)(
    'preserves a %s existing binding until the user explicitly removes it',
    async (status) => {
      const user = userEvent.setup({ delay: null })
      setup([binding], {
        spaces: status === 'missing' ? [] : [{ ...space(), permission_keys: [] }],
      })
      const dialog = await openEdit(user, 'Product manual')
      expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: binding.id })
      expect(within(dialog).getByText(/knowledgeFs.unavailable/)).toBeVisible()
      expect(within(dialog).queryByText(SPACE)).not.toBeInTheDocument()
      await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
      expect(dialog).toBeInTheDocument()
      expect(within(dialog).getByRole('alert').textContent).toMatch(/knowledgeFs.unavailable/)
      await user.click(within(dialog).getByRole('button', { name: /operation.cancel/ }))
      expect(snapshot().knowledge.spaces).toHaveLength(1)
      await user.click(screen.getByRole('button', { name: /knowledgeRetrieval.remove/ }))
      expect(snapshot().knowledge.spaces).toEqual([])
    },
  )

  it('does not infer lost permission from a partially loaded catalog', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding], { spaces: [space(SECOND, 'Engineering')], hasMore: true })
    const dialog = await openEdit(user, 'Product manual')
    expect(within(dialog).queryByText(/knowledgeFs.unavailable/)).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: /operation.save/ }))
    expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: binding.id })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('rechecks refreshed permissions without dropping the in-progress selection', async () => {
    vi.useFakeTimers({
      toFake: ['setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    const { queryClient } = setup([], { spaces: [space()] })
    const dialog = await openAdd(user)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
    const options = consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      input: (pageParam) => ({ query: { limit: 50, page: pageParam } }),
      initialPageParam: 1,
      getNextPageParam: () => undefined,
    })
    const refresh = (spaces: KnowledgeFsSpaceListItemResponse[]) =>
      queryClient.setQueryData(options.queryKey, {
        pages: [
          zKnowledgeFsSpaceListResponse.parse({
            data: spaces,
            page: 1,
            limit: 50,
            has_more: false,
          }),
        ],
        pageParams: [1],
      })
    act(() => {
      refresh([{ ...space(), permission_keys: ['knowledge_space_read'] }])
    })
    await waitFor(() =>
      expect(
        within(dialog).getByRole('checkbox', { name: 'Product manual' }),
      ).toHaveAccessibleDescription(/knowledgeFs.unavailable/),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(screen.getAllByRole('dialog')).toHaveLength(1)
    expect(within(dialog).getByRole('alert').textContent).toMatch(/knowledgeFs.unavailable/)
    // Filtering to another search query must not bypass the known unavailable state of the selected space.
    const search = within(dialog).getByRole('searchbox')
    await user.type(search, 'Engineering')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(getSpaces).toHaveBeenCalledWith(
        expect.objectContaining({ query: expect.objectContaining({ query: 'Engineering' }) }),
      ),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces).toEqual([])
    await user.clear(search)
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(
        within(dialog).getByRole('checkbox', { name: 'Product manual' }),
      ).toHaveAccessibleDescription(/knowledgeFs.unavailable/),
    )
    expect(snapshot().knowledge.spaces).toEqual([])
    act(() => {
      refresh([space()])
    })
    await waitFor(() =>
      expect(
        within(dialog).getByRole('checkbox', { name: 'Product manual' }),
      ).toHaveAccessibleDescription('A real knowledge space'),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces[0]).toMatchObject({
      control_space_id: SPACE,
      name: 'Product manual',
    })
  })

  it('blocks Add when a space selected from search disappears from a refreshed complete catalog', async () => {
    vi.useFakeTimers({
      toFake: ['setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    const { queryClient } = setup([], { spaces: [space(), space(SECOND, 'Engineering')] })
    const dialog = await openAdd(user)
    const search = within(dialog).getByRole('searchbox')
    await user.type(search, 'Product')
    await act(() => vi.advanceTimersByTimeAsync(300))
    await waitFor(() =>
      expect(getSpaces).toHaveBeenCalledWith(
        expect.objectContaining({ query: expect.objectContaining({ query: 'Product' }) }),
      ),
    )
    await user.click(await within(dialog).findByRole('checkbox', { name: 'Product manual' }))

    // Clear search and refresh the complete unfiltered catalog with Product manual completely deleted.
    await user.clear(search)
    await act(() => vi.advanceTimersByTimeAsync(300))
    const unfilteredOptions = consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      input: (pageParam) => ({ query: { limit: 50, page: pageParam } }),
      initialPageParam: 1,
      getNextPageParam: () => undefined,
    })
    act(() => {
      queryClient.setQueryData(
        unfilteredOptions.queryKey,
        {
          pages: [
            zKnowledgeFsSpaceListResponse.parse({
              data: [space(SECOND, 'Engineering')],
              page: 1,
              limit: 50,
              has_more: false,
            }),
          ],
          pageParams: [1],
        },
        { updatedAt: Date.now() + 10_000 },
      )
    })
    await waitFor(() =>
      expect(
        within(dialog).getByRole('checkbox', { name: 'Product manual' }),
      ).toHaveAccessibleDescription(/knowledgeFs.unavailable/),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(within(dialog).getByRole('alert').textContent).toMatch(/knowledgeFs.unavailable/)
    expect(snapshot().knowledge.spaces).toEqual([])

    // Re-entering the previous search keyword must not revive the deleted space from its stale search cache.
    await user.type(search, 'Product')
    await waitFor(() =>
      expect(within(dialog).getByRole('checkbox', { name: 'Product manual' })).toBeChecked(),
    )
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.spaces).toEqual([])
  })

  it('keeps Classic bindings when adding an Agent Knowledge Base', async () => {
    const user = userEvent.setup({ delay: null })
    setup([{ id: 'legacy', name: 'Old documents', datasetRefs: [{ id: 'dataset' }] }])
    const dialog = await openAdd(user)
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    expect(snapshot().knowledge.sets).toHaveLength(1)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Product manual' }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(snapshot().knowledge.sets[0]).toMatchObject({
      id: 'legacy',
      datasets: [{ id: 'dataset' }],
    })
    expect(snapshot().knowledge.spaces).toHaveLength(1)
  })

  it('offers only Classic knowledge when KnowledgeFS is unavailable', () => {
    setup([], { enabled: false })
    expect(screen.queryByRole('heading', { name: /knowledgeFs.title/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /knowledgeFs.add/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /knowledgeRetrieval.add/ })).toBeEnabled()
    expect(screen.queryByText(/knowledgeFs.runtimeUnavailable/)).not.toBeInTheDocument()
  })

  it('allows removing Classic bindings while preserving hidden KnowledgeFS bindings', async () => {
    const user = userEvent.setup({ delay: null })
    const { queryClient } = setup(
      [binding, { id: 'classic', name: 'Classic Docs', datasetRefs: [{ id: 'dataset' }] }],
      { enabled: false },
    )

    expect(screen.getByText('Classic Docs')).toBeInTheDocument()
    expect(screen.queryByText('Product manual')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /knowledgeFs.title/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /knowledgeFs.add/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /knowledgeRetrieval.edit/ })).toBeEnabled()

    await user.click(screen.getByRole('button', { name: /knowledgeRetrieval.remove/ }))

    expect(snapshot().knowledge.sets).toEqual([])
    expect(snapshot().knowledge.spaces[0]).toMatchObject({ id: binding.id })
    expect(screen.getByRole('heading', { name: /knowledgeRetrieval.label/ })).toBeInTheDocument()

    act(() => {
      seedKnowledgeFsFeatures(queryClient, { agent_enabled: true })
    })

    expect(await screen.findByText('Product manual')).toBeInTheDocument()
    expect(screen.queryByText('Classic Docs')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /knowledgeRetrieval.add/ })).toBeEnabled()
  })

  it('does not offer additions when viewing a historical version', () => {
    setup([binding], { viewingVersion: true })
    expect(screen.queryByRole('button', { name: /knowledgeRetrieval.add/ })).not.toBeInTheDocument()
  })

  it('keeps sibling composers isolated', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding], { label: 'first' })
    setup([], { label: 'second' })
    const firstAdd = screen.getAllByRole('button', { name: /knowledgeRetrieval.add/ })[0]
    if (!firstAdd) throw new Error('First composer must expose an add button')
    await user.click(firstAdd)
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('checkbox', { name: 'Engineering' }))
    await user.click(within(dialog).getByRole('button', { name: /operation.add/ }))
    expect(
      JSON.parse(screen.getByLabelText('first').textContent ?? '{}').knowledge.spaces,
    ).toHaveLength(2)
    expect(
      JSON.parse(screen.getByLabelText('second').textContent ?? '{}').knowledge.spaces,
    ).toEqual([])
  })

  it('does not mutate a read-only composer and closes open dialogs if readOnly flips true', async () => {
    const user = userEvent.setup({ delay: null })
    const { rerender, queryClient } = setup([binding], { readOnly: false })
    const dialog = await openEdit(user, 'Product manual')
    expect(dialog).toBeVisible()
    rerender(
      <AgentComposerProvider
        initialDraft={{
          ...defaultAgentSoulConfigFormState,
          prompt: '[§knowledge:docs:Product manual§]',
          knowledgeRetrievals: [binding],
        }}
      >
        <AgentOrchestrateViewingVersionContext value={false}>
          <AgentOrchestrateReadOnlyContext value={true}>
            <AgentMetadataFilterContext value={null}>
              <AgentKnowledgeRetrieval />
            </AgentMetadataFilterContext>
          </AgentOrchestrateReadOnlyContext>
        </AgentOrchestrateViewingVersionContext>
        <Snapshot />
      </AgentComposerProvider>,
    )
    expect(queryClient).toBeDefined()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.queryByRole('button', { name: /knowledgeRetrieval.add/ })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /knowledgeRetrieval.remove/ }),
    ).not.toBeInTheDocument()
  })

  it('rejects duplicate aliases in nested settings without changing the composer', async () => {
    const user = userEvent.setup({ delay: null })
    setup([binding])
    const dialog = await openAdd(user)
    await user.click(within(dialog).getByRole('checkbox', { name: 'Engineering' }))
    const settingsDialog = await openPendingSettings(user, dialog, 'Engineering')
    const alias = within(settingsDialog).getByRole('textbox', { name: /knowledgeFs.alias/ })
    await user.clear(alias)
    await user.type(alias, 'Product manual')
    await user.click(within(settingsDialog).getByRole('button', { name: /operation.save/ }))
    expect(settingsDialog).toBeInTheDocument()
    expect(alias).toHaveAttribute('aria-invalid', 'true')
    expect(alias).toHaveAccessibleDescription(/keyAlreadyExists/)
    expect(snapshot().knowledge.spaces).toHaveLength(1)
  })
})
