import type { ComponentProps } from 'react'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowComponent as render } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createHttpError } from '@/service/http-error'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedAppDslVersion, seedSystemFeatures } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import LastRun from '../index'

const lastRun = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get': lastRun,
    }),
  }
})

const result = createNodeTracing({
  outputs: { answer: 'Saved answer' },
  execution_metadata: { total_tokens: 9, total_price: 0, currency: 'USD' },
})
const props = {
  nodeId: 'node-1',
  canSingleRun: true,
  isRunAfterSingleRun: true,
  updateNodeRunningStatus: vi.fn(),
  onSingleRunClicked: vi.fn(),
}
const setup = (
  overrides: Partial<ComponentProps<typeof LastRun>> = {},
  queryClient?: ReturnType<typeof createTestQueryClient>,
) =>
  render(<LastRun {...props} {...overrides} />, {
    resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
    queryClient,
  })
let visibilityState = 'visible'
const originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState')
beforeEach(() => {
  lastRun.mockResolvedValue(result)
  visibilityState = 'visible'
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => visibilityState,
  })
})
afterEach(() => {
  if (originalVisibility) Object.defineProperty(document, 'visibilityState', originalVisibility)
  else Reflect.deleteProperty(document, 'visibilityState')
})
const changeVisibility = (value: string) =>
  act(() => {
    visibilityState = value
    document.dispatchEvent(new Event('visibilitychange'))
  })

it('waits for the selected node last run before showing its saved output', async () => {
  const pending = createDeferred<typeof result>()
  lastRun.mockReturnValue(pending.promise)
  setup({ isRunAfterSingleRun: false })
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
  await act(async () => pending.resolve(result))
  expect(await screen.findByDisplayValue(/Saved answer/)).toHaveAttribute('readonly')
  expect(lastRun).toHaveBeenCalledWith({ params: { app_id: 'app-1', node_id: 'node-1' } })
})

it('shows the actual running status before the single run completes', () => {
  setup({ runningStatus: NodeRunningStatus.Running })
  expect(screen.getByRole('status')).toHaveTextContent('appLog.status.running')
  expect(lastRun).not.toHaveBeenCalled()
})

it.each([200, 404])(
  'shows the native Agent response while last-run returns stale or missing data (%i)',
  async (status) => {
    if (status === 404)
      lastRun.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
    else lastRun.mockResolvedValue({ ...result, id: 'older', created_at: 10 })
    const singleRunResult = createNodeTracing({
      id: 'current',
      created_at: 20,
      status: NodeRunningStatus.Succeeded,
      outputs: { answer: 'Current answer' },
    })
    const queryClient = createTestQueryClient()
    seedSystemFeatures(queryClient)
    seedAppDslVersion(queryClient)
    seedAccountProfileQuery(queryClient)
    setup(
      { isNativeAgent: true, runningStatus: NodeRunningStatus.Succeeded, singleRunResult },
      queryClient,
    )

    await waitFor(() => expect(lastRun).toHaveBeenCalledOnce())
    await waitFor(() => expect(queryClient.isFetching()).toBe(0))
    expect(await screen.findByDisplayValue(/Current answer/)).toBeInTheDocument()
    expect(screen.queryByDisplayValue(/Saved answer/)).not.toBeInTheDocument()
  },
)

it('uses a genuinely newer saved execution after a native Agent single run', async () => {
  lastRun.mockResolvedValue({ ...result, id: 'newer', created_at: 30 })
  const singleRunResult = createNodeTracing({
    id: 'current',
    created_at: 20,
    status: NodeRunningStatus.Succeeded,
    outputs: { answer: 'Current answer' },
  })
  setup({ isNativeAgent: true, runningStatus: NodeRunningStatus.Succeeded, singleRunResult })

  expect(await screen.findByDisplayValue(/Saved answer/)).toBeInTheDocument()
  expect(screen.queryByDisplayValue(/Current answer/)).not.toBeInTheDocument()
})

it('keeps the accepted single-run result when Last Run returns a different agent', async () => {
  const staleExecution = {
    ...result,
    id: 'previous-agent-execution',
    created_at: 3,
    execution_metadata: { agent_log: { agent_id: 'previous-agent' } },
  }
  const pending = createDeferred<typeof staleExecution>()
  lastRun.mockReturnValue(pending.promise)
  setup({
    externalAgentId: 'current-agent',
    externalBindingEpoch: '00000000-07d1-7000-8000-000000000000',
    runningStatus: NodeRunningStatus.Succeeded,
    singleRunResult: createNodeTracing({
      id: 'accepted-current-execution',
      status: NodeRunningStatus.Succeeded,
      created_at: 2,
      outputs: { answer: 'Current answer' },
    }),
  })

  await act(async () => pending.resolve(staleExecution))
  expect(await screen.findByDisplayValue(/Current answer/)).toBeInTheDocument()
  expect(screen.queryByDisplayValue(/Saved answer/)).not.toBeInTheDocument()
})

const setupWithErrorToasts = () => {
  const errorToast = vi.spyOn(toast, 'error')
  const queryClient = createTestQueryClient(undefined, { caches: createErrorToastCaches() })
  seedSystemFeatures(queryClient)
  seedAppDslVersion(queryClient)
  seedAccountProfileQuery(queryClient)
  render(<LastRun {...props} isRunAfterSingleRun={false} />, {
    resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
    queryClient,
  })
  return { errorToast }
}

it('offers single run for a missing last run without reporting an error', async () => {
  lastRun.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
  const user = userEvent.setup()
  const { errorToast } = setupWithErrorToasts()
  await user.click(
    await screen.findByRole('button', { name: 'workflowDebug.debug.noData.runThisNode' }),
  )
  expect(props.onSingleRunClicked).toHaveBeenCalledOnce()
  expect(errorToast).not.toHaveBeenCalled()
})

it('reports a last run that fails to load', async () => {
  lastRun.mockRejectedValue(
    createHttpError(
      { status: 500, statusText: '', headers: new Headers() },
      { message: 'Run history unavailable' },
    ),
  )
  const { errorToast } = setupWithErrorToasts()
  await vi.waitFor(() =>
    expect(errorToast).toHaveBeenCalledExactlyOnceWith('Run history unavailable'),
  )
})

it('shows saved execution data while paused overrides its completed status', async () => {
  setup({ runningStatus: NodeRunningStatus.Succeeded, isPaused: true })
  expect(await screen.findByDisplayValue(/Saved answer/)).toHaveAttribute('readonly')
  const status = screen.getByRole('status')
  expect(status).toHaveTextContent('appLog.status.stopped')
  expect(status).toHaveTextContent('agentRoster.external.overview.testRun.tokens:{"value":"9"}')
})

it('respects a stopped single-run status', () => {
  setup({ runningStatus: NodeRunningStatus.Stopped })
  expect(screen.getByRole('status')).toHaveTextContent('appLog.status.stopped')
})

it('restores a completed status after hiding the page loses transient canvas state', async () => {
  function Scenario({ status }: { status: NodeRunningStatus }) {
    const [restoredStatus, setRestoredStatus] = useState<NodeRunningStatus>()
    return (
      <>
        <output aria-label="Restored node status">{restoredStatus}</output>
        <LastRun {...props} runningStatus={status} updateNodeRunningStatus={setRestoredStatus} />
      </>
    )
  }
  const { rerender } = render(<Scenario status={NodeRunningStatus.Running} />, {
    resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
  })
  rerender(<Scenario status={NodeRunningStatus.Succeeded} />)
  expect(await screen.findByDisplayValue(/Saved answer/)).toBeInTheDocument()
  changeVisibility('hidden')
  rerender(<Scenario status={NodeRunningStatus.NotStart} />)
  expect(screen.getByRole('status', { name: 'Restored node status' })).toBeEmptyDOMElement()
  changeVisibility('visible')
  expect(screen.getByRole('status', { name: 'Restored node status' })).toHaveTextContent(
    'succeeded',
  )
  expect(screen.getByDisplayValue(/Saved answer/)).toBeInTheDocument()
})

it('keeps a blocked missing-run action keyboard accessible and restores running after configuration', async () => {
  lastRun.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
  const user = userEvent.setup()
  const { rerender } = setup({
    isRunAfterSingleRun: false,
    singleRunDisabledReason: 'workflow.panel.configureTestRunConnection',
  })
  const action = await screen.findByRole('button', {
    name: 'workflowDebug.debug.noData.runThisNode',
  })
  expect(action).toHaveAttribute('aria-disabled', 'true')
  await user.tab()
  expect(action).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(
    await screen.findByRole('dialog', { name: 'workflowDebug.debug.noData.runThisNode' }),
  ).toBeVisible()
  expect(screen.getByText('workflow.panel.configureTestRunConnection')).toBeVisible()
  expect(props.onSingleRunClicked).not.toHaveBeenCalled()

  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  rerender(<LastRun {...props} isRunAfterSingleRun={false} />)
  const configuredAction = screen.getByRole('button', {
    name: 'workflowDebug.debug.noData.runThisNode',
  })
  expect(configuredAction).not.toHaveAttribute('aria-disabled', 'true')
  await user.click(configuredAction)
  expect(props.onSingleRunClicked).toHaveBeenCalledOnce()
})

it.each([BlockEnum.Iteration, BlockEnum.Loop])(
  'opens child logs for a completed %s single run (issue #46165)',
  async (nodeType) => {
    const user = userEvent.setup()
    const onShowDetails = vi.fn()
    const details = [[createNodeTracing({ id: 'child-execution' })]]
    const durationMap = { 0: 1.25 }
    lastRun.mockResolvedValue({
      ...result,
      node_id: 'node-1',
      node_type: nodeType,
      status: NodeRunningStatus.Succeeded,
    })
    setup({
      runningStatus: NodeRunningStatus.Succeeded,
      nodeInfo: createNodeTracing({
        node_id: 'node-1',
        node_type: nodeType,
        status: NodeRunningStatus.Succeeded,
        details,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          ...(nodeType === BlockEnum.Iteration
            ? { iteration_duration_map: durationMap }
            : { loop_duration_map: durationMap }),
        },
      }),
      handleShowIterationResultList: onShowDetails,
      handleShowLoopResultList: onShowDetails,
    })

    await user.click(
      await screen.findByRole('button', {
        name: new RegExp(`nodes\\.${nodeType}\\.${nodeType}s`),
      }),
    )
    const expectedArgs =
      nodeType === BlockEnum.Iteration ? [details, durationMap] : [details, durationMap, {}]
    expect(onShowDetails).toHaveBeenCalledExactlyOnceWith(...expectedArgs)
  },
)
