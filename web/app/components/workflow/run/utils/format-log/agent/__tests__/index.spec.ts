import type { AgentLogItem, NodeTracing } from '@/types/workflow'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum } from '@/app/components/workflow/types'
import format from '..'

const createTrace = (
  agentLog: NonNullable<NodeTracing['execution_metadata']>['agent_log'],
  nodeType: BlockEnum = BlockEnum.Agent,
): NodeTracing =>
  createNodeTracing({
    node_id: 'agent-node',
    node_type: nodeType,
    execution_metadata: {
      total_tokens: 0,
      total_price: 0,
      currency: 'USD',
      agent_log: agentLog,
    },
  })

const createLog = (messageId: string, parentId?: string): AgentLogItem => ({
  message_id: messageId,
  parent_id: parentId,
  node_execution_id: 'execution-1',
  node_id: 'agent-node',
  label: messageId,
  data: {},
  status: 'succeeded',
})

describe('agent format log', () => {
  it('should transform flat agent logs into a tree', () => {
    const [result] = format([
      createTrace([
        createLog('root'),
        createLog('child-1', 'root'),
        createLog('child-2', 'root'),
        createLog('grandchild', 'child-1'),
      ]),
    ])

    expect(result!.agentLog).toEqual([
      expect.objectContaining({
        message_id: 'root',
        children: [
          expect.objectContaining({
            message_id: 'child-1',
            children: [expect.objectContaining({ message_id: 'grandchild' })],
          }),
          expect.objectContaining({ message_id: 'child-2' }),
        ],
      }),
    ])
  })

  it.each([BlockEnum.Agent, BlockEnum.AgentV2])(
    'restores tool actions from %s execution metadata in call order',
    (nodeType) => {
      const actions = [
        {
          message_id: 'call-1',
          label: 'Lookup',
          data: { tool_input: 'Paris', tool_output: 'France' },
          status: 'succeeded',
          error: null,
          metadata: { agent_node_version: '2', kind: 'tool', attempt: 0 },
        },
        {
          message_id: 'call-2',
          label: 'Lookup',
          data: { tool_input: 'Tokyo', tool_output: '' },
          status: 'failed',
          error: 'Timed out',
        },
      ]
      const [result] = format([createTrace({ action_logs: actions }, nodeType)])

      expect(result!.agentLog).toEqual(actions)
    },
  )

  it('leaves older Agent V2 executions without saved actions empty', () => {
    const [result] = format([createTrace({ agent_backend: {} })])

    expect(result!.agentLog).toEqual([])
  })

  it('should remove one-step circle log entries', () => {
    const [result] = format([createTrace([createLog('root'), createLog('root', 'root')])])

    expect(result!.agentLog).toEqual([
      expect.objectContaining({
        message_id: 'root',
        hasCircle: true,
        children: [],
      }),
    ])
  })

  it('should not attach agent logs to unsupported node types', () => {
    const [result] = format([createTrace([createLog('root')], BlockEnum.Start)])

    expect(result!.agentLog).toEqual([])
  })
})
