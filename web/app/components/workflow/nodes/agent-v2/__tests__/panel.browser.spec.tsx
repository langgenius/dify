import type { ReactFlowInstance } from 'reactflow'
import type { AgentV2NodeType } from '../types'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import ReactFlow, { ReactFlowProvider, useNodes, useReactFlow } from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import { createHooksStore, HooksStoreContext } from '@/app/components/workflow/hooks-store/store'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { ExternalAgentTaskField } from '@/features/agent-v2/external-agent/workflow-preview/task-field'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import common from '@/i18n/locales/en-US/common.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { consoleQuery } from '@/service/console'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { AgentV2Panel } from '../panel'

// boundary: use real locale resources to verify the formatted description announced by the editor.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

async function renderPanel({
  external = false,
  limit,
}: { external?: boolean; limit?: number } = {}) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, common, workflow, workflowAgent } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  const features = createFeaturesFixture(
    limit === undefined ? {} : { workflow_agent_text_variable_character_limit: limit },
  )
  // An older server's decoded response omits the field that the current contract requires.
  if (limit === undefined)
    Reflect.deleteProperty(features, 'workflow_agent_text_variable_character_limit')
  queryClient.setQueryData(consoleQuery.features.get.queryKey(), features)
  if (external) {
    queryClient.setQueryData(
      consoleQuery.externalAgents.capabilities.get.queryKey(),
      createExternalAgentCapabilities(),
    )
  }
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  const store = createWorkflowStore({})
  const hooks = createHooksStore({ doSyncWorkflowDraft: async () => {} })
  const data: AgentV2NodeType = {
    title: 'Agent',
    desc: '',
    type: BlockEnum.AgentV2,
    agent_node_kind: 'dify_agent',
    version: '2',
  }
  let flow: ReactFlowInstance<AgentV2NodeType>
  function Panel() {
    flow = useReactFlow<AgentV2NodeType>()
    const node = useNodes<AgentV2NodeType>().find((node) => node.id === 'agent-node')
    if (external && node) {
      return (
        <ExternalAgentTaskField
          id={node.id}
          value=""
          outputs={[]}
          onChange={() => {}}
          onOutputsChange={() => {}}
        />
      )
    }
    return node ? (
      <AgentV2Panel
        id={node.id}
        data={node.data}
        panelProps={{
          getInputVars: () => [],
          toVarInputs: () => [],
          runInputData: {},
          runInputDataRef: { current: {} },
          setRunInputData: () => {},
          runResult: null,
        }}
      />
    ) : null
  }
  const screen = await render(
    <I18nextProvider i18n={i18n}>
      <QueryProvider>
        <EditorResourceScope resource={{ kind: 'snippet', snippetId: 'output-test' }}>
          <WorkflowContext value={store}>
            <HooksStoreContext value={hooks}>
              <EventEmitterContextProvider>
                <ReactFlowProvider>
                  <ReactFlow defaultNodes={[createNode({ id: 'agent-node', data })]} />
                  <Panel />
                </ReactFlowProvider>
              </EventEmitterContextProvider>
            </HooksStoreContext>
          </WorkflowContext>
        </EditorResourceScope>
      </QueryProvider>
    </I18nextProvider>,
  )
  onTestFinished(() => queryClient.clear())
  return {
    screen,
    task: screen.getByRole('textbox', { name: 'Agent task' }),
    getNodeData: () => flow.getNode('agent-node')!.data,
  }
}

it('describes the native Agent task with the formatted workspace text limit', async () => {
  const { screen, task } = await renderPanel({ limit: 4321 })
  const description =
    'The agent receives up to 4,321 characters from each referenced text variable. Text you type or paste here is sent separately as task instructions.'

  await expect.element(screen.getByText(description)).toBeVisible()
  await expect.element(task).toHaveAccessibleDescription(description)
})

it.each([
  { external: false, limit: undefined },
  { external: true, limit: 4321 },
])('omits the task text limit for external=$external and limit=$limit', async (options) => {
  const { screen, task } = await renderPanel(options)

  await expect.element(task).toBeVisible()
  await expect.element(task).not.toHaveAccessibleDescription()
  await expect
    .element(screen.getByText(/characters from each referenced text variable/))
    .not.toBeInTheDocument()
})

it('keeps the new output name focused while graph synchronization updates the task', async () => {
  // The native input must keep focus through Lexical metadata updates and graph rerenders.
  const { screen, task, getNodeData } = await renderPanel()
  await task.fill('Generate ')
  await userEvent.keyboard('/')
  await screen.getByRole('button', { name: 'New output' }).click()
  const name = screen.getByRole('textbox', {
    name: 'Field name',
  })
  await expect.element(name).toHaveFocus()
  await name.fill('report')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).not.toBeInTheDocument()
  await expect
    .poll(() => getNodeData().agent_declared_outputs)
    .toEqual([{ name: 'report', type: 'string', required: false }])
  await expect.poll(() => getNodeData().agent_task).toContain('[§output:report:report§]')
})
