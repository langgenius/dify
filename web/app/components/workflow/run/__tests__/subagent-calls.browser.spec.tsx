import type {
  CallLogSummary,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps, PropsWithChildren } from 'react'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import difyBuilder from '@/i18n/locales/en-US/dify-builder.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import share from '@/i18n/locales/en-US/share.json'
import workflowLogic from '@/i18n/locales/en-US/workflow-logic.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import TracingPanel from '../tracing-panel'

vi.unmock('react-i18next')

const workflowRunId = '019a0000-0000-7000-8000-000000000002'
const nodeExecutionId = '019a0000-0000-7000-8000-000000000003'
const graphAttemptId = '019a0000-0000-7000-8000-000000000004'
const otherExecutionId = '019a0000-0000-7000-8000-000000000005'
const runParams = { app_id: TEST_APP_ID, workflow_run_id: workflowRunId }
const callParams = { ...runParams, node_execution_id: nodeExecutionId }
const analyst = createAgentFixture({
  id: '019a0000-0000-7000-8000-000000000007',
  name: 'Schedule analyst',
  icon: '🗓️',
  icon_type: 'emoji',
})
const successfulCall: ConsoleCallLogDetail = {
  call_id: '019a0000-0000-7000-8000-000000000006',
  target_id: analyst.id,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:00Z',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded', terminal_at: '2026-12-14T02:00:01Z' },
  reply_state: 'received',
  input: { task: 'Check the available supply.' },
  output: { text: 'There are 120 units available.' },
  target_execution: {
    agent_id: analyst.id,
    conversation_id: '019a0000-0000-7000-8000-000000000010',
    execution_id: '019a0000-0000-7000-8000-000000000011',
    message_id: '019a0000-0000-7000-8000-000000000006',
    status: 'succeeded',
  },
}
const failedCall: ConsoleCallLogDetail = {
  call_id: '019a0000-0000-7000-8000-000000000008',
  target_id: analyst.id,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:02Z',
  status: 'failed',
  status_details: { lifecycle_status: 'failed', terminal_at: '2026-12-14T02:00:04Z' },
  reply_state: 'received',
  input: 'Check which suppliers can ship before Friday.',
  output: 'The first supplier can ship on Thursday.',
  previous_call_id: successfulCall.call_id,
  previous_location: {
    surface: 'workflow',
    ...callParams,
    call_id: successfulCall.call_id,
  },
}
const retainedPreviewCall: ConsoleCallLogDetail = {
  ...successfulCall,
  status_details: { lifecycle_status: 'succeeded', terminal_at: '2026-12-14T02:00:03Z' },
  input: { task: 'Find the current stock.' },
  output: { text: 'Stock confirmed: 120 units.' },
}

const fake = setupFakeApi({
  console: {
    agent: { byAgentId: { get: () => analyst } },
    apps: {
      byAppId: {
        workflows: {
          draft: {
            nodes: {
              byNodeId: {
                lastRun: {
                  byNodeExecutionId: {
                    agentCalls: {
                      get: ({ query }) =>
                        query?.call_id
                          ? { detail: retainedPreviewCall }
                          : { page: { items: [retainedPreviewCall] } },
                    },
                  },
                },
              },
            },
          },
        },
        workflowAppLogs: {
          byWorkflowRunId: {
            agentCallNodeExecutions: {
              get: () => ({
                data: [
                  { node_execution_id: nodeExecutionId, node_id: 'agent-node', title: 'Agent' },
                ],
              }),
            },
            nodeExecutions: {
              byNodeExecutionId: {
                agentCalls: {
                  get: ({ query }) => {
                    if (query?.call_id === failedCall.call_id) return { detail: failedCall }
                    if (query?.call_id === successfulCall.call_id) return { detail: successfulCall }
                    return {
                      page: { items: [successfulCall, failedCall] satisfies CallLogSummary[] },
                    }
                  },
                },
              },
            },
          },
        },
      },
    },
  },
})

async function renderTracing(props: ComponentProps<typeof TracingPanel>) {
  await page.viewport(1000, 800)
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: {
      'en-US': {
        agentRoster,
        agentV2,
        appLog,
        common,
        difyBuilder,
        runLog,
        share,
        workflow,
        workflowLogic,
      },
    },
  })

  function Wrapper({ children }: PropsWithChildren) {
    return (
      <I18nextProvider i18n={i18n}>
        <Providers>{children}</Providers>
      </I18nextProvider>
    )
  }

  return await render(<TracingPanel {...props} />, { wrapper: Wrapper })
}

it('opens a failed subagent call for the exact recorded Agent node execution', async () => {
  const screen = await renderTracing({
    workflowLogRun: { appId: TEST_APP_ID, workflowRunId },
    list: [
      createNodeTracing({
        id: otherExecutionId,
        node_execution_id: nodeExecutionId,
        node_id: 'other-agent-node',
        node_type: BlockEnum.Agent,
        title: 'Other agent',
        status: NodeRunningStatus.Succeeded,
      }),
      createNodeTracing({
        id: nodeExecutionId,
        node_execution_id: graphAttemptId,
        node_id: 'agent-node',
        node_type: BlockEnum.Agent,
        title: 'Research agent',
        status: NodeRunningStatus.Succeeded,
      }),
    ],
  })

  const log = fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId
  const calls = log.nodeExecutions.byNodeExecutionId.agentCalls.get
  await expect
    .poll(() => log.agentCallNodeExecutions.get)
    .toHaveBeenCalledExactlyOnceWith({
      params: runParams,
    })

  const otherNode = screen.getByRole('button', { name: /Other agent/i })
  await otherNode.click()
  await expect.element(otherNode).toHaveAttribute('aria-expanded', 'true')
  expect(calls).not.toHaveBeenCalled()

  await screen.getByRole('button', { name: /Research agent/i }).click()
  const disclosure = screen.getByRole('button', { name: /Subagent calls\s*2/i })
  await expect.element(disclosure).toHaveAttribute('aria-expanded', 'false')
  expect(calls).toHaveBeenCalledExactlyOnceWith({
    params: callParams,
    query: expect.objectContaining({ historical: false, limit: 100 }),
  })

  await disclosure.click()
  const successful = screen.getByRole('button', { name: /Schedule analyst.*Success/i })
  await expect.element(successful).toBeVisible()
  const failed = screen.getByRole('button', { name: /Schedule analyst.*Failed/i })
  await expect.element(failed).toHaveAttribute('aria-expanded', 'false')
  expect(calls).toHaveBeenCalledTimes(1)

  await failed.click()
  await expect.element(screen.getByRole('status')).toHaveTextContent('Failed')
  const editors = screen.getByRole('code')
  await expect
    .element(editors.nth(0))
    .toMatchTextContent(/Check\s+which\s+suppliers\s+can\s+ship\s+before\s+Friday/)
  await expect
    .element(editors.nth(1))
    .toMatchTextContent(/The\s+first\s+supplier\s+can\s+ship\s+on\s+Thursday/)
  expect(calls).toHaveBeenNthCalledWith(2, {
    params: callParams,
    query: expect.objectContaining({ call_id: failedCall.call_id }),
  })

  await screen.getByRole('button', { name: successfulCall.call_id }).click()
  await expect.element(successful).toHaveFocus()
  await expect.element(successful).toHaveAttribute('aria-expanded', 'true')
  await expect.element(failed).toHaveAttribute('aria-expanded', 'false')
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .toHaveAttribute('href', `/agents/${analyst.id}/logs`)
  expect(calls).toHaveBeenNthCalledWith(3, {
    params: callParams,
    query: expect.objectContaining({ call_id: successfulCall.call_id }),
  })
})

it('updates a subagent call in place during editor preview and enriches it after the node finishes', async () => {
  const streamedCall: ConsoleCallLogDetail = {
    call_id: successfulCall.call_id,
    target_id: analyst.id,
    target_kind: 'dify',
    created_at: '2026-12-14T02:00:00Z',
    status: 'running',
    status_details: { lifecycle_status: 'running' },
    reply_state: 'pending',
    input: retainedPreviewCall.input,
  }
  const draftAgent = createNodeTracing({
    id: graphAttemptId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
    status: NodeRunningStatus.Running,
  })
  const preview = { workflowDraftAppId: TEST_APP_ID }
  const draftCalls =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
      .get
  const screen = await renderTracing({
    ...preview,
    list: [{ ...draftAgent, subagentCalls: [streamedCall] }],
  })

  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  const running = screen.getByRole('button', { name: /Schedule analyst.*Running/i })
  await running.click()
  await expect.element(running).toHaveAttribute('aria-expanded', 'true')
  await expect.element(screen.getByRole('code')).toMatchTextContent(/Find\s+the\s+current\s+stock/)
  const publishedRun = fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId
  expect(publishedRun.agentCallNodeExecutions.get).not.toHaveBeenCalled()
  expect(publishedRun.nodeExecutions.byNodeExecutionId.agentCalls.get).not.toHaveBeenCalled()
  expect(draftCalls).not.toHaveBeenCalled()

  const streamedResult: ConsoleCallLogDetail = {
    ...streamedCall,
    status: 'succeeded',
    status_details: retainedPreviewCall.status_details,
    reply_state: 'received',
    output: retainedPreviewCall.output,
  }
  await screen.rerender(
    <TracingPanel {...preview} list={[{ ...draftAgent, subagentCalls: [streamedResult] }]} />,
  )
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Success/i }))
    .toHaveAttribute('aria-expanded', 'true')
  await expect
    .element(screen.getByRole('code').nth(1))
    .toMatchTextContent(/Stock\s+confirmed:\s+120\s+units/)
  expect(draftCalls).not.toHaveBeenCalled()

  await screen.rerender(
    <TracingPanel
      {...preview}
      list={[
        {
          ...draftAgent,
          status: NodeRunningStatus.Succeeded,
          subagentCalls: [streamedResult],
        },
      ]}
    />,
  )
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .toHaveAttribute('href', `/agents/${analyst.id}/logs`)
  const draftParams = {
    app_id: TEST_APP_ID,
    node_id: draftAgent.node_id,
    node_execution_id: draftAgent.id,
  }
  expect(draftCalls).toHaveBeenCalledWith({
    params: draftParams,
    query: expect.objectContaining({ historical: false, limit: 100 }),
  })
  expect(draftCalls).toHaveBeenCalledWith({
    params: draftParams,
    query: expect.objectContaining({ call_id: streamedResult.call_id }),
  })
})
