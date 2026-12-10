import type { WorkflowDataUpdater } from '@/app/components/workflow/types'
import { page, userEvent } from 'vite-plus/test/browser'
import { getAgentOutputToken } from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { consoleClient } from '@/service/console'
import { isExternalAgentWorkflowPreviewData } from '../types'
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

it('renames an output from the task editor and keeps its declaration synchronized', async () => {
  const { panel } = await setup()
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  await task.fill('Return ')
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
  const token = task.getByRole('button', { name: 'Edit review_notes', exact: true })
  await token.click()
  const editor = page.getByRole('dialog', { name: 'Output variable editor', exact: true })
  const editName = editor.getByRole('textbox', { name: 'Field name', exact: true })
  await expect.element(editName).toHaveValue('review_notes')
  await expect.element(editName).toHaveFocus()
  await expect
    .element(editor.getByRole('combobox', { name: 'Output type', exact: true }))
    .toBeVisible()
  await expect
    .element(editor.getByRole('form', { name: 'Output variable editor', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .poll(() => {
      const tokenBounds = token.element().getBoundingClientRect()
      const editorBounds = editor.element().getBoundingClientRect()
      const horizontalGap = Math.max(
        0,
        tokenBounds.left - editorBounds.right,
        editorBounds.left - tokenBounds.right,
      )
      const verticalGap = Math.max(
        0,
        tokenBounds.top - editorBounds.bottom,
        editorBounds.top - tokenBounds.bottom,
      )
      return Math.hypot(horizontalGap, verticalGap)
    })
    .toBeLessThan(24)

  const outputs = panel.getByRole('button', { name: 'Output Variables', exact: true })
  await outputs.click()
  await expect.element(outputs).toHaveAttribute('aria-expanded', 'true')
  await expect.element(editor).not.toBeInTheDocument()

  await token.click()
  await editName.fill('findings')
  await editor.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect.element(editor).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  await expect
    .poll(() => draftApi.save.mock.calls.at(-1)?.[0].body.graph)
    .toMatchObject({
      nodes: expect.arrayContaining([
        expect.objectContaining({
          id: 'external-agent',
          data: expect.objectContaining({
            agent_task: `Return ${getAgentOutputToken('findings')}`,
            agent_declared_outputs: expect.arrayContaining([
              expect.objectContaining({ name: 'findings', type: 'string' }),
            ]),
          }),
        }),
      ]),
    })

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

it('adds a declaration and updates the task when renaming an undeclared imported output', async () => {
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: { agent_task: `Return ${getAgentOutputToken('legacy')}` },
    }),
  })
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  const editor = page.getByRole('dialog', { name: 'Output variable editor', exact: true })
  const name = editor.getByRole('textbox', { name: 'Field name', exact: true })
  await task.getByRole('button', { name: 'Edit legacy', exact: true }).click()
  await expect.element(name).toHaveValue('legacy')
  await name.fill('summary')
  await editor.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect.element(editor).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  const savedAgentData = () => {
    const graph = draftApi.save.mock.calls.at(-1)?.[0].body.graph as WorkflowDataUpdater | undefined
    return graph?.nodes.find((node) => node.id === 'external-agent')?.data
  }
  await expect.poll(savedAgentData).toMatchObject({
    agent_task: `Return ${getAgentOutputToken('summary')}`,
    agent_declared_outputs: [
      { name: 'text', type: 'string' },
      { name: 'summary', type: 'string' },
    ],
  })
  await task.getByRole('button', { name: 'Edit summary', exact: true }).click()
  await expect.element(name).toHaveValue('summary')
})

it('switches the open editor to the second output without carrying over the first draft', async () => {
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        agent_task: `Return ${getAgentOutputToken('text')} and ${getAgentOutputToken('score')}`,
        agent_declared_outputs: [
          { name: 'text', type: 'string', required: true },
          { name: 'score', type: 'number', required: false },
        ],
      },
    }),
  })
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  const editor = page.getByRole('dialog', { name: 'Output variable editor', exact: true })
  const name = editor.getByRole('textbox', { name: 'Field name', exact: true })
  await task.getByRole('button', { name: 'Edit text', exact: true }).click()
  await expect.element(name).toHaveValue('text')
  await name.fill('unsaved')
  await task.getByRole('button', { name: 'Edit score', exact: true }).click()
  await expect.element(name).toHaveValue('score')
  await expect
    .element(editor.getByRole('combobox', { name: 'Output type', exact: true }))
    .toHaveTextContent('number')
})

it('starts with output variables collapsed and retains edits after reopening the node', async () => {
  const { panel } = await setup({ locale: 'ja-JP' })
  const outputs = panel.getByRole('button', { name: 'Output Variables', exact: true })
  const newOutput = panel.getByRole('button', { name: 'New output', exact: true })
  const help = panel.getByRole('button', { name: 'Output Variables help', exact: true })
  await expect.element(outputs).toHaveAttribute('aria-expanded', 'false')
  await expect.element(newOutput).not.toBeInTheDocument()
  await help.click()
  const helpDialog = page.getByRole('dialog', { name: 'Output Variables', exact: true })
  await expect
    .element(helpDialog.getByRole('link', { name: /Learn more/ }))
    .toHaveAttribute(
      'href',
      'https://docs.dify.ai/ja/self-host/use-dify/nodes/agent#external-outputs',
    )
  await expect.element(outputs).toHaveAttribute('aria-expanded', 'false')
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
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        agent_task: `Return ${getAgentOutputToken('review_notes')}`,
        agent_declared_outputs: [
          { name: 'text', type: 'string', required: true },
          { name: 'review_notes', type: 'string', required: false },
        ],
      },
    }),
    initialStoreState: { canvasReadOnly: true },
  })
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  await expect.element(task.getByText('review_notes', { exact: true })).toBeVisible()
  await expect
    .element(task.getByRole('button', { name: 'Edit review_notes', exact: true }))
    .not.toBeInTheDocument()
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await expect.element(panel.getByText('text', { exact: true })).toBeVisible()
  await expect
    .element(panel.getByRole('button', { name: 'New output', exact: true }))
    .toBeDisabled()
  await expect.element(panel.getByRole('button', { name: 'Edit text', exact: true })).toBeDisabled()
})
