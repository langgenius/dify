import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { ExternalAgentWorkflowPreviewNodeData } from '../types'
import type { Shape as WorkflowStoreShape } from '@/app/components/workflow/store/workflow'
import type { WorkflowDataUpdater } from '@/app/components/workflow/types'
import type { Locale } from '@/i18n/locale'
import type { consoleClient } from '@/service/console'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { ReactFlowProvider } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { createEdge, createNode } from '@/app/components/workflow/__tests__/fixtures'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { BlockEnum, InputVarType, VarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import workflowDebug from '@/i18n/locales/en-US/workflow-debug.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { seedExternalAgentWorkflowQueries } from '@/test/console/external-agent-workflow'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError } from '@/test/fake-api'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createExternalAgentWorkflowPreviewData } from '../defaults'
import { isExternalAgentWorkflowPreviewData } from '../types'
import { ExternalAgentWorkflowCanvas } from './preview-browser-canvas'
import { workflowExternalAgents, workflowPreviewAppId } from './workflow-api-fixtures'

export function createExternalAgentWorkflowGraph({
  nodeData = {},
  withErrorBranches = false,
}: {
  nodeData?: Partial<ExternalAgentWorkflowPreviewNodeData>
  withErrorBranches?: boolean
} = {}): WorkflowDataUpdater {
  const agent = workflowExternalAgents[0]!
  const data: ExternalAgentWorkflowPreviewNodeData = {
    type: BlockEnum.Agent,
    title: 'Agent',
    desc: '',
    selected: true,
    ...createExternalAgentWorkflowPreviewData(agent),
    ...(withErrorBranches ? { error_strategy: ErrorHandleTypeEnum.failBranch } : {}),
    agent_binding: {
      binding_type: 'roster_agent',
      agent_id: agent.id,
      binding_epoch: '66666666-6666-4666-8666-666666666666',
    },
    ...nodeData,
  }
  const nodes = [
    createNode({
      id: 'input',
      position: { x: 0, y: 0 },
      data: {
        type: BlockEnum.Start,
        title: 'Input',
        variables: [
          {
            variable: 'contract_text',
            type: InputVarType.paragraph,
            label: 'Contract text',
            required: false,
          },
        ],
      },
    }),
    createNode({
      id: 'policy',
      position: { x: 0, y: 100 },
      data: {
        type: BlockEnum.Code,
        title: 'Policy',
        outputs: { result: { type: VarType.string } },
      },
    }),
    createNode({ id: 'external-agent', position: { x: 160, y: 50 }, selected: true, data }),
  ]
  const edges = [
    createEdge({ source: 'input', target: 'policy' }),
    createEdge({ source: 'policy', target: 'external-agent' }),
  ]
  if (withErrorBranches) {
    nodes.push(
      createNode({
        id: 'success-handler',
        position: { x: 480, y: 0 },
        data: { title: 'Success handler', outputs: {} },
      }),
      createNode({
        id: 'failure-handler',
        position: { x: 480, y: 160 },
        data: { title: 'Failure handler', outputs: {} },
      }),
    )
    edges.push(
      createEdge({
        id: 'failure-connection',
        source: 'external-agent',
        target: 'failure-handler',
        sourceHandle: 'fail-branch',
        ariaLabel: 'Failure connection',
      }),
      createEdge({
        id: 'normal-connection',
        source: 'external-agent',
        target: 'success-handler',
        sourceHandle: 'source',
        ariaLabel: 'Normal connection',
      }),
      createEdge({
        id: 'unrelated-connection',
        source: 'success-handler',
        target: 'failure-handler',
        sourceHandle: 'source',
        ariaLabel: 'Unrelated connection',
      }),
    )
  }
  return { nodes, edges, viewport: { x: 0, y: 0, zoom: 1 } }
}

export async function renderExternalAgentWorkflow({
  graph,
  name = 'Contract Review Agent',
  deploymentEdition = 'COMMUNITY',
  locale = 'en-US',
  initialStoreState = {},
}: {
  graph?: WorkflowDataUpdater
  name?: string
  deploymentEdition?: DeploymentEdition
  locale?: Locale
  initialStoreState?: Partial<WorkflowStoreShape>
} = {}) {
  await page.viewport(1280, 1000)
  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    fallbackLng: 'en-US',
    resources: {
      'en-US': { agentRoster, app, common, navigation, workflowAgent, workflowDebug, workflow },
    },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: deploymentEdition },
    currentWorkspace: { role: 'owner' },
  })
  seedExternalAgentWorkflowQueries(queryClient, workflowPreviewAppId)
  const store = createWorkflowStore({})
  store.setState({ isWorkflowDataLoaded: true, ...initialStoreState })
  const workflowGraph = graph ?? createExternalAgentWorkflowGraph()
  const editor = (
    <NuqsTestingAdapter>
      <QueryProvider>
        <EditorResourceScope
          resource={{
            kind: 'app',
            appId: workflowPreviewAppId,
            mode: 'workflow',
            collaborationEnabled: false,
          }}
        >
          <WorkflowContext value={store}>
            <DatasetsDetailProvider nodes={workflowGraph.nodes}>
              <FeaturesProvider>
                <EventEmitterContextProvider>
                  <I18nextProvider i18n={i18n}>
                    <ReactFlowProvider>
                      <ExternalAgentWorkflowCanvas graph={workflowGraph} />
                    </ReactFlowProvider>
                  </I18nextProvider>
                </EventEmitterContextProvider>
              </FeaturesProvider>
            </DatasetsDetailProvider>
          </WorkflowContext>
        </EditorResourceScope>
      </QueryProvider>
    </NuqsTestingAdapter>
  )
  // The inline editor uses a navigation blocker to protect unsaved drafts.
  const router = createMemoryRouter([{ path: '/app/:appId/workflow', element: editor }], {
    initialEntries: [`/app/${workflowPreviewAppId}/workflow`],
  })
  onTestFinished(() => router.dispose())
  const rendered = await render(<RouterProvider router={router} />)
  const nodeTitle = workflowGraph.nodes.find((node) => node.data.selected)?.data.title ?? name
  const panel = page.getByRole('region', {
    name: `${nodeTitle} Node configuration panel`,
    exact: true,
  })
  return {
    panel,
    canvas: page.getByRole('region', { name: 'Agent canvas', exact: true }),
    workflowStore: store,
    queryClient,
    unmount: rendered.unmount,
  }
}

export function createSerializedWorkflowDraftStorage({
  rebindEpoch,
}: { rebindEpoch?: string } = {}) {
  let saved = JSON.stringify(createWorkflowResponseFixture())
  let revision = 0
  const save: typeof consoleClient.apps.byAppId.workflows.draft.post = async ({ body }) => {
    const graph = JSON.parse(JSON.stringify(body.graph)) as WorkflowDataUpdater
    ++revision
    graph.nodes = graph.nodes.map((node) => {
      if (!isExternalAgentWorkflowPreviewData(node.data)) return node
      const binding = node.data.agent_binding
      if (!binding?.agent_id) return node
      const asset = workflowExternalAgents.find((agent) => agent.id === binding.agent_id)
      if (asset && binding.binding_epoch) return node
      return {
        ...node,
        data: {
          ...node.data,
          agent_binding: {
            ...binding,
            agent_id: asset?.id ?? null,
            binding_epoch: asset ? `server-epoch-${revision}` : null,
          },
        },
      }
    })
    saved = JSON.stringify(createWorkflowResponseFixture({ graph, hash: `saved-${revision}` }))
    return { result: 'success', hash: `saved-${revision}`, updated_at: 2 }
  }
  const read: typeof consoleClient.apps.byAppId.workflows.draft.get = async () => JSON.parse(saved)
  const rebind: typeof consoleClient.apps.byAppId.workflows.draft.externalAgentBindings.byNodeId.rebind.post =
    async ({ params, body }) => {
      const draft = await read({ params: { app_id: params.app_id } })
      if (draft.hash !== body.expected_hash)
        throw apiError({
          status: 409,
          code: 'draft_workflow_not_sync',
          message: 'Stale draft hash',
        })
      const graph = draft.graph as WorkflowDataUpdater
      const source = graph.nodes.find((node) => node.id === params.node_id)
      const original =
        source && isExternalAgentWorkflowPreviewData(source.data)
          ? source.data.agent_binding?.original_reference
          : undefined
      const target = workflowExternalAgents.find((agent) => agent.id === body.target_agent_id)
      if (!target) throw apiError({ status: 404, message: 'Agent not found' })
      const bindingEpochs: Record<string, string> = {}
      graph.nodes = graph.nodes.map((node) => {
        if (!isExternalAgentWorkflowPreviewData(node.data)) return node
        const binding = node.data.agent_binding
        const reference = binding?.original_reference
        const matchesOriginal =
          original &&
          reference?.workspace_id === original.workspace_id &&
          reference?.agent_id === original.agent_id
        if (
          node.id !== params.node_id &&
          !(body.include_matching && !binding?.agent_id && matchesOriginal)
        )
          return node
        const epoch = rebindEpoch ?? `epoch-${revision}`
        bindingEpochs[node.id] = epoch
        return {
          ...node,
          data: {
            ...node.data,
            agent_binding: {
              binding_type: 'roster_agent',
              agent_id: target.id,
              binding_epoch: epoch,
              original_reference: {
                workspace_id: target.tenant_id,
                agent_id: target.id,
                display_name: target.name,
              },
            },
          },
        }
      })
      const hash = `rebound-${++revision}`
      saved = JSON.stringify({ ...draft, graph, hash })
      return {
        workflow_id: draft.id,
        hash,
        node_ids: Object.keys(bindingEpochs),
        binding_epochs: bindingEpochs,
      }
    }
  return { save, read, rebind }
}
