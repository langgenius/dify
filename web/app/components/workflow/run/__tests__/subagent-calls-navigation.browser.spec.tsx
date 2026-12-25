import { page, userEvent } from 'vite-plus/test/browser'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum } from '@/app/components/workflow/types'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { apiError, hold, networkError } from '@/test/fake-api'
import TracingPanel from '../tracing-panel'
import {
  expectDownload,
  renderPublishedAgent,
  setupSubagentCallsApi,
} from './subagent-calls-test-utils'
import {
  analyst,
  callParams,
  failedCall,
  inventory,
  inventoryCall,
  inventoryFileId,
  nodeExecutionId,
  otherExecutionId,
  successfulCall,
} from './subagent-calls.fixtures'

vi.unmock('react-i18next')

// boundary: the shared download helper owns native browser download delivery.
vi.mock('@/utils/download', () => ({ downloadBlob: vi.fn() }))

const fake = setupSubagentCallsApi()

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

it.each(['offline', 'unavailable'])(
  'keeps keyboard focus through repeated initial execution index failures (%s)',
  async (failure) => {
    const index =
      fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get
    index.mockImplementationOnce(() => {
      throw failure === 'offline'
        ? networkError()
        : apiError({ status: 503, message: 'Unavailable' })
    })
    const screen = await renderPublishedAgent()
    const retry = screen.getByRole('button', { name: 'Retry' })
    await expect.element(retry).toBeVisible()
    await userEvent.tab()
    await expect.element(retry).toHaveFocus()

    const pending = hold(index)
    await userEvent.keyboard('{Enter}')
    await pending.arrived
    await expect.element(retry).toBeDisabled()
    await expect.element(retry).toHaveFocus()
    pending.reject(networkError())
    await expect.element(retry).toBeEnabled()
    await expect.element(retry).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    await expect.element(retry).not.toBeInTheDocument()
    await screen.getByRole('button', { name: /Research agent/i }).click()
    await expect.element(screen.getByRole('button', { name: /Subagent calls\s*2/i })).toBeVisible()
    expect(index).toHaveBeenCalledTimes(3)
  },
)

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
