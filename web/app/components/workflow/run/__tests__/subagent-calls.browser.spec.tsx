import type {
  CallInputGap,
  CallLogSummary,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { TEST_APP_ID } from '@/test/console/ids'
import { apiError } from '@/test/fake-api'
import { SubagentCallDetail } from '../subagent-calls/call-detail'
import {
  expectDownload,
  renderPublishedAgent,
  renderTracing,
  renderWithProviders,
  setupSubagentCallsApi,
} from './subagent-calls-test-utils'
import {
  analyst,
  callParams,
  chartFileId,
  comparisonFileId,
  failedCall,
  graphAttemptId,
  inventoryCall,
  nodeExecutionId,
  otherExecutionId,
  runParams,
  successfulCall,
  timeoutMessage,
  workflowRunId,
} from './subagent-calls.fixtures'

vi.unmock('react-i18next')

// boundary: the shared download helper owns native browser download delivery.
vi.mock('@/utils/download', () => ({ downloadBlob: vi.fn() }))

const fake = setupSubagentCallsApi()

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

it.each([
  {
    name: '  Original analyst  ',
    icon: '🦊',
    expectedName: 'Original analyst',
    expectedIcon: '🦊',
  },
  { name: 'Original analyst', icon: null, expectedName: 'Original analyst', expectedIcon: '🗓️' },
  { name: '   ', icon: '🦊', expectedName: 'Schedule analyst', expectedIcon: '🦊' },
])(
  'uses the published call identity with directory fallbacks for name "$name" and icon "$icon"',
  async ({ name, icon, expectedName, expectedIcon }) => {
    const calls =
      fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
        .agentCalls.get
    const detail: ConsoleCallLogDetail = {
      ...successfulCall,
      target_name: name,
      target_icon: icon ? { icon_type: 'emoji', icon } : null,
    }
    calls
      .mockImplementationOnce(() => ({ page: { items: [successfulCall] } }))
      .mockImplementationOnce(() => ({ detail }))
    const screen = await renderPublishedAgent()
    await screen.getByRole('button', { name: /Research agent/i }).click()
    await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
    await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()
    const row = screen.getByRole('button', { name: new RegExp(`${expectedName}.*Success`, 'i') })
    await expect.element(row).toHaveAttribute('aria-expanded', 'true')
    await expect.element(row).toMatchTextContent(new RegExp(expectedIcon))
    await row.click()
    await expect.element(row).toHaveAttribute('aria-expanded', 'false')
  },
)

it('shows published task names per call and uses the detail name for older summaries', async () => {
  const calls =
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
      .agentCalls.get
  const temporary: CallLogSummary = {
    ...failedCall,
    target_kind: 'temporary',
    task_name: '  Quote comparison  ',
    task_title: 'Compare vendor quotes',
  }
  const unnamed = {
    ...temporary,
    call_id: inventoryCall.call_id,
    task_name: null,
    task_title: 'Estimate delivery',
  }
  calls.mockImplementationOnce(() => ({
    page: { items: [temporary, unnamed, { ...successfulCall, task_name: 'Ignored' }] },
  }))
  const screen = await renderPublishedAgent()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*3/i }).click()
  await expect.element(screen.getByText('Temporary agent: Quote comparison')).toBeVisible()
  await expect.element(screen.getByText('Schedule analyst')).toBeVisible()
  calls.mockImplementationOnce(() => ({ detail: { ...unnamed, task_name: 'Delivery estimates' } }))
  await screen.getByText('Temporary agent: Estimate delivery').click()
  await expect.element(screen.getByText('Temporary agent: Delivery estimates')).toBeVisible()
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
  } satisfies CallInputGap
  const detail = { ...successfulCall, input_gap: gap, output: [gap] }
  const screen = await renderWithProviders(<SubagentCallDetail detail={detail} />)
  await expect
    .element(screen.getByRole('code').filter({ hasText: 'parent_input_timeout' }))
    .toBeVisible()
})
