import type { ComponentProps, ReactNode } from 'react'
import type { NodeTracing } from '@/types/workflow'
import copy from 'copy-to-clipboard'
import { render } from 'vitest-browser-react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import {
  createStoresFromOptions,
  createWorkflowWrapper,
} from '@/app/components/workflow/__tests__/workflow-test-providers'
import LastRun from '@/app/components/workflow/nodes/_base/components/workflow-panel/last-run'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { BlockEnum, NodeRunningStatus } from '../../types'
import { AgentInputTruncationContext } from '../agent-input-truncation-context'
import TracingPanel from '../tracing-panel'

vi.mock('copy-to-clipboard', () => ({ default: vi.fn() }))
// boundary: Keep the test's chrome translations stubbed and render the real Agent warning copy.
vi.mock('react-i18next', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-i18next')>()
  const { createInstance } = await import('i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: workflowAgent } = await import('@/i18n/locales/en-US/workflow-agent.json')
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { workflowAgent } },
    interpolation: { escapeValue: false },
  })
  return {
    ...actual,
    ...createReactI18nextMock(),
    Trans: (props: ComponentProps<typeof actual.Trans>) => <actual.Trans {...props} i18n={i18n} />,
  }
})

const recordedWarning =
  'Previously named Start.subject has 4,501 characters, exceeding the 4,000-character limit per variable. The Agent received only the first 3,999.'
const canvasWarning =
  'Draft Start.subject has 4,501 characters, exceeding the 4,000-character limit per variable. The Agent received only the first 3,999.'
const selectorWarning =
  'removed.item.body has 4,001 characters, exceeding the 4,000-character limit per variable. The Agent received only the first 4,000.'

const inputs = { subject: 'Original input appears here' }
const resolveCanvasTitle = (id: string) => (id === 'start' ? 'Draft Start' : undefined)
const upstream = createNodeTracing({
  node_id: 'start',
  title: 'Previously named Start',
  status: NodeRunningStatus.Succeeded,
})
const agentExecution = (overrides: Partial<NodeTracing> = {}) =>
  createNodeTracing({
    node_id: 'agent',
    title: 'Native Agent',
    index: 1,
    status: NodeRunningStatus.Failed,
    error: 'Agent request failed',
    node_type: BlockEnum.Agent,
    inputs,
    inputs_truncated: true,
    execution_metadata: {
      agent_log: {
        input_text_truncations: [
          {
            selector: ['start', 'subject'],
            original_characters: 4501,
            limit: 4000,
            sent_characters: 3999,
          },
          {
            selector: ['removed', 'item', 'body'],
            original_characters: 4001,
            limit: 4000,
            sent_characters: 4000,
          },
          {
            selector: ['invalid', 'text'],
            original_characters: '4500',
            limit: 4000,
            sent_characters: 4000,
          },
        ],
      },
    },
    ...overrides,
  })

function setup() {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(guardUnexpectedFetch())
  onTestFinished(() => queryClient.clear())
  return (content: ReactNode) => <Providers>{content}</Providers>
}

// spec: agent-v2-workflow-execution/last-run-shows-truncated-task-input
it.each([true, false])(
  'keeps the Agent warning while Last Run history is stale (inputs_truncated: %s)',
  async (inputsTruncated) => {
    const fake = installFakeApi({
      console: {
        apps: {
          byAppId: {
            workflows: {
              draft: {
                nodes: {
                  byNodeId: {
                    lastRun: {
                      get: () => ({
                        id: 'earlier-run',
                        node_id: 'agent',
                        node_type: BlockEnum.Agent,
                        status: NodeRunningStatus.Succeeded,
                        created_at: 10,
                        inputs: { subject: 'Previous input' },
                      }),
                    },
                  },
                },
              },
            },
          },
        },
      },
    })
    onTestFinished(fake)
    const Wrapper = createWorkflowWrapper(createStoresFromOptions({}), undefined, undefined, {
      kind: 'app',
      appId: TEST_APP_ID,
      mode: 'workflow',
    })
    const screen = await render(
      <Wrapper>
        <AgentInputTruncationContext value={resolveCanvasTitle}>
          <LastRun
            nodeId="agent"
            canSingleRun
            isNativeAgent
            isRunAfterSingleRun
            runningStatus={NodeRunningStatus.Failed}
            singleRunResult={agentExecution({ created_at: 20, inputs_truncated: inputsTruncated })}
            updateNodeRunningStatus={vi.fn()}
            onSingleRunClicked={vi.fn()}
          />
        </AgentInputTruncationContext>
      </Wrapper>,
    )

    await vi.waitFor(() =>
      expect(
        fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get,
      ).toHaveBeenCalled(),
    )
    await expect.element(screen.getByText(canvasWarning)).toBeVisible()
    await expect.element(screen.getByText(selectorWarning)).toBeVisible()
    await expect.element(screen.getByText(/invalid\.text/)).not.toBeInTheDocument()
    await expect.element(screen.getByRole('textbox', { name: 'Editor content' })).toBeVisible()
    const largeDataNotice = screen.getByText(
      'workflowDebug.debug.variableInspect.largeDataNoExport',
    )
    if (inputsTruncated) await expect.element(largeDataNotice).toBeVisible()
    else await expect.element(largeDataNotice).not.toBeInTheDocument()
    await screen.getByRole('button', { name: 'common.operation.copy' }).click()
    expect(JSON.parse(vi.mocked(copy).mock.calls[0]![0])).toEqual(inputs)
  },
)

// spec: agent-v2-workflow-execution/tracing-shows-truncated-task-input
it('uses recorded node titles as truncations arrive in a Builder trace', async () => {
  const withProviders = setup()
  const view = (execution: NodeTracing) =>
    withProviders(
      <AgentInputTruncationContext value={resolveCanvasTitle}>
        <TracingPanel list={[upstream, execution]} />
      </AgentInputTruncationContext>,
    )
  const screen = await render(
    view(
      agentExecution({
        status: NodeRunningStatus.Running,
        execution_metadata: undefined,
      }),
    ),
  )

  await screen.getByRole('button', { name: /Native Agent/ }).click()
  await expect.element(screen.getByRole('textbox', { name: 'Editor content' })).toBeVisible()
  await expect.element(screen.getByText(/character limit per variable/)).not.toBeInTheDocument()

  await screen.rerender(view(agentExecution()))
  await expect.element(screen.getByText(recordedWarning)).toBeVisible()
  await expect.element(screen.getByText(selectorWarning)).toBeVisible()
  await expect.element(screen.getByText(canvasWarning)).not.toBeInTheDocument()
})

it('leaves shared node tracing usable without a Builder scope', async () => {
  const withProviders = setup()
  const screen = await render(withProviders(<TracingPanel list={[upstream, agentExecution()]} />))

  await screen.getByRole('button', { name: /Native Agent/ }).click()
  await expect.element(screen.getByRole('textbox', { name: 'Editor content' })).toBeVisible()
  await expect.element(screen.getByText(/character limit per variable/)).not.toBeInTheDocument()
})
