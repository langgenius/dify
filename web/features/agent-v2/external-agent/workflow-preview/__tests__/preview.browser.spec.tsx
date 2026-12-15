import { page, userEvent } from 'vite-plus/test/browser'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import { apiError } from '@/test/fake-api'
import {
  createExternalAgentWorkflowGraph,
  createSerializedWorkflowDraftStorage,
  renderExternalAgentWorkflow,
} from './preview-browser-fixture'
import { setupWorkflowPreviewApi, workflowPreviewAppId } from './workflow-api-fixtures'
import 'reactflow/dist/style.css'

// boundary: use the fixture’s real I18nextProvider resources instead of the global translator double.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

const draftApi = vi.hoisted(() => ({
  save: vi.fn<typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.post>(),
  read: vi.fn<typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.get>(),
  rebind:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.externalAgentBindings.byNodeId.rebind.post
    >(),
}))

setupWorkflowPreviewApi(draftApi)

async function setup(...args: Parameters<typeof renderExternalAgentWorkflow>) {
  const rendered = await renderExternalAgentWorkflow(...args)
  onTestFinished(() => {
    rendered.workflowStore.getState().debouncedSyncWorkflowDraft.cancel?.()
    rendered.queryClient.clear()
  })
  await expect.element(rendered.panel).toBeVisible()
  return rendered
}

async function closeAndReopen(
  panel: ReturnType<typeof page.getByRole>,
  name = 'Contract Review Agent',
) {
  await panel.getByRole('button', { name: 'Close', exact: true }).click()
  await expect.element(panel).not.toBeInTheDocument()
  await page
    .getByRole('region', { name: 'Agent canvas', exact: true })
    .getByText(name, { exact: true })
    .click()
  const reopened = page.getByRole('region', { name: /Node configuration panel$/ })
  await expect.element(reopened).toBeVisible()
  return reopened
}

beforeEach(() => {
  const storage = createSerializedWorkflowDraftStorage()
  draftApi.save.mockImplementation(storage.save)
  draftApi.read.mockImplementation(storage.read)
  draftApi.rebind.mockImplementation(storage.rebind)
})

it('shows the external badge and updates the canvas agent through the change picker without Dify APIs', async () => {
  const { panel, canvas } = await setup()
  await expect.element(panel.getByText('External', { exact: true })).toBeVisible()
  await expect.element(canvas.getByText('External', { exact: true })).toBeVisible()
  await expect
    .element(panel.getByRole('tab', { name: 'SETTINGS', exact: true }))
    .toHaveAttribute('aria-selected', 'true')
  await expect.element(panel.getByRole('button', { name: /Run this step/i })).toBeEnabled()
  await panel.getByRole('button', { name: 'Change', exact: true }).click()
  const picker = page.getByRole('dialog', { name: 'Select an agent', exact: true })
  const replacement = picker.getByRole('button', { name: /Document Review Agent/ })
  await expect.element(replacement).toBeVisible()
  await expect
    .element(picker.getByRole('checkbox', { name: /Also connect/ }))
    .not.toBeInTheDocument()
  await replacement.click()
  const changedPanel = page.getByRole('region', {
    name: 'Document Review Agent Node configuration panel',
    exact: true,
  })
  await expect.element(changedPanel).toBeVisible()
  await expect
    .element(changedPanel.getByRole('textbox', { name: 'Agent task', exact: true }))
    .toHaveTextContent('')
  await expect.element(canvas.getByText('Document Review Agent', { exact: true })).toBeVisible()
  expect(draftApi.rebind).toHaveBeenCalledWith({
    params: { app_id: workflowPreviewAppId, node_id: 'external-agent' },
    body: {
      target_agent_id: '44444444-4444-4444-8444-444444444444',
      expected_hash: 'saved-1',
      include_matching: false,
    },
  })
  expect(draftApi.save.mock.invocationCallOrder[0]).toBeLessThan(
    draftApi.rebind.mock.invocationCallOrder[0]!,
  )
  expect(draftApi.read).not.toHaveBeenCalled()
  await expect
    .element(canvas.getByText('Contract Review Agent', { exact: true }))
    .not.toBeInTheDocument()
  await closeAndReopen(changedPanel, 'Document Review Agent')
})

it('links to localized Cloud docs from the external Agent header and configuration', async () => {
  const { panel } = await setup({
    deploymentEdition: 'CLOUD',
    locale: 'zh-Hans',
    graph: createExternalAgentWorkflowGraph({
      nodeData: { error_strategy: ErrorHandleTypeEnum.failBranch },
    }),
  })
  await expect
    .element(panel.getByRole('link', { name: 'View Docs', exact: true }))
    .toHaveAttribute('href', 'https://docs.dify.ai/zh/cloud/use-dify/nodes/agent#external-agents')

  await panel.getByRole('button', { name: 'Agent task', exact: true }).click()
  await expect
    .element(page.getByRole('link', { name: /External agent task guide/ }))
    .toHaveAttribute('href', 'https://docs.dify.ai/zh/cloud/use-dify/nodes/agent#external-task')

  await panel.getByRole('button', { name: 'External agent wait limit', exact: true }).click()
  const waitLimitHelp = page.getByRole('dialog', { name: 'External agent wait limit', exact: true })
  await expect
    .element(waitLimitHelp.getByRole('link', { name: /Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/zh/cloud/use-dify/nodes/agent#external-time-limits',
    )
  await userEvent.keyboard('{Escape}')
  await expect.element(waitLimitHelp).not.toBeInTheDocument()

  await expect
    .element(panel.getByText('Go to the canvas to customize the fail branch logic.'))
    .toBeVisible()
  await expect.element(panel.getByRole('link', { name: /Learn more/i })).not.toBeInTheDocument()
  await panel.getByRole('button', { name: 'Fail Branch', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^None/ }).click()
  await expect.element(panel.getByRole('button', { name: 'None', exact: true })).toBeVisible()
  await panel.getByRole('button', { name: 'Error Handling', exact: true }).last().click()
  const errorHelp = page.getByRole('dialog', { name: 'Error Handling', exact: true })
  await expect
    .element(errorHelp.getByRole('link', { name: /Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/zh/cloud/use-dify/build/predefined-error-handling-logic',
    )
})

it('keeps the current binding and author edits when rebind conflicts after saving the latest draft', async () => {
  const { panel, canvas } = await setup()
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  await task.fill('Keep these instructions when the binding conflicts.')
  draftApi.rebind.mockImplementationOnce(() => {
    throw apiError({ status: 409, message: 'Draft changed' })
  })
  await panel.getByRole('button', { name: 'Change', exact: true }).click()
  await page.getByRole('button', { name: /^Document Review Agent/ }).click()
  await expect
    .element(panel.getByRole('alert'))
    .toHaveTextContent('Could not change the agent. Your task and settings have been kept.')
  await userEvent.keyboard('{Escape}')
  await expect
    .element(task)
    .toHaveTextContent('Keep these instructions when the binding conflicts.')
  await expect.element(canvas.getByText('Contract Review Agent', { exact: true })).toBeVisible()
  expect(draftApi.rebind).toHaveBeenCalledTimes(1)
  expect(draftApi.save.mock.calls.at(-1)?.[0].body.graph).toMatchObject({
    nodes: expect.arrayContaining([
      expect.objectContaining({
        id: 'external-agent',
        data: expect.objectContaining({
          agent_task: 'Keep these instructions when the binding conflicts.',
          agent_binding: expect.objectContaining({
            agent_id: '22222222-2222-4222-8222-222222222222',
          }),
        }),
      }),
    ]),
  })
})

it('starts with an empty task and retains edits when closing and reopening the node', async () => {
  const { panel } = await setup()
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  await expect.element(task).toHaveTextContent('')
  await task.fill('Review the renewal terms and highlight unusual liability clauses. ')
  await userEvent.keyboard('/')
  await page
    .getByRole('listbox', { name: 'Typeahead menu', exact: true })
    .getByText('contract_text', { exact: true })
    .click()
  await expect.element(task.getByText('contract_text', { exact: true })).toBeVisible()
  await userEvent.tab()
  const reopened = await closeAndReopen(panel)
  await expect
    .element(reopened.getByRole('textbox', { name: 'Agent task', exact: true }))
    .toMatchTextContent('Review the renewal terms and highlight unusual liability clauses.')
  await expect
    .element(
      reopened
        .getByRole('textbox', { name: 'Agent task', exact: true })
        .getByText('contract_text', { exact: true }),
    )
    .toBeVisible()
})

it('defaults to None and retains edited error handling and wait limit settings', async () => {
  const { panel } = await setup()
  const errorHandling = panel.getByRole('button', { name: 'None', exact: true })
  await expect.element(errorHandling).toBeVisible()
  const enabled = panel.getByRole('switch', { name: 'External agent wait limit', exact: true })
  const minutes = panel.getByRole('textbox', { name: 'Wait limit', exact: true })
  await expect.element(enabled).toBeChecked()
  await expect.element(minutes).toHaveValue('10')
  await minutes.fill('25')
  await userEvent.tab()
  await expect
    .element(panel.getByRole('slider', { name: 'Wait limit', exact: true }))
    .toHaveAttribute('aria-valuenow', '25')
  await enabled.click()
  await expect.element(enabled).not.toBeChecked()
  await enabled.click()
  await expect.element(minutes).toHaveValue('25')
  await errorHandling.click()
  await page.getByRole('menuitemradio', { name: /^Fail Branch/ }).click()
  const reopened = await closeAndReopen(panel)
  await expect
    .element(reopened.getByRole('textbox', { name: 'Wait limit', exact: true }))
    .toHaveValue('25')
  await expect
    .element(reopened.getByRole('button', { name: 'Fail Branch', exact: true }))
    .toBeVisible()
  await expect
    .element(reopened.getByRole('combobox', { name: 'On timeout', exact: true }))
    .toMatchTextContent('End waiting')
})

it('removes only the failure connection when disabling error handling', async () => {
  const { panel, canvas } = await setup({
    graph: createExternalAgentWorkflowGraph({ withErrorBranches: true }),
  })
  for (const name of ['Failure connection', 'Normal connection', 'Unrelated connection']) {
    await expect.element(canvas.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await panel.getByRole('button', { name: 'Fail Branch', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^None/ }).click()
  await expect
    .element(canvas.getByRole('button', { name: 'Failure connection', exact: true }))
    .not.toBeInTheDocument()
  for (const name of ['Normal connection', 'Unrelated connection']) {
    await expect.element(canvas.getByRole('button', { name, exact: true })).toBeVisible()
  }
  const reopened = await closeAndReopen(panel)
  await expect.element(reopened.getByRole('button', { name: 'None', exact: true })).toBeVisible()
})

it('shows each timeout action and retains the cancellation choice through reopening', async () => {
  const { panel } = await setup()
  const timeout = panel.getByRole('combobox', { name: 'On timeout', exact: true })
  await expect.element(timeout).toHaveTextContent('End waiting')
  await expect
    .element(panel.getByRole('textbox', { name: 'Max retries', exact: true }))
    .not.toBeInTheDocument()
  await timeout.click()
  for (const name of ['End waiting', 'Request cancellation', 'Cancel and retry']) {
    await expect.element(page.getByRole('option', { name, exact: true })).toBeVisible()
  }
  await page.getByRole('option', { name: 'Request cancellation', exact: true }).click()
  const help =
    'Request cancellation and wait for confirmation. If the task finishes first, use its result.'
  await expect.element(timeout).toHaveAccessibleDescription(help)
  await expect.element(panel.getByText(help, { exact: true })).toBeVisible()
  await expect
    .element(panel.getByRole('textbox', { name: 'Max retries', exact: true }))
    .not.toBeInTheDocument()
  const reopened = await closeAndReopen(panel)
  await expect
    .element(reopened.getByRole('combobox', { name: 'On timeout', exact: true }))
    .toHaveTextContent('Request cancellation')
  await expect.element(reopened.getByText(help, { exact: true })).toBeVisible()
})

it('retains retry parameters when changing timeout modes, toggling the wait limit, and reopening', async () => {
  const { panel } = await setup()
  const timeout = panel.getByRole('combobox', { name: 'On timeout', exact: true })
  await timeout.click()
  await page.getByRole('option', { name: 'Cancel and retry', exact: true }).click()
  await expect
    .element(
      panel.getByText(
        'Submit a new task only after cancellation is confirmed. Actions and charges may be repeated.',
        { exact: true },
      ),
    )
    .toBeVisible()
  const retries = panel.getByRole('textbox', { name: 'Max retries', exact: true })
  const interval = panel.getByRole('textbox', { name: 'Retry interval', exact: true })
  await expect.element(retries).toHaveValue('1')
  await expect.element(interval).toHaveValue('5')
  await retries.fill('2')
  await userEvent.tab()
  await interval.fill('45')
  await userEvent.tab()
  await expect
    .element(panel.getByRole('slider', { name: 'Max retries', exact: true }))
    .toHaveAttribute('aria-valuenow', '2')
  await expect
    .element(panel.getByRole('slider', { name: 'Retry interval', exact: true }))
    .toHaveAttribute('aria-valuenow', '45')

  await timeout.click()
  await page.getByRole('option', { name: 'End waiting', exact: true }).click()
  await expect.element(retries).not.toBeInTheDocument()
  await expect.element(interval).not.toBeInTheDocument()
  await timeout.click()
  await page.getByRole('option', { name: 'Cancel and retry', exact: true }).click()
  await expect.element(retries).toHaveValue('2')
  await expect.element(interval).toHaveValue('45')

  const enabled = panel.getByRole('switch', { name: 'External agent wait limit', exact: true })
  await enabled.click()
  await expect.element(timeout).not.toBeInTheDocument()
  await enabled.click()
  await expect.element(timeout).toHaveTextContent('Cancel and retry')
  await expect.element(retries).toHaveValue('2')
  await expect.element(interval).toHaveValue('45')
  const reopened = await closeAndReopen(panel)
  await expect
    .element(reopened.getByRole('combobox', { name: 'On timeout', exact: true }))
    .toHaveTextContent('Cancel and retry')
  await expect
    .element(reopened.getByRole('textbox', { name: 'Max retries', exact: true }))
    .toHaveValue('2')
  await expect
    .element(reopened.getByRole('textbox', { name: 'Retry interval', exact: true }))
    .toHaveValue('45')
})
