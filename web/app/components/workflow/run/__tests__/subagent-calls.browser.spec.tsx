import type {
  CallLogSummary,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps, PropsWithChildren, ReactNode } from 'react'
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
import agentV2Ja from '@/i18n/locales/ja-JP/agent-v-2.json'
import agentV2Zh from '@/i18n/locales/zh-Hans/agent-v-2.json'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { normalizeId } from '../../hooks/preview-call-status'
import { SubagentCallDetail } from '../subagent-calls/call-detail'
import { SubagentCallsSection } from '../subagent-calls/section'
import { updateDraftCallCache } from '../subagent-calls/use-call-logs'
import TracingPanel from '../tracing-panel'
import {
  analyst,
  callParams,
  chartFileId,
  comparisonFileId,
  draftFileId,
  failedCall,
  graphAttemptId,
  inventory,
  inventoryCall,
  inventoryFileId,
  nodeExecutionId,
  otherExecutionId,
  retainedPreviewCall,
  runParams,
  successfulCall,
  timeoutMessage,
  workflowRunId,
} from './subagent-calls.fixtures'

vi.unmock('react-i18next')

const downloadBlob = vi.hoisted(() => vi.fn<typeof import('@/utils/download').downloadBlob>())
// boundary: the shared download helper owns native browser download delivery.
vi.mock('@/utils/download', () => ({ downloadBlob }))

const fileEndpoint = (contents: string) => ({
  files: {
    byFileId: { get: () => new Blob([contents], { type: 'application/octet-stream' }) },
  },
})

async function expectDownload(fileName: string, contents: string) {
  await page.getByRole('button', { name: `Download ${fileName}` }).click()
  await expect
    .poll(() => downloadBlob)
    .toHaveBeenCalledExactlyOnceWith({
      data: expect.any(Blob),
      fileName,
    })
  expect(await downloadBlob.mock.calls[0]![0].data.text()).toBe(contents)
}

const fake = setupFakeApi({
  console: {
    agent: {
      byAgentId: {
        get: ({ params }) => (params.agent_id === inventory.id ? inventory : analyst),
        logs: {
          agentCalls: {
            bySourceCallId: {
              children: { byCallId: fileEndpoint('Warehouse A,120') },
              get: ({ params, query }) => {
                if (params.source_call_id === inventoryCall.call_id) return { page: { items: [] } }
                return query?.call_id
                  ? { detail: inventoryCall }
                  : { page: { items: [inventoryCall] } }
              },
            },
          },
        },
      },
    },
    apps: {
      byAppId: {
        workflows: {
          draft: {
            nodes: {
              byNodeId: {
                lastRun: {
                  byNodeExecutionId: {
                    agentCalls: {
                      byCallId: fileEndpoint('Stock,120'),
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
            agentCalls: { byCallId: fileEndpoint('Supplier A,Thursday') },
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

function renderTracing(props: ComponentProps<typeof TracingPanel>, language = 'en-US') {
  return renderWithProviders(<TracingPanel {...props} />, language)
}

async function renderWithProviders(ui: ReactNode, language = 'en-US') {
  await page.viewport(1000, 800)
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: language,
    fallbackLng: 'en-US',
    keySeparator: false,
    resources: {
      'ja-JP': { agentV2: agentV2Ja },
      'zh-Hans': { agentV2: agentV2Zh },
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

  return Object.assign(await render(ui, { wrapper: Wrapper }), { queryClient })
}

// spec: agent-v2-conversation-runtime/show-only-the-selected-call-failure
// spec: agent-v2-conversation-runtime/keep-partial-results-visible-on-failure
// spec: agent-v2-conversation-runtime/read-grouped-file-deliveries
// spec: agent-v2-conversation-runtime/check-each-output-file-for-the-current-viewer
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
  await expect.element(disclosure).toBeVisible()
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
  const error = screen.getByRole('status')
  await expect.element(error).toHaveTextContent(timeoutMessage)
  const input = screen.getByText('Input', { exact: true })
  await expect.element(input).toBeVisible()
  expect(error.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
    input.element().getBoundingClientRect().top,
  )
  expect(fake.console.agent.byAgentId.logs.agentCalls.bySourceCallId.get).not.toHaveBeenCalled()
  const editors = screen.getByRole('code')
  await expect
    .element(editors.nth(0))
    .toMatchTextContent(/Check\s+which\s+suppliers\s+can\s+ship\s+before\s+Friday/)
  await expect
    .element(editors.nth(1))
    .toMatchTextContent(/The\s+first\s+supplier\s+can\s+ship\s+on\s+Thursday/)
  await screen.getByRole('button', { name: 'comparison.csv', exact: true }).click()
  await expect.element(screen.getByText('comparison', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('File', { exact: true })).toBeVisible()
  await expectDownload('comparison.csv', 'Supplier A,Thursday')
  expect(log.agentCalls.byCallId.files.byFileId.get).toHaveBeenCalledExactlyOnceWith({
    params: { ...runParams, call_id: failedCall.call_id, file_id: comparisonFileId },
  })
  const image = Uint8Array.from(
    atob(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
    ),
    (byte) => byte.charCodeAt(0),
  )
  log.agentCalls.byCallId.files.byFileId.get.mockImplementationOnce(
    () => new Blob([image], { type: 'application/octet-stream' }),
  )
  await screen.getByRole('button', { name: 'View chart.png' }).click()
  const preview = page.getByRole('dialog', { name: 'chart.png' })
  await expect.element(preview).toBeVisible()
  await expect
    .poll(() => (preview.getByRole('img').element() as HTMLImageElement).naturalWidth)
    .toBe(1)
  expect(log.agentCalls.byCallId.files.byFileId.get).toHaveBeenLastCalledWith({
    params: { ...runParams, call_id: failedCall.call_id, file_id: chartFileId },
  })
  await preview.getByRole('button', { name: 'Close' }).click()
  await expect.element(screen.getByText('evidence', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('array[file]', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('quote.txt', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('Permission denied')).toBeVisible()
  await expect.element(screen.getByText('terms.txt', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('File deleted')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /Download (quote|terms)\.txt/ }))
    .not.toBeInTheDocument()
  expect(calls).toHaveBeenNthCalledWith(2, {
    params: callParams,
    query: expect.objectContaining({ call_id: failedCall.call_id }),
  })

  await expect.element(screen.getByText('Continues from')).not.toBeInTheDocument()

  await successful.click()
  await expect.element(successful).toHaveAttribute('aria-expanded', 'true')
  await expect.element(failed).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByText(timeoutMessage)).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .toHaveAttribute(
      'href',
      `/agents/${analyst.id}/logs?conversation_id=${successfulCall.target_execution!.conversation_id}&message_id=${successfulCall.target_execution!.message_id}`,
    )
  expect(calls).toHaveBeenNthCalledWith(3, {
    params: callParams,
    query: expect.objectContaining({ call_id: successfulCall.call_id }),
  })
  await successful.click()
  calls.mockImplementationOnce(() => {
    throw apiError({ status: 403, message: 'Access revoked' })
  })
  await successful.click()
  await expect.element(screen.getByText('Failed to load logs')).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .not.toBeInTheDocument()
})

function renderPublishedAgent(language = 'en-US') {
  return renderTracing(
    {
      workflowLogRun: { appId: TEST_APP_ID, workflowRunId },
      list: [
        createNodeTracing({
          id: nodeExecutionId,
          node_id: 'agent-node',
          node_type: BlockEnum.Agent,
          title: 'Research agent',
          status: NodeRunningStatus.Succeeded,
        }),
      ],
    },
    language,
  )
}

it.each([
  ['zh-Hans', '子 Agent 调用'],
  ['ja-JP', 'サブエージェント呼び出し'],
])('keeps the localized call label casing at both levels in %s', async (language, label) => {
  const screen = await renderPublishedAgent(language)
  await screen.getByRole('button', { name: /Research agent/i }).click()
  const entry = screen.getByRole('button', { name: new RegExp(label, 'i') })
  await expect.element(entry).toBeVisible()
  expect(getComputedStyle(entry.element()).textTransform).toBe('none')
  await entry.click()
  await screen
    .getByRole('button', { name: /Schedule analyst/i })
    .first()
    .click()
  await expect.element(entry).toBeVisible()
  expect(getComputedStyle(entry.element()).textTransform).toBe('none')
  expect((entry.element() as HTMLElement).textContent).toContain(label)
})

it('opens nested calls under their own source execution and hides empty child lists', async () => {
  const screen = await renderPublishedAgent()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await page.viewport(520, 840)
  const rootEntry = screen.getByRole('button', { name: /Subagent calls\s*2/i })
  await rootEntry.click()
  await expect.element(screen.getByRole('heading', { name: 'Research agent' })).toHaveFocus()
  await expect
    .element(screen.getByRole('button', { name: /Research agent/i }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()

  const nested = screen.getByRole('button', { name: /Subagent calls\s*1/i })
  const messages = screen.getByRole('button', { name: /Messages\s*1/i })
  const metadata = screen.getByRole('button', { name: /Metadata/i })
  await expect.element(nested).toBeVisible()
  await expect.element(messages).toBeVisible()
  await expect.element(metadata).toBeVisible()
  const input = screen.getByText('Input', { exact: true })
  await expect.element(input).toBeVisible()
  expect(nested.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
    input.element().getBoundingClientRect().top,
  )

  const calls = fake.console.agent.byAgentId.logs.agentCalls.bySourceCallId.get
  const params = { agent_id: analyst.id, source_call_id: successfulCall.call_id }
  const query = expect.objectContaining({ historical: false, limit: 100 })
  expect(calls).toHaveBeenCalledExactlyOnceWith({ params, query })
  await messages.click()
  await nested.click()
  await expect.element(screen.getByRole('heading', { name: 'Schedule analyst' })).toHaveFocus()
  await expect.element(messages).not.toBeInTheDocument()
  await screen.getByRole('button', { name: /Inventory checker/i }).click()
  await expect.element(screen.getByRole('status')).toHaveTextContent('Failed')
  await expect
    .element(screen.getByRole('code').filter({ hasText: /Warehouse\s+A\s+has\s+120/ }))
    .toBeVisible()
  expect(calls).toHaveBeenCalledWith({
    params,
    query: expect.objectContaining({ call_id: inventoryCall.call_id }),
  })
  expect(calls).toHaveBeenCalledWith({
    params: { agent_id: inventory.id, source_call_id: inventoryCall.call_id },
    query,
  })
  await expect
    .element(screen.getByRole('button', { name: /Subagent calls\s*0/i }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Detail', exact: true }).click()
  await expectDownload('inventory.csv', 'Warehouse A,120')
  const child = fake.console.agent.byAgentId.logs.agentCalls.bySourceCallId.children.byCallId
  expect(child.files.byFileId.get).toHaveBeenCalledExactlyOnceWith({
    params: { ...params, call_id: inventoryCall.call_id, file_id: inventoryFileId },
  })
  const link = screen.getByRole('link', { name: 'Open agent logs' })
  await expect
    .element(link)
    .toHaveAttribute(
      'href',
      `/agents/${inventory.id}/logs?conversation_id=${inventoryCall.target_execution!.conversation_id}&message_id=${inventoryCall.target_execution!.message_id}`,
    )
  await screen.getByRole('button', { name: 'Research agent' }).click()
  await expect.element(nested).toHaveFocus()
  await expect.element(messages).toHaveAttribute('aria-expanded', 'true')
  await expect
    .element(link)
    .toHaveAttribute(
      'href',
      `/agents/${analyst.id}/logs?conversation_id=${successfulCall.target_execution!.conversation_id}&message_id=${successfulCall.target_execution!.message_id}`,
    )
  await nested.click()
  await screen.getByRole('button', { name: 'TRACING' }).click()
  await expect.element(rootEntry).toHaveFocus()
  await expect
    .element(screen.getByRole('button', { name: /Research agent/i }))
    .toHaveAttribute('aria-expanded', 'true')
})

it('returns directly through a collapsed ancestor without losing the expanded call', async () => {
  const screen = await renderPublishedAgent()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*2/i }).click()
  const analystRow = screen.getByRole('button', { name: /Schedule analyst.*Success/i })
  await analystRow.click()
  const entry = screen.getByRole('button', { name: /Subagent calls\s*1/i })
  await entry.click()
  fake.console.agent.byAgentId.logs.agentCalls.bySourceCallId.get
    .mockImplementationOnce(() => ({ detail: inventoryCall }))
    .mockImplementationOnce(() => ({ page: { items: [failedCall] } }))
  await screen.getByRole('button', { name: /Inventory checker/i }).click()
  await entry.click()
  await expect.element(screen.getByRole('heading', { name: 'Inventory checker' })).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'Schedule analyst' })).toBeVisible()
  await screen.getByRole('button', { name: 'More' }).click()
  await page.getByRole('menuitem', { name: 'Research agent' }).click()
  await expect.element(analystRow).toHaveAttribute('aria-expanded', 'true')
  await expect.element(entry).toHaveFocus()
})

const publishedLogs = consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId

async function openDelegatedPanel() {
  const screen = await renderPublishedAgent()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*2/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  const heading = screen.getByRole('heading', { name: 'Schedule analyst' })
  await expect.element(heading).toHaveFocus()
  return { screen, heading }
}

async function recheckParent({ screen, heading }: Awaited<ReturnType<typeof openDelegatedPanel>>) {
  const pending = hold(
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
      .agentCalls.get,
  )
  const refresh = screen.queryClient.refetchQueries({
    queryKey: publishedLogs.nodeExecutions.byNodeExecutionId.agentCalls.get.infiniteKey({
      initialPageParam: null,
      input: () => ({ params: callParams, query: { call_id: successfulCall.call_id } }),
    }),
  })
  await pending.arrived
  await expect.element(screen.getByRole('status')).toHaveTextContent('Loading')
  await expect
    .element(screen.getByRole('button', { name: /Inventory checker/ }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .not.toBeInTheDocument()
  return { screen, heading, pending, refresh }
}

it('restores the same child panel and focus after a delayed parent recheck', async () => {
  const { screen, heading, pending, refresh } = await recheckParent(await openDelegatedPanel())
  pending.release()
  await refresh
  await expect.element(heading).toHaveFocus()
  await expect.element(screen.getByRole('button', { name: /Inventory checker/ })).toBeVisible()
  await expect
    .element(screen.getByRole('navigation').getByText('Schedule analyst'))
    .toHaveAttribute('aria-current', 'page')
})

it('keeps the expanded child row focused after a delayed parent recheck', async () => {
  const panel = await openDelegatedPanel()
  const { screen } = panel
  const child = screen.getByRole('button', { name: /Inventory checker/ })
  await child.click()
  await expect.element(screen.getByRole('link', { name: 'Open agent logs' })).toBeVisible()
  const { pending, refresh } = await recheckParent(panel)
  pending.release()
  await refresh
  await expect.element(child).toHaveFocus()
  await expect.element(child).toHaveAttribute('aria-expanded', 'true')
  await expect.element(screen.getByRole('link', { name: 'Open agent logs' })).toBeVisible()
})

it.each([403, 404, 410])(
  'drops the child path if a delayed parent recheck returns %i',
  async (status) => {
    const { screen, heading, pending, refresh } = await recheckParent(await openDelegatedPanel())
    pending.reject(apiError({ status, message: 'Unavailable' }))
    await refresh
    await expect.element(screen.getByText('Failed to load logs')).toBeVisible()
    await expect.element(heading).not.toBeInTheDocument()
    await expect
      .element(screen.getByRole('link', { name: 'Open agent logs' }))
      .not.toBeInTheDocument()
    await screen.getByRole('button', { name: 'Retry' }).click()
    await expect.element(screen.getByRole('button', { name: /Subagent calls\s*1/i })).toBeVisible()
    await expect.element(heading).not.toBeInTheDocument()
  },
)

it('does not transfer the path to a different target execution on refresh', async () => {
  const { screen, heading, pending, refresh } = await recheckParent(await openDelegatedPanel())
  pending.resolve({
    detail: {
      ...successfulCall,
      target_execution: { ...successfulCall.target_execution!, execution_id: otherExecutionId },
    },
  })
  await refresh
  await expect.element(screen.getByRole('button', { name: /Subagent calls\s*1/i })).toBeVisible()
  await expect.element(heading).not.toBeInTheDocument()
})

it('discards pending navigation on a run change even if the previous detail arrives late', async () => {
  const { screen, pending, refresh } = await recheckParent(await openDelegatedPanel())
  await screen.rerender(
    <TracingPanel
      workflowLogRun={{ appId: TEST_APP_ID, workflowRunId: otherExecutionId }}
      list={[
        createNodeTracing({ id: nodeExecutionId, node_type: BlockEnum.Agent, title: 'Next turn' }),
      ]}
    />,
  )
  pending.release()
  await refresh
  await expect.element(screen.getByRole('button', { name: /Next turn/ })).toBeVisible()
  await expect.element(screen.getByRole('navigation')).not.toBeInTheDocument()
})

it('retries a transient execution index error and discards a revoked index', async () => {
  const { screen, heading } = await openDelegatedPanel()
  const index =
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get
  const refresh = () =>
    screen.queryClient.refetchQueries({ queryKey: publishedLogs.agentCallNodeExecutions.get.key() })
  index.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Unavailable' })
  })
  await refresh()
  await screen.getByRole('button', { name: 'Retry' }).click()
  await expect.element(heading).toHaveFocus()
  index.mockImplementationOnce(() => {
    throw apiError({ status: 403, message: 'Forbidden' })
  })
  await refresh()
  await expect.element(screen.getByRole('button', { name: /Research agent/i })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /Subagent calls/i }))
    .not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

it('shows published task names per call and uses the detail name for older summaries', async () => {
  const calls =
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
      .agentCalls.get
  const temporary: CallLogSummary = {
    ...failedCall,
    target_kind: 'temporary',
    task_name: '  Quote comparison  ',
  }
  const unnamed = { ...temporary, call_id: inventoryCall.call_id, task_name: null }
  calls.mockImplementationOnce(() => ({
    page: { items: [temporary, unnamed, { ...successfulCall, task_name: 'Ignored' }] },
  }))
  const screen = await renderPublishedAgent()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*3/i }).click()
  await expect.element(screen.getByText('Temporary agent: Quote comparison')).toBeVisible()
  await expect.element(screen.getByText('Schedule analyst')).toBeVisible()
  calls.mockImplementationOnce(() => ({ detail: { ...unnamed, task_name: 'Delivery estimates' } }))
  await screen.getByText('Temporary agent').click()
  await expect.element(screen.getByText('Temporary agent: Delivery estimates')).toBeVisible()
})

it('keeps concurrent Chatflow tasks and continuations separate and truncates long labels visually', async () => {
  const longName = '📦核对报价和交货期'.repeat(7)
  const task: ConsoleCallLogDetail = {
    ...successfulCall,
    target_execution: undefined,
    target_kind: 'temporary',
    task_name: 'Quote comparison',
    context_id: 'quotes',
  }
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
  })
  const screen = await renderTracing({
    list: [agent],
    previewTracing: [
      {
        ...agent,
        subagentCalls: [
          task,
          { ...task, context_id: 'shipping', call_id: 'parallel', task_name: longName },
          { ...task, call_id: 'follow-up', previous_call_id: task.call_id },
          { ...task, call_id: 'unnamed', context_id: 'old', task_name: '   ' },
        ],
      },
    ],
  })
  await page.viewport(400, 740)
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*4/i }).click()
  await expect.element(screen.getByText('Temporary agent: Quote comparison').nth(1)).toBeVisible()
  await expect.element(screen.getByText('Temporary agent')).toBeVisible()
  const label = screen.getByText(`Temporary agent: ${longName}`)
  await expect.element(label).toBeVisible()
  const element = label.element()
  expect(element.scrollWidth).toBeGreaterThan(element.clientWidth)
  expect(getComputedStyle(element).whiteSpace).toBe('nowrap')
  expect(getComputedStyle(element).textOverflow).toBe('ellipsis')
  expect(getComputedStyle(element).textTransform).toBe('none')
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
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  const draftCalls = draft.get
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
    .toHaveAttribute(
      'href',
      `/agents/${analyst.id}/logs?conversation_id=${successfulCall.target_execution!.conversation_id}&message_id=${successfulCall.target_execution!.message_id}`,
    )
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
  await screen.getByRole('button', { name: 'stock.csv', exact: true }).click()
  await expectDownload('stock.csv', 'Stock,120')
  expect(draft.byCallId.files.byFileId.get).toHaveBeenCalledExactlyOnceWith({
    params: { ...draftParams, call_id: streamedResult.call_id, file_id: draftFileId },
  })
})

it('opens only the matching Chatflow preview execution without querying published or Workflow draft logs', async () => {
  const previewCall = {
    ...successfulCall,
    target_execution: undefined,
    status: 'stopped' as const,
    status_details: {
      lifecycle_status: 'stopped' as const,
      stop_confirmed_at: '2026-12-14T02:00:02Z',
    },
    status_message: 'Stopped because the parent run ended.',
  }
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    title: 'Research agent',
    node_type: BlockEnum.Agent,
    status: NodeRunningStatus.Stopped,
  })
  const screen = await renderTracing({
    previewTracing: [
      createNodeTracing({ ...agent, id: graphAttemptId, subagentCalls: [previewCall] }),
    ],
    list: [
      {
        ...agent,
        title: 'Earlier execution',
        id: otherExecutionId,
        node_execution_id: otherExecutionId,
      },
      agent,
    ],
  })
  await screen.getByRole('button', { name: /Earlier execution/i }).click()
  await expect
    .element(screen.getByRole('button', { name: /Subagent calls/i }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Stopped/i }).click()
  await expect.element(screen.getByText(previewCall.status_message)).toBeVisible()
  await expect
    .element(screen.getByRole('code').first())
    .toMatchTextContent(/Check\s+the\s+available\s+supply/)
  expect(
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get,
  ).not.toHaveBeenCalled()
  expect(
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
      .get,
  ).not.toHaveBeenCalled()
})

it('uses the persisted draft execution for a stopped Agent with no binding metadata', async () => {
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    title: 'Stopped agent',
    node_type: BlockEnum.Agent,
    status: NodeRunningStatus.Stopped,
    process_data: null,
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Stopped agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  expect(draft.get).toHaveBeenCalledWith({
    params: { app_id: TEST_APP_ID, node_id: agent.node_id, node_execution_id: nodeExecutionId },
    query: expect.objectContaining({ historical: false }),
  })
  await expect.element(screen.getByRole('code').nth(1)).toMatchTextContent(/Stock\s+confirmed/)
})

// spec: agent-v2-conversation-runtime/show-the-original-task-on-temporary-call-logs
it('shows a temporary task title or its explicit name in a saved Workflow execution', async () => {
  const calls =
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
      .agentCalls
  const call = { ...successfulCall, target_kind: 'temporary' as const }
  calls.get.mockReturnValueOnce({
    page: {
      items: [
        { ...call, task_title: 'Confirm stock' },
        { ...call, call_id: failedCall.call_id, task_name: 'First batch' },
      ],
    },
  })
  const screen = await renderWithProviders(
    <SubagentCallsSection source={{ kind: 'workflow', params: callParams }} />,
  )
  await screen.getByRole('button', { name: /Subagent calls\s*2/i }).click()
  await expect.element(screen.getByRole('button', { name: /Confirm stock/ })).toBeVisible()
  await expect.element(screen.getByRole('button', { name: /First batch/ })).toBeVisible()
})

it('keeps a confirmed draft stop when expanding a call returns older detail', async () => {
  const pending: ConsoleCallLogDetail = {
    ...retainedPreviewCall,
    status: 'stopped',
    status_details: { lifecycle_status: 'stopped', stop_confirmed_at: null },
  }
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  draft.get
    .mockImplementationOnce(() => ({ page: { items: [pending] } }))
    .mockImplementationOnce(() => ({ detail: pending }))
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
    status: NodeRunningStatus.Stopped,
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Stop unconfirmed/i }))
    .toBeVisible()

  const confirmed = {
    call_id: pending.call_id,
    node_id: agent.node_id,
    node_execution_id: agent.id,
    graph_node_execution_id: graphAttemptId,
    status: 'stopped' as const,
    stop_requested_at: '2026-12-14T02:00:01Z',
    stop_confirmed_at: '2026-12-14T02:00:04Z',
    terminal_at: '2026-12-14T02:00:04Z',
  }
  updateDraftCallCache(
    screen.queryClient,
    TEST_APP_ID,
    agent,
    new Map([[normalizeId(pending.call_id), confirmed]]),
  )
  const row = screen.getByRole('button', { name: /Schedule analyst.*Stopped/i })
  await expect.element(row).toBeVisible()

  await screen.rerender(
    <TracingPanel
      workflowDraftAppId={TEST_APP_ID}
      list={[
        {
          ...agent,
          previewCallStatuses: { [normalizeId(pending.call_id)]: confirmed },
        },
      ]}
    />,
  )
  await row.click()
  await expect.element(screen.getByRole('code').nth(1)).toMatchTextContent(/Stock\s+confirmed/)
  await expect.element(row).toHaveAttribute('aria-expanded', 'true')
})

// spec: agent-v2-conversation-runtime/explain-external-authorization
it('shows the external reply and authorization instructions in Messages without raw metadata', async () => {
  const path = 'https://provider.example/help'
  const question = 'Ask the administrator'
  const detail: ConsoleCallLogDetail = {
    call_id: successfulCall.call_id,
    target_kind: 'external',
    target_id: 'provider',
    created_at: successfulCall.created_at,
    status: 'stopped',
    status_details: {
      lifecycle_status: 'stopped',
      authorization: { reason: question, path_available: true, path },
    },
    reply_state: 'received',
    messages: [
      {
        sequence: 1,
        created_at: successfulCall.created_at,
        role: 'subagent',
        type: 'authorization_required',
        payload: {
          kind: 'authorization_required',
          path_available: true,
          authorization_url: path,
          question,
        },
      },
    ],
  }
  const screen = await renderWithProviders(<SubagentCallDetail detail={detail} />)
  await screen.getByRole('button', { name: /Messages/ }).click()
  await expect.element(screen.getByText(question, { exact: true })).toBeVisible()
  await expect.element(screen.getByText(/Authorize, then try again/)).toBeVisible()
  await expect.element(screen.getByText(/This call has ended/)).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: /Authorize/ }))
    .toHaveAttribute('href', path)
  await expect.element(screen.getByText(/authorization_url/)).not.toBeInTheDocument()
  await screen.rerender(<SubagentCallDetail detail={{ ...detail, messages: [] }} />)
  await expect
    .element(screen.getByRole('link', { name: /Authorize/ }))
    .toHaveAttribute('target', '_blank')
})

// spec: agent-v2-conversation-runtime/distinguish-a-missing-input-from-business-output
it('preserves the original Workflow output of a call with an input gap', async () => {
  const gap = {
    reason: 'parent_input_timeout',
    completed_work: 'Checked stock',
    missing_input: 'Batch',
    artifacts: [],
  } satisfies NonNullable<ConsoleCallLogDetail['input_gap']>
  const detail = { ...successfulCall, input_gap: gap, output: [gap] }
  const screen = await renderWithProviders(<SubagentCallDetail detail={detail} />)
  await expect
    .element(screen.getByRole('code').filter({ hasText: 'parent_input_timeout' }))
    .toBeVisible()
})
