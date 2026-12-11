import type {
  ExternalTraceResponse,
  ExternalTraceStepResponse,
} from '@dify/contracts/api/console/external-agent-invocations/types.gen'
import { ORPCError } from '@orpc/client'
import { page } from 'vite-plus/test/browser'
import { toast } from '@/app/notifications'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import { hold, setupFakeApi } from '@/test/fake-api'
import { renderTestPanel, testOverview, testResult, waitForTestPageLeave } from './test-run-fixture'

// boundary: actual translations are supplied by this rendered feature fixture.
vi.mock('react-i18next', async (importOriginal) => importOriginal())
const fake = setupFakeApi({
  console: {
    externalAgents: {
      capabilities: { get: () => createExternalAgentCapabilities() },
      byAgentId: {
        tests: {
          post: () => testResult('succeeded'),
          byInvocationId: { get: () => testResult('waiting') },
        },
      },
    },
    externalAgentInvocations: {
      byInvocationId: {
        trace: {
          get: () => trace([]),
          steps: {
            byStepKey: {
              get: () => ({
                data: { input: 'Raw input from the agent.', output: 'Raw output from the agent.' },
              }),
            },
          },
        },
      },
    },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' as const }) } },
  },
})
const api = {
  get start() {
    return fake.console.externalAgents.byAgentId.tests.post
  },
  get trace() {
    return fake.console.externalAgentInvocations.byInvocationId.trace.get
  },
  get raw() {
    return fake.console.externalAgentInvocations.byInvocationId.trace.steps.byStepKey.get
  },
}
function step(key: string, name: string, parent: string | null = null): ExternalTraceStepResponse {
  return {
    key,
    name,
    resolved_parent_key: parent,
    parent_step_id: null,
    kind: 'tool',
    trace_path: ['trace'],
    trace_id: 'trace',
    step_id: 'repeated-remote-id',
    started_at: null,
    ended_at: null,
    duration_seconds: null,
    status: null,
    error: null,
    total_tokens: null,
  }
}
function trace(
  steps: ExternalTraceStepResponse[],
  next: number | null = null,
  revision = 1,
): ExternalTraceResponse {
  return {
    invocation_id: testResult().invocation_id,
    state: 'received',
    revision,
    received_steps: 2,
    steps,
    next_offset: next,
    diagnostics: [],
  }
}
const panel = () => page.getByRole('dialog', { name: 'Test agent', exact: true })
const tracePanel = () => panel().getByRole('tabpanel', { name: 'Tracing', exact: true })
const waitingMessage = () =>
  tracePanel().getByText('Waiting for the agent response', { exact: true })
async function openAndRun() {
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await panel().getByRole('textbox', { name: 'Task', exact: true }).fill('Review the contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
}
async function openTrace() {
  await openAndRun()
  await expect
    .element(panel().getByRole('status').getByText('Success', { exact: true }))
    .toBeVisible()
  expect(api.trace).not.toHaveBeenCalled()
  await panel().getByRole('tab', { name: 'Tracing', exact: true }).click()
}
waitForTestPageLeave(() => fake.console.externalAgentTests.leavePage.post)

beforeEach(({ onTestFinished }) => {
  onTestFinished(() => toast.dismiss())
})

it('keeps a fixed trace revision across pages, uses opaque keys for duplicate remote IDs and loads Raw only on expansion', async () => {
  api.trace
    .mockResolvedValueOnce(trace([step('root-key', 'Root step')], 1))
    .mockResolvedValue(trace([step('child-key', 'Child step', 'root-key')]))
  await renderTestPanel(testOverview(true))
  await openTrace()
  const root = panel().getByRole('button', { name: /Root step/ })
  await expect.element(root).toBeVisible()
  expect(api.raw).not.toHaveBeenCalled()
  await panel().getByRole('button', { name: 'Load More', exact: true }).click()
  await expect.element(panel().getByRole('button', { name: /Child step/ })).toBeVisible()
  expect(api.trace.mock.calls[1]![0].query).toMatchObject({ offset: 1, revision: 1 })
  await root.click()
  await expect.element(panel().getByText(/Raw input from the agent\./)).toBeVisible()
  expect(api.raw.mock.calls[0]![0].params.step_key).toBe('root-key')
  expect(api.trace).toHaveBeenCalledTimes(2)
})

it('discards old trace pages and reloads from offset zero after a snapshot conflict', async () => {
  api.trace
    .mockResolvedValueOnce(trace([step('old-key', 'Old snapshot')], 1, 1))
    .mockRejectedValueOnce(
      new ORPCError('CONFLICT', { status: 409, message: 'Trace snapshot changed.' }),
    )
    .mockResolvedValue(trace([step('new-key', 'Current snapshot')], null, 2))
  await renderTestPanel(testOverview(true))
  await openTrace()
  await expect.element(panel().getByRole('button', { name: /Old snapshot/ })).toBeVisible()
  await panel().getByRole('button', { name: 'Load More', exact: true }).click()
  await expect.element(panel().getByRole('button', { name: /Current snapshot/ })).toBeVisible()
  await expect
    .element(panel().getByRole('button', { name: /Old snapshot/ }))
    .not.toBeInTheDocument()
  expect(api.trace.mock.calls[2]![0].query).toMatchObject({ offset: 0 })
  expect(api.trace.mock.calls[2]![0].query?.revision).toBeUndefined()
})

it('stops polling once multiple trace pages have been loaded', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  api.trace
    .mockResolvedValueOnce({ ...trace([step('first', 'First step')], 1), state: 'collecting' })
    .mockResolvedValueOnce({ ...trace([step('next', 'Next step')]), state: 'collecting' })
  await renderTestPanel(testOverview(true))
  await openTrace()
  await panel().getByRole('button', { name: 'Load More', exact: true }).click()
  await expect.element(panel().getByRole('button', { name: /Next step/ })).toBeVisible()
  await vi.advanceTimersByTimeAsync(10_000)
  expect(api.trace).toHaveBeenCalledTimes(2)
})

it('shows trace loading while the test is starting', async () => {
  const start = hold(api.start)
  await renderTestPanel(testOverview(true))
  await openAndRun()
  await start.arrived
  await expect.element(waitingMessage()).toBeVisible()
  expect(api.trace).not.toHaveBeenCalled()
  start.release()
  await expect.element(panel().getByText('Result supplied by the agent.')).toBeVisible()
})

it('keeps loading while the trace is collecting and shows steps when they arrive', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  api.start.mockResolvedValueOnce(testResult('waiting'))
  api.trace.mockResolvedValueOnce({ ...trace([]), state: 'collecting', received_steps: 0 })
  const next = hold(api.trace)
  await renderTestPanel(testOverview(true))
  await openAndRun()
  await expect
    .element(panel().getByRole('button', { name: 'Stop test', exact: true }))
    .toBeEnabled()
  await expect
    .poll(async () => {
      await vi.advanceTimersByTimeAsync(2_000)
      return api.trace.mock.calls.length
    })
    .toBe(2)
  await expect.element(waitingMessage()).toBeVisible()
  await expect.element(tracePanel().getByRole('progressbar')).not.toBeInTheDocument()
  await expect
    .element(tracePanel().getByText('No trace received yet', { exact: true }))
    .not.toBeInTheDocument()

  next.resolve(trace([step('root-key', 'Root step')], null, 2))
  await expect.element(tracePanel().getByRole('button', { name: /Root step/ })).toBeVisible()
  await expect.element(waitingMessage()).not.toBeInTheDocument()
})

it('keeps trace loading visible and reports an unavailable trace without retrying a head conflict', async () => {
  const pending = createDeferred<ExternalTraceResponse>()
  api.trace.mockReturnValue(pending.promise)
  await renderTestPanel(testOverview(true))
  await openTrace()
  await expect
    .element(panel().getByText('Waiting for the agent response', { exact: true }))
    .toBeVisible()
  pending.reject(new ORPCError('CONFLICT', { status: 409, message: 'Trace revision changed.' }))
  await expect
    .element(panel().getByText('Trace data is unavailable.', { exact: true }))
    .toBeVisible()
  expect(api.trace).toHaveBeenCalledTimes(1)
  await expect.element(panel().getByRole('alert')).not.toBeInTheDocument()
  await expect
    .element(panel().getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(panel().getByText('No trace received yet', { exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(panel().getByText('The agent returned an empty trace.', { exact: true }))
    .not.toBeInTheDocument()
})

it('keeps Raw loading visible and removes the extra failed-query message and Retry action', async () => {
  const pending = createDeferred<{ data: Record<string, unknown> }>()
  api.trace.mockResolvedValue(trace([step('root-key', 'Root step')]))
  api.raw.mockReturnValue(pending.promise)
  await renderTestPanel(testOverview(true))
  await openTrace()
  await panel()
    .getByRole('button', { name: /Root step/ })
    .click()
  await expect
    .element(panel().getByText('Waiting for the agent response', { exact: true }))
    .toBeVisible()
  pending.reject(
    new ORPCError('INTERNAL_SERVER_ERROR', { status: 500, message: 'Raw query failed.' }),
  )
  await expect.element(panel().getByText('Raw data', { exact: true })).not.toBeInTheDocument()
  await expect
    .element(panel().getByText('Raw query failed.', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(panel().getByRole('alert')).not.toBeInTheDocument()
  await expect
    .element(panel().getByRole('button', { name: 'Retry', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(panel().getByRole('button', { name: /Root step/ })).toBeVisible()
})
