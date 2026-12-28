import type { WorkflowDataUpdater } from '@/app/components/workflow/types'
import { page } from 'vite-plus/test/browser'
import { consoleClient } from '@/service/console'
import { hold } from '@/test/fake-api'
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

let storage: ReturnType<typeof createSerializedWorkflowDraftStorage>
const fake = setupWorkflowPreviewApi({
  save: (input) => storage.save(input),
  read: (input) => storage.read(input),
  rebind: (input) => storage.rebind(input),
})

beforeEach(() => {
  storage = createSerializedWorkflowDraftStorage()
})

async function setup(...args: Parameters<typeof renderExternalAgentWorkflow>) {
  const rendered = await renderExternalAgentWorkflow(...args)
  onTestFinished(() => {
    rendered.workflowStore.getState().debouncedSyncWorkflowDraft.cancel?.()
    rendered.queryClient.clear()
  })
  await expect.element(rendered.panel).toBeVisible()
  return rendered
}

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
  storage = createSerializedWorkflowDraftStorage({ rebindEpoch: replacementBindingEpoch })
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
