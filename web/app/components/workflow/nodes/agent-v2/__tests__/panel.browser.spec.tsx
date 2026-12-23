import type { ReactFlowInstance } from 'reactflow'
import type { AgentV2NodeType } from '../types'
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
import { consoleQuery } from '@/service/console'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { AgentV2Panel } from '../panel'

// boundary: preserve the locale's actual limit text while using translation keys for the existing editor scenarios.
vi.mock('react-i18next', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-i18next')>()
  const { default: workflowAgent } = await import('@/i18n/locales/en-US/workflow-agent.json')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  return {
    ...actual,
    ...createReactI18nextMock({
      'workflowAgent.nodes.agent.task.textVariableCharacterLimit':
        workflowAgent['nodes.agent.task.textVariableCharacterLimit'],
    }),
  }
})

const outputPrefix = 'workflowAgent.nodes.agent.outputVars'
const report = { name: 'report', type: 'string' as const, required: false }
const reportTask = `Generate ${getAgentOutputToken('report')}`
const lockedAgentId = '7540067d-fcde-46f9-966c-71833049e53a'

setupFakeApi({
  console: {
    agent: {
      byAgentId: {
        get: () => {
          throw apiError({
            status: 403,
            code: 'agent_disabled',
            message: 'Agent disabled by quota.',
            details: {
              details: {
                id: lockedAgentId,
                name: 'Research Agent',
                icon_type: 'emoji',
                icon: '🧪',
              },
            },
          })
        },
      },
    },
  },
})

async function setup(
  nodeData: Partial<AgentV2NodeType> = {},
  canEdit = true,
  { external = false, limit }: { external?: boolean; limit?: number } = { limit: 4000 },
) {
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const features = createFeaturesFixture(
    limit === undefined ? {} : { workflow_agent_text_variable_character_limit: limit },
  )
  // A decoded response from an earlier server can omit the limit.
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
  const workflow = (hooksStore: ReturnType<typeof createHooksStore>) => (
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
  )
  const screen = await render(workflow(createHooks(canEdit)))
  const task = screen.getByRole('textbox', { name: 'workflowAgent.nodes.agent.task.label' })
  const editor = screen.getByRole('dialog', { name: `${outputPrefix}.editorLabel` })
  return {
    screen,
    task,
    editor,
    editName: editor.getByRole('textbox', { name: `${outputPrefix}.nameLabel` }),
    outputToken: (name: string) =>
      task.getByRole('button', { name: `${outputPrefix}.edit:${JSON.stringify({ name })}` }),
    getNodeData: () => flow.getNode('agent-node')!.data,
    updateNodeData: (patch: Partial<AgentV2NodeType>) =>
      flow.setNodes((nodes) =>
        nodes.map((node) =>
          node.id === 'agent-node' ? { ...node, data: { ...node.data, ...patch } } : node,
        ),
      ),
    setCanEdit: (editable: boolean) => screen.rerender(workflow(createHooks(editable))),
  }
}

// spec: agent-v2-workflow-execution/open-a-workflow-with-a-quota-disabled-roster-agent
it('shows the locked Agent identity and status in settings and still allows replacement', async () => {
  const { screen } = await setup({
    agent_binding: { binding_type: 'roster_agent', agent_id: lockedAgentId },
  })

  await expect.element(screen.getByText('Research Agent')).toBeVisible()
  await expect.element(screen.getByText('🧪')).toBeVisible()
  await expect.element(screen.getByText('app.studio.planLocked.status')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'workflowAgent.nodes.agent.roster.change' }))
    .toBeEnabled()
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.retry' }))
    .not.toBeInTheDocument()
  await expect
    .element(
      screen.getByRole('button', { name: /^workflowAgent\.nodes\.agent\.roster\.openPanel/ }),
    )
    .not.toBeInTheDocument()
})

// spec: agent-v2-workflow-execution/show-the-agent-task-text-limit
it('describes the native Agent task with the formatted workspace text limit', async () => {
  const { screen, task } = await setup({}, true, { limit: 4321 })
  const description =
    'The agent receives up to 4,321 characters from each referenced text variable. Text you type or paste here is sent separately as task instructions.'

  await expect.element(screen.getByText(description)).toBeVisible()
  await expect.element(task).toHaveAccessibleDescription(description)
})

// spec: agent-v2-workflow-execution/omit-a-task-limit-when-unavailable
it.each([
  { external: false, limit: undefined },
  { external: true, limit: 4321 },
])('omits the task text limit for external=$external and limit=$limit', async (options) => {
  const { screen, task } = await setup({}, true, options)

  await expect.element(task).toBeVisible()
  await expect.element(task).not.toHaveAccessibleDescription()
  await expect
    .element(screen.getByText(/characters from each referenced text variable/))
    .not.toBeInTheDocument()
})

// spec: agent-v2-workflow-execution/correct-an-unsupported-task-reference
it('keeps an existing task editable and clears its warning after correction', async () => {
  const originalTask = 'Review {{#sys.user_id#}}{{#sys.user_id#}}'
  const { screen, task, getNodeData } = await setup({ agent_task: originalTask })
  const warning = screen.getByText(
    'workflow.nodes.agent.task.unsupportedVariables:{"variables":"sys.user_id"}',
  )
  await expect.element(warning).toBeVisible()
  await expect.element(task).toHaveAttribute('aria-invalid', 'true')
  expect(getNodeData().agent_task).toBe(originalTask)

  const references = task.getByText('sys.user_id')
  await references.first().click()
  await userEvent.keyboard('{Backspace}')
  await expect.poll(() => getNodeData().agent_task).toBe('Review {{#sys.user_id#}}')
  await expect.element(warning).toBeVisible()
  await references.click()
  await userEvent.keyboard('{Backspace}')
  await expect.poll(() => getNodeData().agent_task).toBe('Review ')
  await expect.element(warning).not.toBeInTheDocument()
  await expect.element(task).not.toHaveAttribute('aria-invalid')
})

it('keeps a newly inserted output focused until its declaration is saved', async () => {
  const { screen, task, getNodeData } = await setup()
  await task.fill('Generate ')
  await userEvent.keyboard('/')
  await screen.getByRole('button', { name: `${outputPrefix}.newOutput` }).click()
  const name = screen.getByRole('textbox', { name: `${outputPrefix}.nameLabel` })
  await expect.element(name).toHaveFocus()
  await name.fill('report')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).not.toBeInTheDocument()
  await expect.poll(() => getNodeData().agent_declared_outputs).toEqual([report])
  await expect.poll(() => getNodeData().agent_task).toBe(reportTask)
})

it('discards an unsaved rename on Escape and returns focus to the output token', async () => {
  const { editor, editName, outputToken } = await setup({
    agent_task: reportTask,
    agent_declared_outputs: [report],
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
    agent_task: reportTask,
    agent_declared_outputs: [report],
  })
  await outputToken('report').click()
  await editName.fill('summary')
  await editor.getByRole('button', { name: `${outputPrefix}.confirm` }).click()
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
    agent_task: `Generate ${getAgentOutputToken('text')}`,
  })
  await expect.element(task.getByText('text', { exact: true })).toBeVisible()
  await expect.element(outputToken('text')).not.toBeInTheDocument()
  await task.getByText('text', { exact: true }).click()
  await expect.element(editor).not.toBeInTheDocument()
})

it('lets a read-only viewer inspect the task and outputs without editing either', async () => {
  const { screen, task, outputToken } = await setup(
    { agent_task: reportTask, agent_declared_outputs: [report] },
    false,
  )
  await expect.element(task).toHaveAttribute('contenteditable', 'false')
  await expect.element(task.getByText('report', { exact: true })).toBeVisible()
  await expect.element(outputToken('report')).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'workflow.nodes.common.outputVars' }).click()
  await expect
    .element(screen.getByRole('button', { name: `${outputPrefix}.newOutput` }))
    .toBeDisabled()
})

it('closes the open output editor when editing access is revoked', async () => {
  const { task, editor, outputToken, setCanEdit } = await setup({
    agent_task: reportTask,
    agent_declared_outputs: [report],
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
    agent_task: reportTask,
    agent_declared_outputs: [report],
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
    agent_task: reportTask,
    agent_declared_outputs: [report],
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
