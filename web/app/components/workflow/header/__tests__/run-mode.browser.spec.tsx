import type { WorkflowProviderOptions } from '../../__tests__/workflow-test-providers'
import type { TestRunOptions } from '../test-run-menu.types'
import { createContext, use } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import {
  createStoresFromOptions,
  createWorkflowWrapper,
} from '../../__tests__/workflow-test-providers'
import { fullWorkflowAccessControl } from '../../hooks-store/store'
import { WorkflowRunningStatus } from '../../types'
import RunMode from '../run-mode'
import { TriggerType } from '../test-run-menu.types'

const { discovery, start, schedule, runAll, stop } = vi.hoisted(() => ({
  discovery: vi.fn(),
  start: vi.fn(),
  schedule: vi.fn(),
  runAll: vi.fn(),
  stop: vi.fn(),
}))

const downstreamWarning = {
  id: 'downstream-node',
  title: 'Send report',
  errorMessages: ['Select an email connection'],
}

const ValidationContext = createContext({
  hasValidationErrors: true,
  warningNodes: [downstreamWarning],
})

// Constant values keep the Context `value` prop stable across re-renders.
const withValidationErrors = { hasValidationErrors: true, warningNodes: [downstreamWarning] }
const withoutValidationErrors = { hasValidationErrors: false, warningNodes: [] }

// Graph validation and trigger discovery own separate suites; the menu and keyboard integration stay real.
// boundary: injects graph validation results while leaving the run menu and keyboard handling real.
vi.mock('../../hooks/use-checklist', () => ({
  useWorkflowRunValidation: () => use(ValidationContext),
}))
// boundary: injects trigger discovery results without starting discovery from the run menu.
vi.mock('../../hooks/use-dynamic-test-run-options', () => ({
  useDynamicTestRunOptions: discovery,
}))
// boundary: keeps run mode selection independent of analytics.
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))

const userInput = {
  id: 'start',
  type: TriggerType.UserInput,
  name: 'User input',
  nodeId: 'start-node',
  icon: null,
  enabled: true,
}

async function setup(initialStoreState: WorkflowProviderOptions['initialStoreState'] = {}) {
  const stores = createStoresFromOptions({
    initialStoreState,
    hooksStoreProps: {
      accessControl: fullWorkflowAccessControl,
      handleWorkflowStartRunInWorkflow: start,
      handleWorkflowTriggerScheduleRunInWorkflow: schedule,
      handleWorkflowRunAllTriggersInWorkflow: runAll,
      handleStopRun: stop,
    },
  })
  const Wrapper = createWorkflowWrapper(stores)
  const view = (hasValidationErrors: boolean) => (
    <ValidationContext value={hasValidationErrors ? withValidationErrors : withoutValidationErrors}>
      <Wrapper>
        <RunMode />
      </Wrapper>
    </ValidationContext>
  )
  const screen = await render(view(true))
  return { ...screen, resolveErrors: () => screen.rerender(view(false)) }
}

beforeEach(() => {
  discovery.mockReturnValue({ userInput, triggers: [] } satisfies TestRunOptions)
  onTestFinished(guardUnexpectedFetch())
})

it('explains why keyboard activation and the shortcut are blocked until checklist errors are resolved', async () => {
  const screen = await setup()
  const run = screen.getByRole('button', { name: /workflow.common.run/ })
  await expect.element(run).toHaveAttribute('aria-disabled', 'true')
  await userEvent.keyboard('{Tab}')
  await expect.element(run).toHaveFocus()
  await expect.element(page.getByRole('tooltip')).toMatchTextContent(/Select an email connection/)
  await expect.element(run).toHaveAccessibleDescription('Send report Select an email connection')
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard('{Alt>}r{/Alt}')
  expect(start).not.toHaveBeenCalled()
  await expect.element(page.getByRole('menu')).not.toBeInTheDocument()

  await screen.resolveErrors()
  await expect.element(run).toBeEnabled()
  await run.click()
  expect(start).toHaveBeenCalledOnce()
})

it('keeps trigger and run-all actions inaccessible until downstream validation passes', async () => {
  discovery.mockReturnValue({
    userInput,
    triggers: [
      {
        id: 'schedule',
        type: TriggerType.Schedule,
        name: 'Daily schedule',
        nodeId: 'schedule-node',
        icon: null,
        enabled: true,
      },
    ],
    runAll: {
      id: 'all',
      type: TriggerType.All,
      name: 'All triggers',
      relatedNodeIds: ['schedule-node'],
      icon: null,
      enabled: true,
    },
  } satisfies TestRunOptions)
  const screen = await setup()
  await expect
    .element(screen.getByRole('button', { name: /workflow.common.run/ }))
    .toHaveAttribute('aria-disabled', 'true')
  await userEvent.keyboard('{Alt>}r{/Alt}')
  await expect.element(page.getByRole('menu')).not.toBeInTheDocument()
  expect(schedule).not.toHaveBeenCalled()
  expect(runAll).not.toHaveBeenCalled()

  await screen.resolveErrors()
  await userEvent.keyboard('{Alt>}r{/Alt}')
  await expect.element(page.getByRole('menu')).toBeVisible()
  await page.getByRole('menuitem', { name: /Daily schedule/ }).click()
  expect(schedule).toHaveBeenCalledExactlyOnceWith('schedule-node')
  await screen.getByRole('button', { name: /workflow.common.run/ }).click()
  await expect.element(page.getByRole('menu')).toBeVisible()
  await page.getByRole('menuitem', { name: /All triggers/ }).click()
  expect(runAll).toHaveBeenCalledExactlyOnceWith(['schedule-node'])
})

it.each([
  { status: WorkflowRunningStatus.Running },
  { status: WorkflowRunningStatus.Paused, external_wait: true },
])('keeps Stop available with validation errors during an active $status run', async (result) => {
  const screen = await setup({
    workflowRunningData: {
      task_id: 'task-1',
      result: {
        inputs_truncated: false,
        process_data_truncated: false,
        outputs_truncated: false,
        ...result,
      },
    },
  })
  await screen
    .getByRole('button', {
      name: 'workflowDebug.debug.variableInspect.trigger.stop',
    })
    .click()
  expect(stop).toHaveBeenCalledExactlyOnceWith('task-1')
})

it('keeps the existing run control while waiting for human input', async () => {
  const screen = await setup({
    workflowRunningData: {
      task_id: 'task-1',
      result: {
        status: WorkflowRunningStatus.Paused,
        human_input_wait: true,
        inputs_truncated: false,
        process_data_truncated: false,
        outputs_truncated: false,
      },
    },
  })
  await expect.element(screen.getByRole('button', { name: /workflow.common.run/ })).toBeVisible()
  await expect
    .element(
      screen.getByRole('button', { name: 'workflowDebug.debug.variableInspect.trigger.stop' }),
    )
    .not.toBeInTheDocument()
})
