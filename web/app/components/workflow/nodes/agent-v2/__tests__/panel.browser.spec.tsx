import type { ReactFlowInstance } from 'reactflow'
import type { AgentV2NodeType } from '../types'
import ReactFlow, { ReactFlowProvider, useNodes, useReactFlow } from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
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
import { consoleQuery } from '@/service/console'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { AgentV2Panel } from '../panel'

it('keeps a new output focused through graph updates and allows editing it from the task', async () => {
  // The native input must keep focus through Lexical metadata updates and graph rerenders.
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper()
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
  const screen = await render(workflow(hooks))
  const task = screen.getByRole('textbox', { name: 'workflowAgent.nodes.agent.task.label' })
  await task.fill('Generate ')
  await userEvent.keyboard('/')
  await screen
    .getByRole('button', { name: 'workflowAgent.nodes.agent.outputVars.newOutput' })
    .click()
  const name = screen.getByRole('textbox', {
    name: 'workflowAgent.nodes.agent.outputVars.nameLabel',
  })
  await expect.element(name).toHaveFocus()
  await name.fill('report')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).not.toBeInTheDocument()
  await expect
    .poll(() => flow.getNode('agent-node')!.data.agent_declared_outputs)
    .toEqual([{ name: 'report', type: 'string', required: false }])
  await expect
    .poll(() => flow.getNode('agent-node')!.data.agent_task)
    .toContain('[§output:report:report§]')

  const token = task.getByRole('button', {
    name: 'workflowAgent.nodes.agent.outputVars.edit:{"name":"report"}',
  })
  await token.click()
  const editor = screen.getByRole('dialog', {
    name: 'workflowAgent.nodes.agent.outputVars.editorLabel',
  })
  const existingName = editor.getByRole('textbox', {
    name: 'workflowAgent.nodes.agent.outputVars.nameLabel',
  })
  await expect.element(existingName).toHaveValue('report')
  await existingName.fill('unsaved')
  await userEvent.keyboard('{Escape}')
  await expect.element(editor).not.toBeInTheDocument()
  await expect.element(token).toHaveFocus()

  await userEvent.keyboard('{Enter}')
  await expect.element(existingName).toHaveValue('report')
  await existingName.fill('summary')
  await editor.getByRole('button', { name: 'workflowAgent.nodes.agent.outputVars.confirm' }).click()
  await expect.element(editor).not.toBeInTheDocument()
  await expect
    .poll(() => flow.getNode('agent-node')!.data.agent_declared_outputs)
    .toEqual([{ name: 'summary', type: 'string', required: false }])
  await expect
    .poll(() => flow.getNode('agent-node')!.data.agent_task)
    .toContain('[§output:summary:summary§]')

  const renamedToken = task.getByRole('button', {
    name: 'workflowAgent.nodes.agent.outputVars.edit:{"name":"summary"}',
  })
  await renamedToken.click()
  await expect.element(editor).toBeVisible()
  await screen.rerender(
    workflow(createHooksStore({ accessControl: { ...fullWorkflowAccessControl, canEdit: false } })),
  )
  await expect.element(renamedToken).toBeDisabled()
  await expect.element(editor).not.toBeInTheDocument()
  queryClient.clear()
})
