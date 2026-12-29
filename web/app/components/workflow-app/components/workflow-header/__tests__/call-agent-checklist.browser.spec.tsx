import type { PublicationFindingResponse } from '@dify/contracts/api/console/apps/types.gen'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import ReactFlow from 'reactflow'
import { page, userEvent } from 'vite-plus/test/browser'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { Workflow } from '@/app/components/workflow'
import { useWorkflowRefreshDraft } from '@/app/components/workflow-app/hooks/use-workflow-refresh-draft'
import {
  createEdge,
  createNode,
  createStartNode,
} from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { CUSTOM_NODE } from '@/app/components/workflow/constants'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import { BlockEnum } from '@/app/components/workflow/types'
import { AppToaster } from '@/app/notifications/app-toaster'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/navigation'
import WorkflowHeader from '../index'

const features = createFeaturesFixture({ evaluation_enabled: true })
const fake = setupFakeApi({
  console: {
    features: { get: () => features },
    apps: {
      byAppId: {
        workflows: {
          draft: {
            callAgentChecklist: { get: () => ({ status: 'valid', findings: [] }) },
          },
        },
      },
    },
  },
})

const nodeId = 'review-node'
const nodeTypes = { [CUSTOM_NODE]: () => null }

function createGraph(agentId = TEST_AGENT_ID, title = 'Review request') {
  const start = createStartNode({ data: { variables: [] } })
  const agent = createNode({
    id: nodeId,
    data: {
      type: BlockEnum.AgentV2,
      title,
      agent_node_kind: 'dify_agent',
      version: '2',
      agent_binding: { binding_type: 'roster_agent', agent_id: agentId },
      agent_task: 'Review the request.',
    },
  })
  const nodes = [start, agent]
  const edges = [createEdge({ source: start.id, target: agent.id })]
  return { nodes, edges }
}

function RefreshDraft() {
  const { handleRefreshWorkflowDraft } = useWorkflowRefreshDraft()
  return (
    <button type="button" onClick={() => void handleRefreshWorkflowDraft()}>
      Refresh draft
    </button>
  )
}

async function renderChecklist({ withCanvas = false, published = true } = {}) {
  await page.viewport(1100, 800)
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  const { nodes, edges } = createGraph()
  const onSelectionChange = vi.fn()
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    features,
    workspacePermissionKeys: [],
  })
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  // PublishedWorkflowApi returns null before the first publish, omitted from the generated response.
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.workflows.publish.get.key({
      type: 'query',
      input: { params: { app_id: TEST_APP_ID } },
    }),
    published ? createWorkflowResponseFixture() : null,
  )
  const screen = await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <EventEmitterContextProvider>
          <AppToaster />
          <TooltipProvider>
            <DatasetsDetailProvider nodes={nodes}>
              <FeaturesProvider>
                <div className="relative z-10 h-16">
                  <WorkflowHeader />
                </div>
                {withCanvas && (
                  <>
                    <RefreshDraft />
                    <div className="h-128 w-full">
                      <Workflow nodes={nodes} edges={edges} />
                    </div>
                  </>
                )}
              </FeaturesProvider>
            </DatasetsDetailProvider>
            {!withCanvas && (
              <div className="h-12 w-full">
                <ReactFlow
                  defaultNodes={nodes}
                  defaultEdges={edges}
                  nodeTypes={nodeTypes}
                  onSelectionChange={onSelectionChange}
                />
              </div>
            )}
          </TooltipProvider>
        </EventEmitterContextProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
      initialStoreState: {
        nodes,
        syncedAgentBindings: { [nodeId]: `roster_agent:${TEST_AGENT_ID}` },
      },
      historyStore: { nodes, edges },
      hooksStoreProps: { doSyncWorkflowDraft: async () => ({ hash: 'synced', updatedAt: 123 }) },
      queryClient,
    },
  )
  return {
    screen,
    onSelectionChange,
    warning: screen.getByRole('button', { name: 'workflow.panel.checklist 1' }),
    checklist: screen.getByRole('dialog', { name: 'workflow.panel.checklist(1)' }),
    publish: screen.getByRole('button', { name: 'workflow.common.publish' }),
    update: screen.getByRole('button', { name: 'workflow.common.publishUpdate' }),
  }
}

it.each(['offline', 'incomplete'])(
  'blocks publication when the agent check is %s until a retry succeeds',
  async (failure) => {
    const check = fake.console.apps.byAppId.workflows.draft.callAgentChecklist.get
    check.mockImplementation(() => {
      if (failure === 'offline') throw networkError()
      return { status: 'incomplete', findings: [] }
    })
    const { screen, warning, checklist, publish, update } = await renderChecklist()
    await expect.element(warning).toBeVisible()
    expect(check).toHaveBeenCalledWith({ params: { app_id: TEST_APP_ID } })
    await publish.click()
    await expect.element(update).toBeDisabled()
    await userEvent.keyboard('{Escape}')
    await expect.element(update).not.toBeInTheDocument()

    await warning.click()
    await expect
      .element(checklist.getByText('workflowAgent.nodes.agent.checklist.incomplete'))
      .toBeVisible()
    check.mockReturnValue({ status: 'valid', findings: [] })
    const retry = hold(check)
    await checklist.getByRole('button', { name: 'common.operation.retry' }).click()
    await retry.arrived
    await expect.element(screen.getByText('common.loading')).toBeVisible()
    await expect
      .element(screen.getByText('workflow.panel.checklistResolved'))
      .not.toBeInTheDocument()
    retry.release()
    await expect.element(screen.getByText('workflow.panel.checklistResolved')).toBeVisible()
    await screen.getByRole('button', { name: 'common.operation.close' }).click()
    await publish.click()
    await expect.element(update).toBeEnabled()
  },
)

function finding(
  reason: PublicationFindingResponse['reason'],
  name: string,
): PublicationFindingResponse {
  return {
    node_id: nodeId,
    source_agent_id: TEST_AGENT_ID,
    can_edit: true,
    fix: { kind: 'agent_config', agent_id: TEST_AGENT_ID },
    reason,
    reference: {
      id: `target-${reason}`,
      kind: reason === 'disabled' || reason === 'not_connected' ? 'external' : 'dify',
      name,
    },
  }
}

it('groups direct child issues by node, hides forbidden names and selects the source node', async () => {
  fake.console.apps.byAppId.workflows.draft.callAgentChecklist.get.mockReturnValue({
    status: 'invalid',
    findings: [
      finding('disabled', 'Reviewer'),
      finding('deleted', 'Archivist'),
      finding('not_connected', 'Translator'),
      finding('unpublished', 'Writer'),
      finding('forbidden', 'Private target'),
      finding('not_configured', 'Proofreader'),
    ],
  })
  const { screen, publish, update, checklist, onSelectionChange } = await renderChecklist()
  await publish.click()
  await expect.element(update).toBeDisabled()
  await expect
    .element(screen.getByText(/Reviewer · agentRoster.external.filters.disabled/))
    .toBeVisible()
  await expect.element(screen.getByText(/Private target/)).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'workflow.panel.checklist' }).click()
  await expect
    .element(checklist.getByRole('link'))
    .toHaveAttribute('href', `/agents/${TEST_AGENT_ID}/configure`)
  await expect.element(checklist.getByText('Review request')).toBeVisible()
  const status = 'agentV2.agentDetail.configure.callAgents.status'
  for (const message of [
    'Reviewer · agentRoster.external.filters.disabled',
    `Archivist · ${status}.deleted`,
    `Translator · ${status}.notConnected`,
    `Writer · ${status}.unpublished`,
    'Proofreader · agentV2.agentDetail.configure.publishError.notConfigured',
  ])
    await expect.element(checklist.getByText(message)).toBeVisible()
  await expect.element(checklist.getByRole('button', { name: /status\.forbidden/ })).toBeVisible()
  await expect.element(checklist).not.toMatchTextContent('Private target')
  await checklist.getByRole('button', { name: /Reviewer/ }).click()
  await expect.element(checklist).not.toBeInTheDocument()
  await expect
    .poll(() => onSelectionChange)
    .toHaveBeenCalledWith(
      expect.objectContaining({ nodes: [expect.objectContaining({ id: nodeId })] }),
    )
})

it.each([
  { status: 400, expected: 'Late change · agentRoster.external.filters.disabled' },
  { status: 503, expected: 'workflowAgent.nodes.agent.checklist.incomplete' },
])(
  'surfaces a structured $status rejection after a valid preflight',
  async ({ status, expected }) => {
    const incomplete = status === 503
    const post = () => {
      throw apiError({
        status,
        code: incomplete ? 'internal_server_error' : 'bad_request',
        message: 'Publication rejected',
        details: {
          details: {
            reason: incomplete ? 'check_incomplete' : 'invalid_call_agent_references',
            status: incomplete ? 'incomplete' : 'invalid',
            findings: incomplete
              ? [{ reason: 'check_incomplete', fix: { kind: 'retry' }, can_edit: false }]
              : [finding('disabled', 'Late change'), finding('forbidden', 'Private name')],
          },
        },
      })
    }
    fake.use({ console: { apps: { byAppId: { workflows: { publish: { post } } } } } })
    const { publish, update, checklist } = await renderChecklist()
    await publish.click()
    await update.click()
    await expect
      .element(checklist.getByRole('button', { name: 'common.operation.retry' }))
      .toBeVisible()
    await expect.element(checklist.getByText(expected)).toBeVisible()
    await expect.element(checklist).not.toMatchTextContent('Private name')
  },
)

async function rejectEvaluationPublish(error: ReturnType<typeof apiError>) {
  const post = () => {
    throw error
  }
  fake.use({ console: { apps: { byAppId: { workflows: { publish: { evaluation: { post } } } } } } })
  const { publish, checklist, screen } = await renderChecklist({ published: false })
  await publish.click()
  await screen
    .getByRole('button', { name: 'workflow.common.publishAsEvaluationWorkflow', exact: true })
    .click()
  const toast = page.getByRole('region', { name: 'common.toast.notifications' }).getByRole('dialog')
  return { checklist, toast }
}

it('shows the rejection message when evaluation publication fails outside the checklist', async () => {
  const message = 'You cannot publish this evaluation workflow.'
  const { checklist, toast } = await rejectEvaluationPublish(
    apiError({ status: 403, code: 'forbidden', message }),
  )
  await expect.element(toast).toBeVisible()
  await expect.element(toast).toMatchTextContent(message)
  await expect.element(checklist).not.toBeInTheDocument()
})

it('opens the checklist without a duplicate error toast when a called agent becomes unavailable during evaluation publication', async () => {
  const { checklist, toast } = await rejectEvaluationPublish(
    apiError({
      status: 400,
      code: 'bad_request',
      message: 'Publication rejected',
      details: {
        details: {
          reason: 'invalid_call_agent_references',
          status: 'invalid',
          findings: [finding('disabled', 'Evaluation reviewer')],
        },
      },
    }),
  )
  await expect
    .element(checklist.getByText('Evaluation reviewer · agentRoster.external.filters.disabled'))
    .toBeVisible()
  await expect.element(toast).not.toBeInTheDocument()
})

it('rechecks the synced draft and stops before publication if it has changed', async () => {
  const { publish, update, checklist } = await renderChecklist()
  await publish.click()
  await expect.element(update).toBeEnabled()
  fake.console.apps.byAppId.workflows.draft.callAgentChecklist.get.mockReturnValue({
    status: 'invalid',
    findings: [
      {
        ...finding('unpublished', 'Draft agent'),
        can_edit: false,
        fix: { kind: 'contact_maintainer' },
      },
    ],
  })
  await update.click()
  await expect.element(checklist.getByText(/Draft agent .*contactMaintainer/)).toBeVisible()
  await expect.element(checklist.getByRole('link')).not.toBeInTheDocument()
})

it('clears the injected checklist and publication blocker when the saved draft replaces an agent', async () => {
  const replacement = '00000000-0000-4000-8000-000000000002'
  let savedDraft = createWorkflowResponseFixture({
    hash: 'renamed',
    graph: createGraph(TEST_AGENT_ID, 'Renamed review'),
  })
  const check = fake.console.apps.byAppId.workflows.draft.callAgentChecklist.get
  check.mockReturnValue({ status: 'invalid', findings: [finding('disabled', 'Reviewer')] })
  fake.use({
    console: {
      agent: {
        byAgentId: {
          get: ({ params }) =>
            createAgentFixture({
              id: params.agent_id,
              name: params.agent_id === replacement ? 'Replacement' : 'Original',
            }),
        },
      },
      apps: {
        byAppId: {
          workflows: {
            draft: {
              get: () => savedDraft,
              variables: { get: () => ({ items: [], total: 0 }) },
            },
          },
        },
      },
    },
  })
  const { screen, publish, update, checklist } = await renderChecklist({ withCanvas: true })
  await expect.element(screen.getByText('Original')).toBeVisible()
  await publish.click()
  await expect.element(update).toBeDisabled()
  await screen.getByRole('button', { name: 'workflow.panel.checklist' }).click()
  await expect
    .element(checklist.getByText('Reviewer · agentRoster.external.filters.disabled'))
    .toBeVisible()
  await checklist.getByRole('button', { name: 'common.operation.close' }).click()

  const refresh = screen.getByRole('button', { name: 'Refresh draft' })
  await refresh.click()
  await expect.element(screen.getByText('Renamed review')).toBeVisible()
  expect(check).toHaveBeenCalledTimes(1)

  savedDraft = createWorkflowResponseFixture({ hash: 'rebound', graph: createGraph(replacement) })
  check.mockReturnValue({ status: 'valid', findings: [] })
  await refresh.click()
  await expect.element(screen.getByText('Replacement')).toBeVisible()
  await expect.poll(() => check.mock.calls.length).toBe(2)
  await publish.click()
  await expect.element(update).toBeEnabled()
  await userEvent.keyboard('{Escape}')
  await screen.getByRole('button', { name: 'workflow.panel.checklist' }).click()
  await expect.element(screen.getByText('workflow.panel.checklistResolved')).toBeVisible()
})
