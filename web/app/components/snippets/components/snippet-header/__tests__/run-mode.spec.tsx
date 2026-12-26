import type { EventEmitterValue } from '@/context/event-emitter'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  baseRunningData,
  renderWorkflowComponent,
} from '@/app/components/workflow/__tests__/workflow-test-env'
import { EVENT_WORKFLOW_STOP } from '@/app/components/workflow/variable-inspect/types'
import { EventEmitter, EventEmitterContext } from '@/context/event-emitter'
import { ContextSelectorProvider } from '@/context/selector-provider'
import RunMode from '../run-mode'

const workflowHookMocks = vi.hoisted(() => ({
  handleWorkflowStartRunInWorkflow: vi.fn(),
  handleStopRun: vi.fn(),
}))

const renderRunMode = (text?: string, workflowRunningData?: ReturnType<typeof baseRunningData>) => {
  const eventEmitter = new EventEmitter<EventEmitterValue>()
  const view = renderWorkflowComponent(
    <ContextSelectorProvider context={EventEmitterContext} value={{ eventEmitter }}>
      <RunMode text={text} />
    </ContextSelectorProvider>,
    {
      initialStoreState: { workflowRunningData },
      // Start and stop come from the snippet hooks through the hooks store.
      hooksStoreProps: {
        handleWorkflowStartRunInWorkflow: workflowHookMocks.handleWorkflowStartRunInWorkflow,
        handleStopRun: workflowHookMocks.handleStopRun,
      },
    },
  )
  return { ...view, eventEmitter }
}

describe('RunMode', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should start a snippet test run when idle', async () => {
    const user = userEvent.setup()

    const { eventEmitter } = renderRunMode('Run snippet')
    act(() => {
      eventEmitter.emit({ type: 'unrelated-event' })
      eventEmitter.emit('plain-message')
    })

    await user.click(screen.getByRole('button', { name: /Run snippet/i }))

    expect(workflowHookMocks.handleWorkflowStartRunInWorkflow).toHaveBeenCalledTimes(1)
    expect(workflowHookMocks.handleStopRun).not.toHaveBeenCalled()
  })

  it('should stop the running workflow from the stop button and workflow stop event', async () => {
    const user = userEvent.setup()

    const { eventEmitter } = renderRunMode(undefined, baseRunningData())

    expect(screen.getByRole('button', { name: /workflow\.common\.running/i })).toBeDisabled()

    await user.click(
      screen.getByRole('button', { name: /workflowDebug\.debug\.variableInspect\.trigger\.stop/i }),
    )

    expect(workflowHookMocks.handleStopRun).toHaveBeenCalledWith('task-1')

    act(() => eventEmitter.emit({ type: EVENT_WORKFLOW_STOP }))

    expect(workflowHookMocks.handleStopRun).toHaveBeenCalledTimes(2)
  })

  it('should stop with an empty task id when running data has no task id', async () => {
    const user = userEvent.setup()

    renderRunMode(undefined, baseRunningData({ task_id: undefined }))

    await user.click(
      screen.getByRole('button', { name: /workflowDebug\.debug\.variableInspect\.trigger\.stop/i }),
    )

    expect(workflowHookMocks.handleStopRun).toHaveBeenCalledWith('')
  })
})
