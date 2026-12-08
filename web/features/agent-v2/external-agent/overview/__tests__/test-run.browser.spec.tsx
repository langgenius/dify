import { page, userEvent } from 'vite-plus/test/browser'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { apiError, hold, route, setupFakeApi } from '@/test/fake-api'
import { act } from '@/test/react-act'
import {
  agentId,
  anchorId,
  childId,
  renderTestPanel,
  testOverview,
  testResult,
  waitForTestPageLeave,
} from './test-run-fixture'

// boundary: real translations name the user-facing controls in this browser fixture.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

// boundary: observe events at the Amplitude integration.
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))

function expectTestEvents(...events: { action: string; outcome?: string }[]) {
  return expect
    .poll(() => vi.mocked(trackEvent).mock.calls)
    .toEqual(
      events.map((event) => [
        'external_agent_test',
        {
          workspace_id: TEST_WORKSPACE_ID,
          workspace_plan: 'sandbox',
          external_agent_id: agentId,
          ...event,
        },
      ]),
    )
}

const leavePath = '/external-agent-tests/leave-page'
const fake = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        tests: {
          post: () => testResult(),
          byInvocationId: {
            get: () => testResult(),
            cancel: { post: () => ({ result: 'requested' as const }) },
          },
        },
      },
    },
  },
  // The page lifecycle test inspects the actual keepalive flag on the outgoing Request.
  routes: [route('POST', 'console', leavePath, () => ({ result: 'success' }))],
})

const api = {
  get start() {
    return fake.console.externalAgents.byAgentId.tests.post
  },
  get read() {
    return fake.console.externalAgents.byAgentId.tests.byInvocationId.get
  },
  get cancel() {
    return fake.console.externalAgents.byAgentId.tests.byInvocationId.cancel.post
  },
  get leave() {
    return fake.route('POST', 'console', leavePath)
  },
  get capabilities() {
    return fake.console.externalAgents.capabilities.get
  },
}
const panel = () => page.getByRole('dialog', { name: 'Test agent', exact: true })
const task = () => panel().getByRole('textbox', { name: 'Task', exact: true })
const status = () => panel().getByRole('status')
async function openAndRun() {
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await task().fill('Review this contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
  await expect
    .element(panel().getByRole('button', { name: 'Stop test', exact: true }))
    .toBeEnabled()
}
function usePollClock() {
  vi.useFakeTimers({
    // Control polling without also delaying Query's observer notifications.
    toFake: ['setInterval', 'clearInterval', 'Date'],
  })
  onTestFinished(() => {
    vi.useRealTimers()
  })
}
waitForTestPageLeave(() => api.leave)

beforeEach(({ onTestFinished }) => {
  vi.mocked(trackEvent).mockClear()
  onTestFinished(() => toast.dismiss())
})

it('keeps examples from different skills when their identifiers are missing', async () => {
  const overview = testOverview()
  await renderTestPanel({
    ...overview,
    skills: [
      { id: '', name: 'Analyze', description: '', tags: [], examples: ['Analyze this file.'] },
      { id: '', name: 'Summarize', description: '', tags: [], examples: ['Summarize this file.'] },
    ],
  })
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await panel().getByRole('button', { name: 'Analyze', exact: true }).click()
  await expect.element(task()).toHaveValue('Analyze this file.')
  await panel().getByRole('button', { name: 'Summarize', exact: true }).click()
  await expect.element(task()).toHaveValue('Summarize this file.')
})

it.each([
  {
    label: 'unknown',
    tokens: null,
    elapsed: null,
    reported: 1,
    total: 2,
    expected: 'Not reported',
    expectedTime: 'Not provided',
  },
  {
    label: 'zero',
    tokens: 0,
    elapsed: 0,
    reported: 1,
    total: 1,
    expected: '0',
    expectedTime: '0.0 s',
  },
  {
    label: 'positive',
    tokens: 12345,
    elapsed: 14.2,
    reported: 2,
    total: 2,
    expected: '12,345',
    expectedTime: '14.2 s',
  },
])(
  'shows $label token usage and its reported attempt coverage',
  async ({ tokens, elapsed, reported, total, expected, expectedTime }) => {
    api.start.mockResolvedValue(
      testResult('succeeded', {
        statistics: {
          ...testResult().statistics,
          total_tokens: tokens,
          elapsed_time: elapsed,
          attempt_count: total,
          token_reporting_numerator: reported,
          token_reporting_denominator: total,
        },
      }),
    )
    await renderTestPanel()
    await page.getByRole('button', { name: 'Test agent', exact: true }).click()
    await task().fill('Review this contract.')
    await panel().getByRole('button', { name: 'Run test', exact: true }).click()
    await expect.element(status().getByText('Success', { exact: true })).toBeVisible()
    await expect.element(status().getByText(expectedTime, { exact: true })).toBeVisible()
    await expect
      .element(
        status().getByText(new RegExp(`^${expected}\\s*${reported}/${total} attempts reported$`)),
      )
      .toBeVisible()
  },
)

it('polls the fixed anchor, cancels its latest retry child, and gives completion priority over pending cancellation', async () => {
  await renderTestPanel()
  api.read
    .mockResolvedValueOnce(testResult('retry_pending', { invocation_id: childId }))
    .mockResolvedValue(
      testResult('succeeded', {
        invocation_id: childId,
        metadata: {
          agent_id: testOverview().asset.id,
          anchor_invocation_id: anchorId,
          test_generation: 1,
          cancellation_state: 'requested',
        },
        statistics: {
          elapsed_time: 37.8,
          total_tokens: 0,
          attempt_count: 2,
          token_reporting_numerator: 2,
          token_reporting_denominator: 2,
        },
      }),
    )
  usePollClock()
  await openAndRun()
  expect(api.start).toHaveBeenCalledTimes(1)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1_500)
  })
  await expect.poll(() => api.read.mock.calls.length).toBe(1)
  await panel().getByRole('button', { name: 'Stop test', exact: true }).click()
  await expect.element(status().getByText('Success', { exact: true })).toBeVisible()
  expect(api.cancel).toHaveBeenCalledWith({
    params: { agent_id: testOverview().asset.id, invocation_id: childId },
  })
  for (const [input] of api.read.mock.calls) expect(input.params.invocation_id).toBe(anchorId)
  await expect
    .element(panel().getByText('Result supplied by the agent.', { exact: true }))
    .toBeVisible()
  await expect.element(status().getByText(/^0\s*2\/2 attempts reported$/)).toBeVisible()
  await expect.element(status().getByText('37.8 s', { exact: true })).toBeVisible()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(api.start).toHaveBeenCalledTimes(1)
  expect(api.read).toHaveBeenCalledTimes(2)
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'run_cancelled' },
    { action: 'run_finished', outcome: 'succeeded' },
  )
})

const endedWarning = 'Dify stopped waiting. The external task may still be running.'

it.each([
  {
    cancellationState: 'confirmed',
    outcome: 'stopped',
    expectedStatus: 'Stopped',
    expectedDescription: 'The agent stopped this test. Actions it already took aren’t undone.',
    expectedAnnouncement: 'Stopped',
    errorCode: 'external_task_canceled',
    resultMessage: 'The agent confirmed cancellation. Actions already taken are not undone.',
  },
  {
    cancellationState: 'unconfirmed',
    outcome: 'ended',
    expectedStatus: 'Ended',
    expectedDescription: endedWarning,
    expectedAnnouncement: endedWarning,
    errorCode: 'cancellation_unconfirmed',
    resultMessage: 'Dify could not confirm cancellation. The external task may still be running.',
  },
])(
  'shows the matching status and result when cancellation is $cancellationState',
  async ({
    cancellationState,
    outcome,
    expectedStatus,
    expectedDescription,
    expectedAnnouncement,
    errorCode,
    resultMessage,
  }) => {
    await renderTestPanel()
    api.cancel.mockImplementationOnce(() => {
      api.read.mockResolvedValue(
        testResult('ended', {
          metadata: { ...testResult().metadata, cancellation_state: cancellationState },
          error_code: errorCode,
          error_message: resultMessage,
        }),
      )
      return { result: 'requested' }
    })
    await openAndRun()
    await panel().getByRole('button', { name: 'Stop test', exact: true }).click()

    await expect.element(status().getByText(expectedStatus, { exact: true })).toBeVisible()
    await expect.element(status().getByText(expectedDescription, { exact: true })).toBeVisible()
    await expect
      .element(panel().getByRole('tabpanel', { name: 'Result' }).getByText(resultMessage))
      .toBeVisible()
    expect(panel().element().querySelector('[aria-live="polite"]')).toHaveTextContent(
      expectedAnnouncement,
    )
    await expectTestEvents(
      { action: 'opened' },
      { action: 'run_started' },
      { action: 'run_cancelled' },
      { action: 'run_finished', outcome },
    )
  },
)

it('localizes a bare gateway error and recovers the identical request even if execution is later disabled', async () => {
  const rendered = await renderTestPanel(testOverview(true))
  api.start
    .mockRejectedValueOnce(
      apiError({ status: 502, message: 'Bad Gateway', details: { message: '' } }),
    )
    .mockResolvedValue(testResult('succeeded'))
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await task().fill('Review this contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
  await expect.element(status().getByText('Error', { exact: true })).toBeVisible()
  await expect
    .element(
      panel()
        .getByRole('tabpanel', { name: 'Result', exact: true })
        .getByText('Action failed', { exact: true }),
    )
    .toBeVisible()
  expect(panel().getByText('Action failed', { exact: true }).all()).toHaveLength(1)
  await expect.element(panel().getByText('Bad Gateway', { exact: true })).not.toBeInTheDocument()
  await expect.element(panel().getByRole('alert')).not.toBeInTheDocument()
  await expect
    .element(panel().getByRole('button', { name: 'Recover request', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(
      panel().getByText(
        'The request outcome is unknown. Recover the same request before starting a new test.',
        { exact: true },
      ),
    )
    .not.toBeInTheDocument()
  await expect.element(task()).toHaveAttribute('readonly')
  await task().click()
  await userEvent.keyboard('Changed task')
  await expect.element(task()).toHaveValue('Review this contract.')
  const original = api.start.mock.calls[0]![0]
  api.capabilities.mockResolvedValue(createExternalAgentCapabilities({ enabled: false }))
  await rendered.queryClient.refetchQueries({
    queryKey: consoleQuery.externalAgents.capabilities.get.queryOptions({
      input: { query: { agent_id: testOverview().asset.id } },
    }).queryKey,
  })
  await expect
    .element(
      panel().getByText('External agent execution is unavailable on this deployment.', {
        exact: true,
      }),
    )
    .toBeVisible()
  await panel().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(panel()).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  const retry = panel().getByRole('button', { name: 'Run test', exact: true })
  await expect.element(retry).toBeEnabled()
  await retry.click()
  await expect.element(status().getByText('Success', { exact: true })).toBeVisible()
  expect(api.start).toHaveBeenCalledTimes(2)
  expect(api.start.mock.calls[1]![0]).toEqual(original)
  expect(original.body.idempotency_key).toBeTruthy()
  expect(api.read).not.toHaveBeenCalled()
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'opened' },
    { action: 'run_finished', outcome: 'succeeded' },
  )
})

it('keeps a failed agent result and its error message in the result section', async () => {
  api.start.mockResolvedValue(
    testResult('failed', { error_message: 'The agent rejected this task.' }),
  )
  await renderTestPanel()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await task().fill('Review this contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
  await expect.element(status().getByText('Failed', { exact: true })).toBeVisible()
  await expect
    .element(
      panel()
        .getByRole('tabpanel', { name: 'Result', exact: true })
        .getByText('The agent rejected this task.', { exact: true }),
    )
    .toBeVisible()
  expect(panel().getByText('The agent rejected this task.', { exact: true }).all()).toHaveLength(1)
  await expect.element(panel().getByRole('alert')).not.toBeInTheDocument()
  await expect.element(task()).not.toHaveAttribute('readonly')
  await expect.element(panel().getByRole('button', { name: 'Run test', exact: true })).toBeEnabled()
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'run_finished', outcome: 'failed' },
  )
})

it('finishes the funnel with error when the start request is rejected', async () => {
  api.start.mockRejectedValueOnce(apiError({ status: 400, message: 'Invalid test request.' }))
  await renderTestPanel()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await task().fill('Review this contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
  await expect.element(status().getByText('Error', { exact: true })).toBeVisible()
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'run_finished', outcome: 'error' },
  )
})

it('keeps a closed test running, restores its input through the result toast, and leaves only when its page unmounts', async () => {
  const rendered = await renderTestPanel()
  api.read.mockResolvedValue(testResult('succeeded'))
  usePollClock()
  await openAndRun()
  await panel().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(panel()).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Testing…', exact: true })).toBeVisible()
  expect(api.leave).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1_500)
  const notification = page.getByRole('dialog', { name: 'Agent test finished.', exact: true })
  await expect.element(notification).toBeVisible()
  await notification.getByRole('button', { name: 'View result', exact: true }).click()
  await expect.element(task()).toHaveValue('Review this contract.')
  await expect.element(status().getByText('Success', { exact: true })).toBeVisible()
  expect(api.leave).not.toHaveBeenCalled()
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'run_finished', outcome: 'succeeded' },
    { action: 'opened' },
  )
  const sessionId = api.start.mock.calls[0]![0].body.page_session_id
  await rendered.unmount()
  await expect.poll(() => api.leave.mock.calls.length).toBe(1)
  expect(api.leave).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      body: { page_session_id: sessionId },
      request: expect.objectContaining({ keepalive: true }),
    }),
  )
})

it('finishes a confirmed cancellation without a failure notice when the drawer is closed', async () => {
  await renderTestPanel()
  const cancellationResult = hold(api.read)
  await openAndRun()
  await panel().getByRole('button', { name: 'Stop test', exact: true }).click()
  await cancellationResult.arrived
  await panel().getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(panel()).not.toBeInTheDocument()
  cancellationResult.resolve(
    testResult('ended', {
      metadata: { ...testResult().metadata, cancellation_state: 'confirmed' },
      error_code: 'external_task_canceled',
    }),
  )

  const testAgent = page.getByRole('button', { name: 'Test agent', exact: true })
  await expect.element(testAgent).toBeVisible()
  await expect
    .element(page.getByRole('dialog', { name: 'Agent test failed.', exact: true }))
    .not.toBeInTheDocument()
  await testAgent.click()
  await expect.element(status().getByText('Stopped', { exact: true })).toBeVisible()
})

it('preserves input across a generation change and rejects a late result from the previous configuration', async () => {
  const overview = testOverview()
  const rendered = await renderTestPanel(overview)
  let resolveRead: (result: ReturnType<typeof testResult>) => void = () => {}
  api.read.mockImplementation(
    () =>
      new Promise((resolve) => {
        resolveRead = resolve
      }),
  )
  usePollClock()
  await openAndRun()
  await vi.advanceTimersByTimeAsync(1_500)
  await expect.poll(() => api.read.mock.calls.length).toBe(1)
  await rendered.rerenderOverview({
    ...overview,
    asset: { ...overview.asset, test_display_generation: 2 },
  })
  await expect.element(task()).toHaveValue('Review this contract.')
  await expect.element(status()).not.toBeInTheDocument()
  resolveRead(testResult('succeeded'))
  await expect
    .element(panel().getByText('Result supplied by the agent.', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(panel().getByRole('button', { name: 'Run test', exact: true })).toBeEnabled()
  expect(api.start).toHaveBeenCalledTimes(1)
})

it('clears an expired result and its trace instead of keeping stale sensitive output visible', async () => {
  await renderTestPanel()
  api.read.mockRejectedValue(apiError({ status: 410, message: 'The test result expired.' }))
  usePollClock()
  await openAndRun()
  await vi.advanceTimersByTimeAsync(1_500)
  await expect.element(panel().getByRole('alert')).toHaveTextContent('The test result expired.')
  await expect.element(status()).not.toBeInTheDocument()
  await expect.element(task()).toHaveValue('Review this contract.')
  await vi.advanceTimersByTimeAsync(5_000)
  expect(api.read).toHaveBeenCalledTimes(1)
  expect(api.start).toHaveBeenCalledTimes(1)
  await expectTestEvents(
    { action: 'opened' },
    { action: 'run_started' },
    { action: 'run_finished', outcome: 'error' },
  )
})
