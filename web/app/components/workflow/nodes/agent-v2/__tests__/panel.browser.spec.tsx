import type { ReactFlowInstance } from 'reactflow'
import type { AgentV2NodeType } from '../types'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import ReactFlow, { ReactFlowProvider, useNodes, useReactFlow } from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { getAgentOutputToken } from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import {
  createHooksStore,
  fullWorkflowAccessControl,
  HooksStoreContext,
} from '@/app/components/workflow/hooks-store/store'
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

const report = { name: 'report', type: 'string' as const, required: false }
const reportTask = `Generate ${getAgentOutputToken('report')}`

async function setup({
  nodeData = {},
  canEdit = true,
  external = false,
  limit,
}: {
  nodeData?: Partial<AgentV2NodeType>
  canEdit?: boolean
  external?: boolean
  limit?: number
} = {}) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentRoster, common, workflow, workflowAgent } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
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
  const createHooks = (editable: boolean) =>
    createHooksStore({
      accessControl: { ...fullWorkflowAccessControl, canEdit: editable },
      doSyncWorkflowDraft: async () => {},
    })
  const data: AgentV2NodeType = {
    title: 'Agent',
    desc: '',
    type: BlockEnum.AgentV2,
    agent_node_kind: 'dify_agent',
    version: '2',
    ...nodeData,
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
  const initialNodes = [createNode({ id: 'agent-node', data })]
  const workflowElement = (hooksStore: ReturnType<typeof createHooksStore>) => (
    <I18nextProvider i18n={i18n}>
      <QueryProvider>
        <EditorResourceScope resource={{ kind: 'snippet', snippetId: 'output-test' }}>
          <WorkflowContext value={store}>
            <HooksStoreContext value={hooksStore}>
              <EventEmitterContextProvider>
                <ReactFlowProvider>
                  <ReactFlow defaultNodes={initialNodes} />
                  <Panel />
                </ReactFlowProvider>
              </EventEmitterContextProvider>
            </HooksStoreContext>
          </WorkflowContext>
        </EditorResourceScope>
      </QueryProvider>
    </I18nextProvider>
  )
  const screen = await render(workflowElement(createHooks(canEdit)))
  const task = screen.getByRole('textbox', { name: 'Agent task' })
  const editor = screen.getByRole('dialog', { name: 'Output variable editor' })
  return {
    screen,
    task,
    editor,
    editName: editor.getByRole('textbox', { name: 'Field name' }),
    outputToken: (name: string) => task.getByRole('button', { name: `Edit ${name}` }),
    getNodeData: () => flow.getNode('agent-node')!.data,
    updateNodeData: (patch: Partial<AgentV2NodeType>) =>
      flow.setNodes((nodes) =>
        nodes.map((node) =>
          node.id === 'agent-node' ? { ...node, data: { ...node.data, ...patch } } : node,
        ),
      ),
    setCanEdit: (editable: boolean) => screen.rerender(workflowElement(createHooks(editable))),
  }
}

it('describes the native Agent task with the formatted workspace text limit', async () => {
  const { screen, task } = await setup({ limit: 4321 })
  const description =
    'The agent receives up to 4,321 characters from each referenced text variable. Text you type or paste here is sent separately as task instructions.'

  await expect.element(screen.getByText(description)).toBeVisible()
  await expect.element(task).toHaveAccessibleDescription(description)
})

it.each([
  { external: false, limit: undefined },
  { external: true, limit: 4321 },
])('omits the task text limit for external=$external and limit=$limit', async (options) => {
  const { screen, task } = await setup(options)

  await expect.element(task).toBeVisible()
  await expect.element(task).not.toHaveAccessibleDescription()
  await expect
    .element(screen.getByText(/characters from each referenced text variable/))
    .not.toBeInTheDocument()
})

it('keeps a newly inserted output focused until its declaration is saved', async () => {
  const { screen, task, getNodeData } = await setup()
  await task.fill('Generate ')
  await userEvent.keyboard('/')
  await screen.getByRole('button', { name: 'New output' }).click()
  const name = screen.getByRole('textbox', { name: 'Field name' })
  await expect.element(name).toHaveFocus()
  await name.fill('report')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).not.toBeInTheDocument()
  await expect.poll(() => getNodeData().agent_declared_outputs).toEqual([report])
  await expect.poll(() => getNodeData().agent_task).toBe(reportTask)
})

it('discards an unsaved rename on Escape and returns focus to the output token', async () => {
  const { editor, editName, outputToken } = await setup({
    nodeData: {
      agent_task: reportTask,
      agent_declared_outputs: [report],
    },
  })
  const token = outputToken('report')
  await token.click()
  await expect.element(editName).toHaveValue('report')
  await editName.fill('unsaved')
  await userEvent.keyboard('{Escape}')
  await expect.element(editor).not.toBeInTheDocument()
  await expect.element(token).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(editName).toHaveValue('report')
})

it('saves an output rename to the task and declaration and reopens with the new name', async () => {
  const { editor, editName, outputToken, getNodeData } = await setup({
    nodeData: {
      agent_task: reportTask,
      agent_declared_outputs: [report],
    },
  })
  await outputToken('report').click()
  await editName.fill('summary')
  await editor.getByRole('button', { name: 'Confirm' }).click()
  await expect.element(editor).not.toBeInTheDocument()
  await expect
    .poll(() => getNodeData().agent_declared_outputs)
    .toEqual([{ ...report, name: 'summary' }])
  await expect
    .poll(() => getNodeData().agent_task)
    .toBe(`Generate ${getAgentOutputToken('summary')}`)
  await outputToken('summary').click()
  await expect.element(editName).toHaveValue('summary')
})

it('shows reserved output references as non-interactive task text', async () => {
  const { task, editor, outputToken } = await setup({
    nodeData: {
      agent_task: `Generate ${getAgentOutputToken('text')}`,
    },
  })
  await expect.element(task.getByText('text', { exact: true })).toBeVisible()
  await expect.element(outputToken('text')).not.toBeInTheDocument()
  await task.getByText('text', { exact: true }).click()
  await expect.element(editor).not.toBeInTheDocument()
})

it('lets a read-only viewer inspect the task and outputs without editing either', async () => {
  const { screen, task, outputToken } = await setup({
    nodeData: { agent_task: reportTask, agent_declared_outputs: [report] },
    canEdit: false,
  })
  await expect.element(task).toHaveAttribute('contenteditable', 'false')
  await expect.element(task.getByText('report', { exact: true })).toBeVisible()
  await expect.element(outputToken('report')).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Output Variables' }).click()
  await expect.element(screen.getByRole('button', { name: 'New output' })).toBeDisabled()
})

it('closes the open output editor when editing access is revoked', async () => {
  const { task, editor, outputToken, setCanEdit } = await setup({
    nodeData: {
      agent_task: reportTask,
      agent_declared_outputs: [report],
    },
  })
  const token = outputToken('report')
  await token.click()
  await expect.element(editor).toBeVisible()
  await setCanEdit(false)
  await expect.element(task.getByText('report', { exact: true })).toBeVisible()
  await expect.element(token).not.toBeInTheDocument()
  await expect.element(editor).not.toBeInTheDocument()
  await setCanEdit(true)
  await expect.element(token).toBeEnabled()
  await expect.element(editor).not.toBeInTheDocument()
})

it('closes the output editor when a graph update replaces the task and its token', async () => {
  const { task, editor, editName, outputToken, updateNodeData } = await setup({
    nodeData: {
      agent_task: reportTask,
      agent_declared_outputs: [report],
    },
  })
  await outputToken('report').click()
  await expect.element(editName).toHaveFocus()
  updateNodeData({ agent_task: `Revise ${getAgentOutputToken('report')}` })
  await expect.element(task).toMatchTextContent(/^Revise /)
  await expect.element(editor).not.toBeInTheDocument()
  await outputToken('report').click()
  await expect.element(editName).toHaveValue('report')
})

it('keeps the open output editor focused when the graph updates output declarations', async () => {
  const { editor, editName, outputToken, updateNodeData } = await setup({
    nodeData: {
      agent_task: reportTask,
      agent_declared_outputs: [report],
    },
  })
  const token = outputToken('report')
  await token.click()
  await expect.element(editName).toHaveFocus()
  await editName.fill('unsaved')
  updateNodeData({ agent_declared_outputs: [{ ...report, type: 'number' }] })
  await expect.element(token.getByText('number', { exact: true })).toBeVisible()
  await expect.element(editor).toBeVisible()
  await expect.element(editName).toHaveValue('unsaved')
  await expect.element(editName).toHaveFocus()
})
