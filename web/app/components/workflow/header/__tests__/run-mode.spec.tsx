import type { TestRunOptions } from '../test-run-menu.types'
import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import {
  baseRunningData,
  renderWorkflowComponent as renderWithStores,
} from '../../__tests__/workflow-test-env'
import { fullWorkflowAccessControl } from '../../hooks-store/store'
import { WorkflowRunningStatus } from '../../types'
import RunMode from '../run-mode'
import { TriggerType } from '../test-run-menu.types'

const mockHandleWorkflowStartRunInWorkflow = vi.fn()
const mockHandleWorkflowTriggerScheduleRunInWorkflow = vi.fn()
const mockHandleWorkflowTriggerWebhookRunInWorkflow = vi.fn()
const mockHandleWorkflowTriggerPluginRunInWorkflow = vi.fn()
const mockHandleWorkflowRunAllTriggersInWorkflow = vi.fn()
const mockHandleStopRun = vi.fn()
const mockUseWorkflowRunValidation = vi.fn()
let mockWarningNodes: Array<{ id: string; title?: string; errorMessages: string[] }> = []
let mockIsValidationPending = false
let mockHasValidationLoadError = false
const mockRetryValidation = vi.fn()
let mockDynamicOptions: TestRunOptions

vi.mock('../../hooks/use-checklist', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../hooks/use-checklist')>()

  return {
    ...actual,
    useWorkflowRunValidation: () => {
      mockUseWorkflowRunValidation()
      return {
        warningNodes: mockWarningNodes,
        hasValidationErrors: mockWarningNodes.length > 0,
        isValidationPending: mockIsValidationPending,
        hasValidationLoadError: mockHasValidationLoadError,
        retryValidation: mockRetryValidation,
      }
    },
  }
})

// Start and stop handlers reach RunMode through the hooks store, exactly as the app wires them.
const renderWorkflowComponent = (...[ui, options]: Parameters<typeof renderWithStores>) =>
  renderWithStores(ui, {
    ...options,
    hooksStoreProps: {
      handleWorkflowStartRunInWorkflow: mockHandleWorkflowStartRunInWorkflow,
      handleWorkflowTriggerScheduleRunInWorkflow: mockHandleWorkflowTriggerScheduleRunInWorkflow,
      handleWorkflowTriggerWebhookRunInWorkflow: mockHandleWorkflowTriggerWebhookRunInWorkflow,
      handleWorkflowTriggerPluginRunInWorkflow: mockHandleWorkflowTriggerPluginRunInWorkflow,
      handleWorkflowRunAllTriggersInWorkflow: mockHandleWorkflowRunAllTriggersInWorkflow,
      handleStopRun: mockHandleStopRun,
      ...options?.hooksStoreProps,
    },
  })

// Checklist validation and trigger discovery derive from the graph and have their own suites.
vi.mock('../../hooks/use-dynamic-test-run-options', () => ({
  useDynamicTestRunOptions: () => mockDynamicOptions,
}))
vi.mock('@/app/components/base/amplitude/utils', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/app/components/base/amplitude/utils')>()),
  trackEvent: vi.fn(),
}))

beforeEach(() => {
  vi.clearAllMocks()
  mockWarningNodes = []
  mockIsValidationPending = false
  mockHasValidationLoadError = false
  mockDynamicOptions = {
    userInput: {
      id: 'start',
      type: TriggerType.UserInput,
      name: 'User input',
      nodeId: 'start-node',
      icon: null,
      enabled: true,
    },
    triggers: [],
  }
})

it('starts the sole user-input option from the real run button', async () => {
  const user = userEvent.setup()
  renderWorkflowComponent(<RunMode />)
  await user.click(screen.getByRole('button', { name: /workflow.common.run/ }))
  expect(mockHandleWorkflowStartRunInWorkflow).toHaveBeenCalledOnce()
  expect(trackEvent).toHaveBeenCalledWith('app_start_action_time', { action_type: 'user_input' })
})

it.each([false, true])('stops the active task while listening=%s', async (isListening) => {
  const user = userEvent.setup()
  renderWorkflowComponent(<RunMode />, {
    initialStoreState: { workflowRunningData: baseRunningData(), isListening },
  })
  expect(screen.getByRole('button', { name: isListening ? /listening/ : /running/ })).toBeDisabled()
  await user.click(
    screen.getByRole('button', { name: 'workflowDebug.debug.variableInspect.trigger.stop' }),
  )
  expect(mockHandleStopRun).toHaveBeenCalledExactlyOnceWith('task-1')
})

it('opens the real menu with the page shortcut, ignores repeats and inputs, and runs the chosen trigger', async () => {
  const user = userEvent.setup()
  mockDynamicOptions.triggers = [
    {
      id: 'schedule',
      type: TriggerType.Schedule,
      name: 'Daily schedule',
      nodeId: 'schedule-node',
      icon: null,
      enabled: true,
    },
  ]
  const { rerender } = renderWorkflowComponent(
    <>
      <RunMode />
      <input aria-label="Prompt" />
      <button onKeyDown={(event) => event.preventDefault()}>Local control</button>
    </>,
  )
  await user.keyboard('{Alt>}{r>3/}{/Alt}')
  expect(screen.getByRole('menu')).toBeInTheDocument()
  await user.click(screen.getByRole('menuitem', { name: /Daily schedule/ }))
  expect(mockHandleWorkflowTriggerScheduleRunInWorkflow).toHaveBeenCalledExactlyOnceWith(
    'schedule-node',
  )
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  await user.click(screen.getByRole('textbox', { name: 'Prompt' }))
  await user.keyboard('{Alt>}r{/Alt}')
  await user.click(screen.getByRole('button', { name: 'Local control' }))
  await user.keyboard('{Alt>}r{/Alt}')
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  rerender(<RunMode disabled />)
  await user.keyboard('{Alt>}r{/Alt}')
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
})

it('blocks clicks and shortcuts when run permission is denied, including during an active run', async () => {
  const user = userEvent.setup()
  renderWorkflowComponent(<RunMode />, {
    initialStoreState: { workflowRunningData: baseRunningData() },
    hooksStoreProps: { accessControl: { ...fullWorkflowAccessControl, canRun: false } },
  })
  const run = screen.getByRole('button', { name: /workflow.common.run/ })
  expect(run).toBeDisabled()
  await user.click(run)
  await user.keyboard('{Alt>}r{/Alt}')
  expect(
    screen.queryByRole('button', { name: 'workflowDebug.debug.variableInspect.trigger.stop' }),
  ).not.toBeInTheDocument()
  expect(mockHandleWorkflowStartRunInWorkflow).not.toHaveBeenCalled()
  expect(mockHandleStopRun).not.toHaveBeenCalled()
})

it('does not re-render or re-run validation when streaming text chunks arrive, and updates when the run finishes', () => {
  const { store } = renderWorkflowComponent(<RunMode />, {
    initialStoreState: { workflowRunningData: baseRunningData() },
  })
  expect(screen.getByRole('button', { name: /running/ })).toBeDisabled()
  const initialCalls = mockUseWorkflowRunValidation.mock.calls.length

  for (let i = 0; i < 20; i++) {
    act(() => {
      store.getState().setWorkflowRunningData(baseRunningData({ resultText: `chunk-${i}` }))
    })
  }

  expect(mockUseWorkflowRunValidation).toHaveBeenCalledTimes(initialCalls)

  // Positive control: finishing the run must update the rendered controls.
  act(() => {
    store
      .getState()
      .setWorkflowRunningData(
        baseRunningData({ result: { status: WorkflowRunningStatus.Succeeded } }),
      )
  })
  expect(screen.getByRole('button', { name: /workflow.common.run/ })).toBeEnabled()
})

it('disables Test Run with a loading hint instead of an unconnected error while validation catalogs are pending', async () => {
  const user = userEvent.setup()
  mockIsValidationPending = true
  renderWorkflowComponent(<RunMode />)

  const run = screen.getByRole('button', { name: /workflow.common.run/ })
  expect(run).toHaveAttribute('aria-disabled', 'true')
  await user.hover(run)
  expect(await screen.findByRole('tooltip')).toHaveTextContent('common.loading')
  expect(screen.getByRole('tooltip')).not.toHaveTextContent('workflow.common.needConnectTip')
  await user.click(run)
  await user.keyboard('{Alt>}r{/Alt}')
  expect(mockHandleWorkflowStartRunInWorkflow).not.toHaveBeenCalled()
})

it('shows a retry action instead of loading when validation catalogs fail to load', async () => {
  const user = userEvent.setup()
  mockHasValidationLoadError = true
  renderWorkflowComponent(<RunMode />)

  const run = screen.getByRole('button', { name: /workflow.common.run/ })
  expect(run).toHaveAttribute('aria-disabled', 'true')
  await user.hover(run)
  expect(await screen.findByRole('tooltip')).toHaveTextContent('common.operation.retry')
  expect(screen.getByRole('tooltip')).not.toHaveTextContent('common.loading')

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(mockRetryValidation).toHaveBeenCalledOnce()
  expect(mockHandleWorkflowStartRunInWorkflow).not.toHaveBeenCalled()
})

it('keeps the catalog retry action visible when checklist warnings coexist with a catalog load error', async () => {
  const user = userEvent.setup()
  mockWarningNodes = [{ id: 'agent-1', title: 'Agent', errorMessages: ['retry'] }]
  mockHasValidationLoadError = true
  renderWorkflowComponent(<RunMode />)

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(mockRetryValidation).toHaveBeenCalledOnce()
  expect(mockHandleWorkflowStartRunInWorkflow).not.toHaveBeenCalled()
})

it('preserves keyboard focus on Test Run across catalog loading and moves focus from Retry after recovery', async () => {
  const user = userEvent.setup()
  mockIsValidationPending = true
  const { rerender } = renderWorkflowComponent(<RunMode />)

  const run = screen.getByRole('button', { name: /workflow.common.run/ })
  await user.tab()
  expect(run).toHaveFocus()

  mockIsValidationPending = false
  rerender(<RunMode />)
  expect(screen.getByRole('button', { name: /workflow.common.run/ })).toHaveFocus()

  // Simulate catalog load error -> focus Retry -> activate -> pending keeps Retry mounted -> recovery moves focus to Test Run.
  mockHasValidationLoadError = true
  rerender(<RunMode />)
  const retry = screen.getByRole('button', { name: 'common.operation.retry' })
  act(() => {
    retry.focus()
  })
  expect(retry).toHaveFocus()

  await user.keyboard('{Enter}')
  expect(mockRetryValidation).toHaveBeenCalledOnce()

  mockHasValidationLoadError = false
  mockIsValidationPending = true
  rerender(<RunMode />)
  expect(screen.getByRole('button', { name: 'common.operation.retry' })).toHaveFocus()

  mockIsValidationPending = false
  rerender(<RunMode />)
  expect(screen.queryByRole('button', { name: 'common.operation.retry' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /workflow.common.run/ })).toHaveFocus()
})

it('does not reopen the trigger menu after a catalog refresh closes it', async () => {
  const user = userEvent.setup()
  mockDynamicOptions.triggers = [
    {
      id: 'schedule',
      type: TriggerType.Schedule,
      name: 'Daily schedule',
      nodeId: 'schedule-node',
      icon: null,
      enabled: true,
    },
  ]
  const { rerender } = renderWorkflowComponent(
    <>
      <RunMode />
      <button type="button">Other control</button>
    </>,
  )

  await user.click(screen.getByRole('button', { name: /workflow.common.run/ }))
  expect(screen.getByRole('menu')).toBeInTheDocument()

  mockIsValidationPending = true
  rerender(
    <>
      <RunMode />
      <button type="button">Other control</button>
    </>,
  )
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()

  const otherControl = screen.getByRole('button', { name: 'Other control' })
  act(() => {
    otherControl.focus()
  })
  expect(otherControl).toHaveFocus()

  mockIsValidationPending = false
  rerender(
    <>
      <RunMode />
      <button type="button">Other control</button>
    </>,
  )
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(otherControl).toHaveFocus()
})
