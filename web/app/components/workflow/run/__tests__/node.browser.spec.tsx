import type { NodeTracing } from '@/types/workflow'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import common from '@/i18n/locales/en-US/common.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import tools from '@/i18n/locales/en-US/tools.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import workflowDebug from '@/i18n/locales/en-US/workflow-debug.json'
import workflowHumanInput from '@/i18n/locales/en-US/workflow-human-input.json'
import workflowLogic from '@/i18n/locales/en-US/workflow-logic.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import TracingPanel from '../tracing-panel'

vi.unmock('react-i18next')

const createNode = (overrides: Partial<NodeTracing> = {}) =>
  createNodeTracing({
    id: 'trace-node-1',
    node_id: 'node-1',
    node_type: BlockEnum.Code,
    title: 'Code Node',
    expand: true,
    inputs: { query: 'test' },
    process_data: undefined,
    outputs: undefined,
    created_by: { id: 'user-1', name: 'Alice', email: 'alice@example.com' },
    execution_metadata: { total_tokens: 1240, total_price: 0, currency: 'USD' },
    ...overrides,
  })

async function setup(list: NodeTracing[]) {
  onTestFinished(guardUnexpectedFetch())
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: {
      'en-US': {
        agentV2,
        common,
        runLog,
        tools,
        workflow,
        workflowAgent,
        workflowDebug,
        workflowHumanInput,
        workflowLogic,
      },
    },
  })
  return render(
    <I18nextProvider i18n={i18n}>
      <Providers>
        <div style={{ width: 400 }}>
          <TracingPanel list={list} />
        </div>
      </Providers>
    </I18nextProvider>,
  )
}

function expectAbove(upper: Element, lower: Element) {
  expect(upper.getBoundingClientRect().bottom).toBeLessThanOrEqual(
    lower.getBoundingClientRect().top,
  )
}

describe('Tracing node status placement', () => {
  it('places the failure banner above the tool calls entry and INPUT', async () => {
    const screen = await setup([
      createNode({
        node_type: BlockEnum.Agent,
        title: 'Research Agent',
        status: NodeRunningStatus.Failed,
        error: 'The model provider returned 500 Internal Server Error.',
        execution_metadata: {
          total_tokens: 1240,
          total_price: 0,
          currency: 'USD',
          agent_log: {
            action_logs: [
              {
                message_id: 'call-1',
                label: 'Search',
                status: 'succeeded',
                error: null,
                data: {},
                metadata: { agent_node_version: '2', kind: 'tool' },
              },
            ],
          },
        },
      }),
    ])

    const status = screen.getByRole('status')
    const trigger = screen.getByRole('button', { name: /Tool Calls/ })
    const inputHeading = screen.getByText('INPUT', { exact: true })

    await expect
      .element(status)
      .toHaveTextContent('The model provider returned 500 Internal Server Error.')
    await expect.element(trigger).toBeVisible()
    await expect.element(inputHeading).toBeVisible()

    expectAbove(status.element(), trigger.element())
    expectAbove(trigger.element(), inputHeading.element())
  })

  it('places stopped, paused, and exception banners above nested log triggers and INPUT', async () => {
    const screen = await setup([
      createNode({
        id: 'iter-1',
        node_id: 'iter-node',
        node_type: BlockEnum.Iteration,
        title: 'Batch Iteration',
        status: NodeRunningStatus.Stopped,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          iteration_duration_map: { 0: 0.5 },
        },
      }),
      createNode({
        id: 'iter-child-1',
        node_id: 'iter-child-node',
        expand: false,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          iteration_id: 'iter-node',
          iteration_index: 0,
        },
      }),
      createNode({
        id: 'loop-1',
        node_id: 'loop-node',
        node_type: BlockEnum.Loop,
        title: 'Retry Loop',
        status: NodeRunningStatus.Paused,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          loop_duration_map: { 0: 0.5 },
        },
      }),
      createNode({
        id: 'loop-child-1',
        node_id: 'loop-child-node',
        expand: false,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          loop_id: 'loop-node',
          loop_index: 0,
        },
      }),
      createNode({
        id: 'retry-1',
        node_id: 'retry-node',
        node_type: BlockEnum.Code,
        title: 'Retried Code',
        status: NodeRunningStatus.Exception,
        error: 'Execution hit exception branch',
        retryDetail: [createNode({ id: 'attempt-1', retry_index: 1, expand: false })],
      }),
    ])

    const statuses = screen.getByRole('status')
    const iterTrigger = screen.getByRole('button', { name: 'Iterations 1' })
    const loopTrigger = screen.getByRole('button', { name: 'Loops 1' })
    const retryTrigger = screen.getByRole('button', { name: 'Retries 1' })

    await expect.element(statuses.nth(0)).toHaveTextContent('Stopped')
    await expect.element(statuses.nth(1)).toBeVisible()
    await expect.element(statuses.nth(2)).toMatchTextContent(/Execution hit exception branch/)
    await expect.element(iterTrigger).toBeVisible()
    await expect.element(loopTrigger).toBeVisible()
    await expect.element(retryTrigger).toBeVisible()

    expectAbove(statuses.nth(0).element(), iterTrigger.element())
    expectAbove(statuses.nth(1).element(), loopTrigger.element())
    expectAbove(statuses.nth(2).element(), retryTrigger.element())
  })
})
