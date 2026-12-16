import ReactFlow from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import {
  createEdge,
  createNode,
  createStartNode,
} from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '@/app/components/workflow/__tests__/workflow-browser-test-env'
import { BlockEnum, InputVarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TEST_APP_ID } from '@/test/console/ids'
import { AgentTaskField } from '../agent-task-field'

// spec: agent-v2-workflow-execution/select-a-task-input-in-chatflow
it('offers only upstream outputs in the Chatflow task picker', async () => {
  const nodes = [
    createStartNode({
      id: 'start',
      data: {
        variables: [{ variable: 'topic', type: InputVarType.textInput, label: 'Topic' }],
      },
    }),
    createNode({ id: 'agent', data: { type: BlockEnum.AgentV2 } }),
  ]
  const onChange = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <EventEmitterContextProvider>
      <ReactFlow
        defaultNodes={nodes}
        defaultEdges={[createEdge({ source: 'start', target: 'agent' })]}
      />
      <AgentTaskField
        id="agent"
        value=""
        outputs={[]}
        onChange={onChange}
        onOutputsChange={vi.fn()}
      />
    </EventEmitterContextProvider>,
    {
      resource: {
        kind: 'app',
        appId: TEST_APP_ID,
        mode: 'advanced-chat',
        collaborationEnabled: false,
      },
      initialStoreState: {
        environmentVariables: [
          { id: 'env', name: 'API_KEY', value_type: 'secret', value: '', description: '' },
        ],
        conversationVariables: [
          { id: 'conversation', name: 'history', value_type: 'string', value: '', description: '' },
        ],
      },
    },
  )

  await screen.getByRole('textbox', { name: 'workflowAgent.nodes.agent.task.label' }).click()
  await userEvent.keyboard('/')
  const topic = screen.getByText('topic')
  await expect.element(topic).toBeVisible()
  for (const name of ['sys.user_id', 'sys.conversation_id', 'query', 'files', 'API_KEY', 'history'])
    await expect.element(screen.getByText(name)).not.toBeInTheDocument()
  await topic.click()
  await expect.poll(() => onChange.mock.lastCall?.[0]).toBe('{{#start.topic#}}')
})
