import type {
  CallLogSummary,
  WorkflowRunNodeExecutionResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { PropsWithChildren } from 'react'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import {
  createStoresFromOptions,
  createWorkflowWrapper,
} from '@/app/components/workflow/__tests__/workflow-test-providers'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import runLog from '@/i18n/locales/en-US/run-log.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { TEST_APP_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import LastRun from '../index'

vi.unmock('react-i18next')

const nodeId = 'agent-node'
const executionId = '019a0000-0000-7000-8000-000000000002'
const execution: WorkflowRunNodeExecutionResponse = {
  id: executionId,
  node_id: nodeId,
  node_type: 'agent',
  status: 'succeeded',
  process_data: { workflow_agent_binding_id: 'native-binding' },
  extras: {},
}
const call: CallLogSummary = {
  call_id: '019a0000-0000-7000-8000-000000000003',
  target_id: '019a0000-0000-7000-8000-000000000004',
  target_kind: 'temporary',
  task_name: 'Inventory check',
  created_at: '2026-12-14T02:00:00Z',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded', terminal_at: '2026-12-14T02:00:01Z' },
  reply_state: 'received',
}

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflows: {
          draft: {
            nodes: {
              byNodeId: {
                lastRun: {
                  get: () => execution,
                  byNodeExecutionId: {
                    agentCalls: {
                      get: ({ query }) =>
                        query?.call_id
                          ? { detail: { ...call, output: { text: 'Stock confirmed.' } } }
                          : { page: { items: [call] } },
                    },
                  },
                },
              },
            },
          },
        },
        traceRuns: {
          bySourceKind: {
            bySourceId: {
              get: () => ({ source_kind: 'node', source_id: executionId, status: 'not_collected' }),
            },
          },
        },
      },
    },
  },
})

it('shows the test run’s subagent calls below its status and clears them when a new run starts', async () => {
  const Providers = createWorkflowWrapper(createStoresFromOptions({}), undefined, undefined, {
    kind: 'app',
    appId: TEST_APP_ID,
    mode: 'workflow',
  })
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { agentRoster, agentV2, appLog, common, runLog, workflow } },
  })

  function Wrapper({ children }: PropsWithChildren) {
    return (
      <I18nextProvider i18n={i18n}>
        <Providers>{children}</Providers>
      </I18nextProvider>
    )
  }

  const props = {
    nodeId,
    canSingleRun: true,
    updateNodeRunningStatus: vi.fn(),
    onSingleRunClicked: vi.fn(),
  }
  const screen = await render(<LastRun {...props} isRunAfterSingleRun={false} />, {
    wrapper: Wrapper,
  })

  const status = screen.getByRole('status')
  const disclosure = screen.getByRole('button', { name: /Subagent calls\s*1/i })
  await expect.element(status).toMatchTextContent('Success')
  await expect.element(disclosure).toBeVisible()
  expect(disclosure.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    status.element().getBoundingClientRect().bottom,
  )

  await disclosure.click()
  await screen.getByRole('button', { name: /Temporary agent: Inventory check/ }).click()
  await expect
    .element(screen.getByRole('code').filter({ hasText: /Stock\s+confirmed/ }))
    .toBeVisible()

  const getCalls =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
      .get
  const params = { app_id: TEST_APP_ID, node_id: nodeId, node_execution_id: executionId }
  expect(getCalls).toHaveBeenCalledWith({
    params,
    query: expect.objectContaining({ historical: false, limit: 100 }),
  })
  expect(getCalls).toHaveBeenCalledWith({
    params,
    query: expect.objectContaining({ call_id: call.call_id }),
  })

  await screen.rerender(
    <LastRun {...props} isRunAfterSingleRun runningStatus={NodeRunningStatus.Running} />,
  )
  await expect.element(status).toMatchTextContent('Running')
  await expect.element(disclosure).not.toBeInTheDocument()
})
