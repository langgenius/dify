import type { WorkflowDataUpdater } from '@/app/components/workflow/types'
import { page, userEvent } from 'vite-plus/test/browser'
import { consoleClient } from '@/service/console'
import { apiError } from '@/test/fake-api'
import { isExternalAgentWorkflowPreviewData } from '../types'
import {
  createExternalAgentWorkflowGraph,
  createSerializedWorkflowDraftStorage,
  renderExternalAgentWorkflow,
} from './preview-browser-fixture'
import {
  setupWorkflowPreviewApi,
  workflowExternalAgents,
  workflowPreviewAppId,
} from './workflow-api-fixtures'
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

const fake = setupWorkflowPreviewApi(draftApi)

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

it('retains the wait limit and error strategy through panel reopening', async () => {
  const { panel } = await setup()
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
  const errorHandling = panel.getByRole('button', { name: 'Fail Branch', exact: true })
  await expect.element(errorHandling).toBeVisible()
  await errorHandling.click()
  await page.getByRole('menuitemradio', { name: /^None/ }).click()
  const reopened = await closeAndReopen(panel)
  await expect
    .element(reopened.getByRole('textbox', { name: 'Wait limit', exact: true }))
    .toHaveValue('25')
  await expect.element(reopened.getByRole('button', { name: 'None', exact: true })).toBeVisible()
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

it('keeps task output tokens synchronized with their renamed declarations', async () => {
  const { panel } = await setup()
  await panel.getByRole('textbox', { name: 'Agent task', exact: true }).fill('Return ')
  await userEvent.keyboard('/')
  await page
    .getByRole('listbox', { name: 'Typeahead menu', exact: true })
    .getByRole('button', { name: 'New output', exact: true })
    .click()
  const name = page.getByRole('textbox', { name: 'Field name', exact: true })
  await expect.element(name).toHaveFocus()
  await name.fill('review_notes')
  await userEvent.keyboard('{Enter}')
  await expect.element(name).not.toBeInTheDocument()
  await expect
    .element(panel.getByRole('textbox', { name: 'Agent task', exact: true }))
    .toMatchTextContent(/review_notes/)
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await panel.getByText('review_notes', { exact: true }).last().hover()
  await panel.getByRole('button', { name: 'Edit review_notes', exact: true }).last().click()
  await panel.getByRole('textbox', { name: 'Field name', exact: true }).fill('findings')
  await panel.getByRole('button', { name: 'Confirm', exact: true }).click()

  const reopened = await closeAndReopen(panel)
  await expect
    .element(
      reopened
        .getByRole('textbox', { name: 'Agent task', exact: true })
        .getByRole('button', { name: 'Edit findings', exact: true }),
    )
    .toBeVisible()
  await reopened.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await expect
    .element(reopened.getByRole('button', { name: 'Delete findings', exact: true }))
    .toBeInTheDocument()
})

it('starts with output variables collapsed and retains edits after reopening the node', async () => {
  const { panel } = await setup()
  const outputs = panel.getByRole('button', { name: 'Output Variables', exact: true })
  const newOutput = panel.getByRole('button', { name: 'New output', exact: true })
  await expect.element(outputs).toHaveAttribute('aria-expanded', 'false')
  await expect.element(newOutput).not.toBeInTheDocument()
  await outputs.click()
  await expect.element(panel.getByText('text', { exact: true })).toBeVisible()
  await panel.getByText('text', { exact: true }).last().hover()
  await panel.getByRole('button', { name: 'Edit text', exact: true }).click()
  await panel
    .getByRole('form', { name: 'Output variable editor', exact: true })
    .getByRole('textbox', { name: 'Description', exact: true })
    .fill('Contract review result')
  await panel.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect.element(panel.getByText('Contract review result', { exact: true })).toBeVisible()
  await panel.getByText('text', { exact: true }).last().hover()
  await panel.getByRole('button', { name: 'Edit text', exact: true }).click()
  const name = panel.getByRole('textbox', { name: 'Field name', exact: true })
  await name.fill('summary')
  await panel.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect.element(panel.getByText('summary', { exact: true })).toBeVisible()
  await newOutput.click()
  await name.fill('review_notes')
  await panel.getByRole('button', { name: 'Confirm', exact: true }).click()
  await panel.getByText('summary', { exact: true }).hover()
  await panel.getByRole('button', { name: 'Delete summary', exact: true }).click()
  await expect.element(panel.getByText('summary', { exact: true })).not.toBeInTheDocument()
  const reopened = await closeAndReopen(panel)
  const reopenedOutputs = reopened.getByRole('button', { name: 'Output Variables', exact: true })
  await expect.element(reopenedOutputs).toHaveAttribute('aria-expanded', 'false')
  await reopenedOutputs.click()
  await expect.element(reopened.getByText('review_notes', { exact: true })).toBeVisible()
  await expect.element(reopened.getByText('text', { exact: true })).not.toBeInTheDocument()
})

it('rejects an array default with the wrong item type and persists the corrected default', async () => {
  const { panel, unmount } = await setup()
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await panel.getByRole('button', { name: 'New output', exact: true }).click()
  const editor = panel.getByRole('form', { name: 'Output variable editor', exact: true })
  await editor.getByRole('textbox', { name: 'Field name', exact: true }).fill('scores')
  await editor.getByRole('combobox', { name: 'Output type', exact: true }).click()
  await page.getByRole('option', { name: 'array[number]', exact: true }).click()
  await editor.getByRole('button', { name: 'Show advanced options', exact: true }).click()
  const fallback = editor.getByRole('textbox', { name: 'Default', exact: true })
  const confirm = editor.getByRole('button', { name: 'Confirm', exact: true })
  await fallback.fill('["x"]')
  await expect.element(fallback).toHaveAttribute('aria-invalid', 'true')
  await expect
    .element(fallback)
    .toHaveAccessibleDescription('Enter a default value that matches the declared type.')
  await expect.element(confirm).toBeDisabled()
  await expect.element(editor).toBeVisible()

  await fallback.fill('[]')
  await expect.element(confirm).toBeEnabled()
  await fallback.fill('[0, 1]')
  await confirm.click()
  await expect.element(editor).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  const readSavedGraph = async () => {
    const saved = await consoleClient.apps.byAppId.workflows.draft.get({
      params: { app_id: workflowPreviewAppId },
    })
    return saved.graph as WorkflowDataUpdater
  }
  await expect
    .poll(async () => {
      const graph = await readSavedGraph()
      const data = graph.nodes.find((node) => node.id === 'external-agent')?.data
      return data && isExternalAgentWorkflowPreviewData(data)
        ? data.agent_declared_outputs
        : undefined
    })
    .toContainEqual({
      name: 'scores',
      type: 'array',
      required: false,
      array_item: { type: 'number' },
      failure_strategy: { on_failure: 'default_value', default_value: [0, 1] },
    })

  const graph = await readSavedGraph()
  await unmount()
  const { panel: restored } = await setup({ graph })
  await restored.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await restored.getByText('scores', { exact: true }).hover()
  await restored.getByRole('button', { name: 'Edit scores', exact: true }).click()
  await restored.getByRole('button', { name: 'Show advanced options', exact: true }).click()
  await expect
    .element(restored.getByRole('textbox', { name: 'Default', exact: true }))
    .toHaveValue('[0,1]')
})

it('keeps the child editor open when changing its type would invalidate the parent default', async () => {
  const graph = createExternalAgentWorkflowGraph({
    nodeData: {
      agent_declared_outputs: [
        {
          name: 'scores',
          type: 'array',
          array_item: {
            type: 'object',
            children: [{ name: 'score', type: 'number', required: true }],
          },
          failure_strategy: { on_failure: 'default_value', default_value: [{ score: 1 }] },
        },
      ],
    },
  })
  const { panel } = await setup({ graph })
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await panel.getByText('score', { exact: true }).hover()
  await panel.getByRole('button', { name: 'Edit score', exact: true }).click()

  const editor = panel.getByRole('form', { name: 'Output variable editor', exact: true })
  const type = editor.getByRole('combobox', { name: 'Output type', exact: true })
  const confirm = editor.getByRole('button', { name: 'Confirm', exact: true })
  await type.click()
  await page.getByRole('option', { name: 'string', exact: true }).click()
  await confirm.click()
  await expect.element(type).toHaveTextContent('string')
  await expect
    .element(editor.getByRole('alert'))
    .toHaveTextContent('Enter a default value that matches the declared type.')

  await editor.getByRole('button', { name: 'Edit scores', exact: true }).click()
  await editor.getByRole('button', { name: 'Show advanced options', exact: true }).click()
  const fallback = editor.getByRole('textbox', { name: 'Default', exact: true })
  await expect.element(fallback).toHaveValue('[{"score":1}]')
  await fallback.fill('')
  await confirm.click()

  await panel.getByText('score', { exact: true }).hover()
  await panel.getByRole('button', { name: 'Edit score', exact: true }).click()
  await expect.element(type).toHaveTextContent('number')
  await type.click()
  await page.getByRole('option', { name: 'string', exact: true }).click()
  await confirm.click()
  await expect.element(editor).not.toBeInTheDocument()
})

it('lets a read-only workflow expand output variables with edits disabled', async () => {
  const { panel } = await setup({ initialStoreState: { canvasReadOnly: true } })
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await expect.element(panel.getByText('text', { exact: true })).toBeVisible()
  await expect
    .element(panel.getByRole('button', { name: 'New output', exact: true }))
    .toBeDisabled()
  await expect.element(panel.getByRole('button', { name: 'Edit text', exact: true })).toBeDisabled()
})

it('shows the empty Last Run tab using the existing execution record API', async () => {
  const { panel } = await setup()
  await panel.getByRole('tab', { name: 'LAST RUN', exact: true }).click()
  await expect
    .element(panel.getByText('The results of the last run will be displayed here', { exact: true }))
    .toBeVisible()
  await panel.getByRole('tab', { name: 'SETTINGS', exact: true }).click()
  await expect
    .element(panel.getByRole('textbox', { name: 'Agent task', exact: true }))
    .toBeVisible()
})

it('keeps the last run after a task edit and hides the old result after rebinding and reloading', async () => {
  const originalAgent = workflowExternalAgents[0]!
  const replacement = workflowExternalAgents[1]!
  // The UUIDv7 binding epochs are five seconds apart on the server clock.
  const originalBindingEpoch = '018bcfe5-6800-7000-8000-000000000000'
  const replacementBindingEpoch = '018bcfe5-7b88-7000-8000-000000000000'
  const storage = createSerializedWorkflowDraftStorage({ rebindEpoch: replacementBindingEpoch })
  draftApi.save.mockImplementation(storage.save)
  draftApi.read.mockImplementation(storage.read)
  draftApi.rebind.mockImplementation(storage.rebind)
  fake.use({
    console: {
      apps: {
        byAppId: {
          externalAgentInvocations: {
            byInvocationId: {
              traceCapture: {
                get: ({ params }) => ({
                  invocation_id: params.invocation_id,
                  targets_frozen: false,
                  targets: [],
                }),
              },
            },
          },
        },
      },
    },
  })
  const lastRun = fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get
  const previousExecution = {
    id: 'previous-execution',
    node_id: 'external-agent',
    node_type: 'agent',
    status: 'succeeded',
    created_at: 1700000001,
    inputs: { agent_task: 'Original task' },
    outputs: { text: 'Original result' },
    execution_metadata: { agent_log: { agent_id: originalAgent.id } },
    process_data: { external_invocation_id: '94118674-4807-451a-ac2e-add5f341dc5c' },
  }
  lastRun.mockResolvedValue(previousExecution)
  const { panel, unmount } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        agent_task: 'Original task',
        agent_binding: {
          binding_type: 'roster_agent',
          agent_id: originalAgent.id,
          binding_epoch: originalBindingEpoch,
        },
      },
    }),
  })
  const settingsTab = panel.getByRole('tab', { name: 'SETTINGS', exact: true })
  const lastRunTab = panel.getByRole('tab', { name: 'LAST RUN', exact: true })
  await lastRunTab.click()
  await expect.element(panel.getByText('OUTPUT', { exact: true })).toBeVisible()
  await settingsTab.click()
  await panel.getByRole('textbox', { name: 'Agent task', exact: true }).fill('Revised task')
  await lastRunTab.click()
  await expect.element(panel.getByText('OUTPUT', { exact: true })).toBeVisible()
  await settingsTab.click()

  await panel.getByRole('button', { name: 'Change', exact: true }).click()
  await page.getByRole('button', { name: /^Document Review Agent/ }).click()
  const changedPanel = page.getByRole('region', {
    name: 'Document Review Agent Node configuration panel',
    exact: true,
  })
  await expect.element(changedPanel).toBeVisible()
  const { hold } = await import('@/test/fake-api')
  const nextLastRun = hold(lastRun)
  await changedPanel.getByRole('tab', { name: 'LAST RUN', exact: true }).click()
  const result = changedPanel.getByRole('tabpanel', { name: 'LAST RUN', exact: true })
  await nextLastRun.arrived
  await expect.element(result.getByText('OUTPUT', { exact: true })).not.toBeInTheDocument()
  nextLastRun.resolve(previousExecution)
  const emptyResult = 'The results of the last run will be displayed here'
  await expect.element(result.getByText(emptyResult, { exact: true })).toBeVisible()
  await expect
    .element(result.getByRole('button', { name: 'Run this node', exact: true }))
    .toBeEnabled()

  const saved = await consoleClient.apps.byAppId.workflows.draft.get({
    params: { app_id: workflowPreviewAppId },
  })
  const savedGraph = saved.graph as WorkflowDataUpdater
  const savedNode = savedGraph.nodes.find((node) => node.id === 'external-agent')
  expect(
    savedNode && isExternalAgentWorkflowPreviewData(savedNode.data) && savedNode.data.agent_binding,
  ).toMatchObject({ agent_id: replacement.id, binding_epoch: replacementBindingEpoch })
  await unmount()
  await expect.element(changedPanel).not.toBeInTheDocument()
  const restored = await setup({ graph: savedGraph, name: replacement.name })
  await restored.panel.getByRole('tab', { name: 'LAST RUN', exact: true }).click()
  await expect.element(restored.panel.getByText(emptyResult, { exact: true })).toBeVisible()

  lastRun.mockResolvedValue({
    ...previousExecution,
    id: 'current-execution',
    created_at: 1700000006,
    inputs: { agent_task: 'Revised task' },
    outputs: { text: 'Current result' },
    execution_metadata: { agent_log: { agent_id: replacement.id } },
    process_data: { external_invocation_id: 'e723179e-60a0-4519-879c-c168d854854c' },
  })
  await restored.unmount()
  const current = await setup({ graph: savedGraph, name: replacement.name })
  await current.panel.getByRole('tab', { name: 'LAST RUN', exact: true }).click()
  await expect.element(current.panel.getByText('OUTPUT', { exact: true })).toBeVisible()
})
