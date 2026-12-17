import type { AgentLogItem, NodeTracing } from '@/types/workflow'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import common from '@/i18n/locales/en-US/common.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import tools from '@/i18n/locales/en-US/tools.json'
import workflowDebug from '@/i18n/locales/en-US/workflow-debug.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import TracingPanel from '../../tracing-panel'

vi.unmock('react-i18next')

const toolCall = (
  message_id: string,
  status: string,
  data: Record<string, unknown> = {},
  overrides: Partial<AgentLogItem> = {},
): AgentLogItem => ({
  message_id,
  label: 'DuckDuckGo Search',
  status,
  error: null,
  data: { tool_input: '{"query":"rag"}', tool_output: '{"total_count":6}', ...data },
  metadata: { agent_node_version: '2', kind: 'tool', elapsed_time: 0.912 },
  ...overrides,
})

const limit = (used: number, extra: Record<string, unknown> = {}) => ({
  tool_identity: 'duckduckgo',
  limit: 3,
  used,
  execution_status: 'executed',
  ...extra,
})

const agentNode = (
  agentLog: NonNullable<NodeTracing['execution_metadata']>['agent_log'],
  overrides: Partial<NodeTracing> = {},
) =>
  createNodeTracing({
    id: 'agent-exec',
    node_id: 'agent',
    node_type: BlockEnum.Agent,
    title: 'Research Agent',
    expand: true,
    execution_metadata: { total_tokens: 0, total_price: 0, currency: 'USD', agent_log: agentLog },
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
    resources: { 'en-US': { agentV2, common, runLog, tools, workflow, workflowDebug } },
  })
  const Panel = ({ nodes }: { nodes: NodeTracing[] }) => (
    <I18nextProvider i18n={i18n}>
      <Providers>
        <div style={{ width: 400 }}>
          <TracingPanel list={nodes} />
        </div>
      </Providers>
    </I18nextProvider>
  )
  const screen = await render(<Panel nodes={list} />)
  return { screen, rerender: (nodes: NodeTracing[]) => screen.rerender(<Panel nodes={nodes} />) }
}

it('opens saved tool calls from the agent node and returns to the trace', async () => {
  const { screen } = await setup([
    agentNode({
      agent_backend: {},
      action_logs: [
        toolCall('run:1', 'succeeded', { call_limit: limit(1) }),
        toolCall('run:2', 'failed', {}, { error: 'ToolInvokeError: timed out' }),
        toolCall('run:3', 'not_executed', {
          call_limit: limit(3, { execution_status: 'not_executed', reason: 'call_limit_reached' }),
        }),
      ],
    }),
  ])

  const trigger = screen.getByRole('button', { name: /Tool Calls\s*3\s*1 not executed/ })
  await trigger.click()

  await expect.element(screen.getByRole('heading', { name: 'Research Agent' })).toBeVisible()
  const calls = screen.getByRole('button', { name: /DuckDuckGo Search/ })
  await expect.element(calls.nth(0)).toHaveAccessibleName(/0\.912 s\s*Success/)
  await expect.element(calls.nth(1)).toHaveAccessibleName(/Failed/)
  await expect.element(calls.nth(2)).toHaveAccessibleName(/Not executed\s*3 of 3 calls used/)

  await calls.nth(0).click()
  await expect.element(screen.getByText('Request', { exact: true }).first()).toBeVisible()
  await expect.element(screen.getByText('Response', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('1 of 3 calls used in this run')).toBeVisible()

  await calls.nth(1).click()
  await expect.element(screen.getByRole('status')).toHaveTextContent('ToolInvokeError: timed out')
  await expect.element(screen.getByText('Response', { exact: true })).toBeVisible()
  expect(screen.getByText('Response', { exact: true }).elements()).toHaveLength(1)

  await calls.nth(2).click()
  await expect
    .element(screen.getByText('Call limit reached (3 per run). This request was not executed.'))
    .toBeVisible()

  await screen.getByRole('button', { name: 'TRACING' }).click()
  await expect.element(trigger).toBeVisible()
})

it('explains duplicate, cancelled and unsaved calls', async () => {
  const { screen } = await setup([
    agentNode({
      action_logs: [
        toolCall('run:1', 'not_executed', {
          call_limit: limit(1, { execution_status: 'not_executed', reason: 'duplicate_tool_call' }),
        }),
        toolCall('run:2', 'cancelled', {
          call_limit: limit(3, { execution_status: 'unconfirmed' }),
        }),
        toolCall('run:3', 'succeeded', { tool_output: '', tool_output_truncated: true }),
      ],
      action_logs_truncated: true,
    }),
  ])
  await screen.getByRole('button', { name: /Tool Calls/ }).click()
  const calls = screen.getByRole('button', { name: /DuckDuckGo Search/ })

  await calls.nth(0).click()
  await expect
    .element(screen.getByText('Duplicate tool call. This request was not executed.'))
    .toBeVisible()
  await expect.element(calls.nth(1)).toHaveAccessibleName(/Stop unconfirmed/)
  await calls.nth(1).click()
  await expect
    .element(
      screen.getByText(
        'Tool call was cancelled before its result returned. 3 of 3 calls used in this run.',
      ),
    )
    .toBeVisible()
  await calls.nth(2).click()
  await expect.element(screen.getByText('Too large to save.')).toBeVisible()
  await expect
    .element(screen.getByText('Only part of the tool call history was saved.'))
    .toBeVisible()
})

it('updates the open list while the agent is running', async () => {
  const running = agentNode([toolCall('run:1', 'running')], { status: NodeRunningStatus.Running })
  const { screen, rerender } = await setup([running])
  // Live V2 tool snapshots must not also open the legacy Agent strategy log.
  expect(screen.getByRole('button', { name: /DETAIL/ }).elements()).toHaveLength(0)
  await screen.getByRole('button', { name: /Tool Calls\s*1/ }).click()
  await expect
    .element(screen.getByRole('button', { name: /DuckDuckGo Search/ }))
    .toHaveAccessibleName(/Running/)

  await rerender([
    agentNode([toolCall('run:1', 'succeeded'), toolCall('run:2', 'running')], {
      status: NodeRunningStatus.Running,
    }),
  ])
  const calls = screen.getByRole('button', { name: /DuckDuckGo Search/ })
  await expect.element(calls.nth(1)).toBeVisible()
  await expect.element(calls.nth(0)).toHaveAccessibleName(/Success/)

  // The finished node replaces the live array with the saved history.
  await rerender([
    agentNode(
      { action_logs: [toolCall('run:1', 'succeeded'), toolCall('run:2', 'succeeded')] },
      { status: NodeRunningStatus.Succeeded },
    ),
  ])
  await expect.element(calls.nth(1)).toHaveAccessibleName(/Success/)
})

it('stops showing a call as running once its node has stopped', async () => {
  const { screen } = await setup([
    agentNode([toolCall('run:1', 'running')], { status: NodeRunningStatus.Stopped }),
  ])
  await screen.getByRole('button', { name: /Tool Calls\s*1/ }).click()
  await expect
    .element(screen.getByRole('button', { name: /DuckDuckGo Search/ }))
    .toHaveAccessibleName(/Stop unconfirmed/)
})

it('keeps the entry when no saved call fit the history budget', async () => {
  const { screen } = await setup([agentNode({ action_logs_truncated: true })])
  await screen.getByRole('button', { name: /Tool Calls\s*0/ }).click()
  await expect
    .element(screen.getByText('Only part of the tool call history was saved.'))
    .toBeVisible()
})

it('keeps the legacy action log entry for Agent V1 runs', async () => {
  const { screen } = await setup([
    agentNode([{ message_id: 'm1', label: 'Planner', status: 'succeeded', data: {} }]),
  ])
  await expect.element(screen.getByRole('button', { name: /DETAIL/ })).toBeVisible()
  expect(screen.getByRole('button', { name: /Tool Calls/ }).elements()).toHaveLength(0)
})

it('shows no entry for Agent V2 runs saved before tool history existed', async () => {
  const { screen } = await setup([agentNode({ agent_backend: {} })])
  await expect.element(screen.getByText('Research Agent')).toBeVisible()
  expect(screen.getByRole('button', { name: /Tool Calls/ }).elements()).toHaveLength(0)
})
