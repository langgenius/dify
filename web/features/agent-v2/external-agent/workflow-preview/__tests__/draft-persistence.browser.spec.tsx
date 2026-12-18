import type { ExternalAgentWorkflowBinding } from '../types'
import type { WorkflowDataUpdater } from '@/app/components/workflow/types'
import { page, userEvent } from 'vite-plus/test/browser'
import { createEdge, createNode } from '@/app/components/workflow/__tests__/fixtures'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { consoleClient } from '@/service/console'
import { createDeferred } from '@/test/deferred'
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

const readDraft = () =>
  consoleClient.apps.byAppId.workflows.draft.get({ params: { app_id: workflowPreviewAppId } })

beforeEach(() => {
  const storage = createSerializedWorkflowDraftStorage()
  draftApi.save.mockImplementation(storage.save)
  draftApi.read.mockImplementation(storage.read)
  draftApi.rebind.mockImplementation(storage.rebind)
})

it.each([
  { scope: 'all matching nodes', includeMatching: true, hasStaleBinding: true },
  { scope: 'only the current node', includeMatching: false, hasStaleBinding: false },
])('persists the replacement for $scope', async ({ includeMatching, hasStaleBinding }) => {
  const connectedAgent = workflowExternalAgents[0]!
  const replacement = workflowExternalAgents[1]!
  const original = {
    workspace_id: connectedAgent.tenant_id,
    agent_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    display_name: 'Archived Review Agent',
  }
  const disconnected: ExternalAgentWorkflowBinding = {
    binding_type: 'roster_agent',
    agent_id: hasStaleBinding ? original.agent_id : null,
    binding_epoch: hasStaleBinding ? 'previous-epoch' : null,
    original_reference: original,
  }
  const graph = createExternalAgentWorkflowGraph({
    nodeData: {
      title: 'Current review',
      agent_binding: disconnected,
      agent_task: 'Review the contract terms.',
    },
  })
  const current = graph.nodes.find((node) => node.id === 'external-agent')!
  const addReviewNode = (id: string, binding: ExternalAgentWorkflowBinding, y: number) => {
    graph.nodes.push(
      createNode({
        id,
        position: { x: 340, y },
        data: {
          ...current.data,
          title: id,
          selected: false,
          agent_binding: binding,
          agent_task: 'Flag any unusual liability clauses.',
          agent_declared_outputs: [{ name: 'liability_notes', type: 'string', required: true }],
        },
      }),
    )
  }
  addReviewNode('matching', disconnected, 50)
  addReviewNode(
    'same-name',
    {
      ...disconnected,
      agent_id: null,
      binding_epoch: null,
      original_reference: { ...original, agent_id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb' },
    },
    150,
  )
  addReviewNode(
    'other-workspace',
    {
      ...disconnected,
      agent_id: null,
      binding_epoch: null,
      original_reference: { ...original, workspace_id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc' },
    },
    250,
  )
  addReviewNode(
    'connected',
    {
      binding_type: 'roster_agent',
      agent_id: connectedAgent.id,
      binding_epoch: 'connected-epoch',
    },
    350,
  )
  graph.edges.push(createEdge({ source: 'policy', target: 'matching' }))

  const { panel } = await setup({ graph })
  const agentField = panel.getByRole('group', { name: 'Agent', exact: true })
  const connectionStatus = agentField.getByRole('status')
  await expect.element(connectionStatus).toHaveTextContent('Agent not connected')
  await expect.element(agentField.getByText(original.display_name, { exact: true })).toBeVisible()
  expect(draftApi.save).not.toHaveBeenCalled()
  const change = panel.getByRole('button', { name: 'Change', exact: true })
  const picker = page.getByRole('dialog', { name: 'Select an agent', exact: true })
  const scope = picker.getByRole('checkbox', {
    name: 'Also connect 1 other unconnected node',
    exact: true,
  })
  await change.click()
  await expect.element(scope).toBeChecked()
  await expect
    .element(scope)
    .toHaveAccessibleDescription('Previously used Archived Review Agent · This workflow')

  await picker.getByRole('tab', { name: 'Dify', exact: true }).click()
  await expect.element(scope).not.toBeInTheDocument()
  await picker.getByRole('tab', { name: 'External', exact: true }).click()
  await expect.element(scope).toBeChecked()
  await scope.click()
  await expect.element(scope).not.toBeChecked()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await change.click()
  await expect.element(scope).toBeChecked()
  if (!includeMatching) await scope.click()
  await expect.element(scope).toHaveAttribute('aria-checked', String(includeMatching))
  await picker.getByRole('button', { name: /Document Review Agent/ }).click()
  await expect.element(panel.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
  await expect.element(connectionStatus).not.toBeInTheDocument()
  expect(draftApi.rebind).toHaveBeenCalledWith({
    params: { app_id: workflowPreviewAppId, node_id: 'external-agent' },
    body: {
      target_agent_id: replacement.id,
      expected_hash: 'saved-1',
      include_matching: includeMatching,
    },
  })

  const draft = await readDraft()
  const savedGraph = draft.graph as WorkflowDataUpdater
  const bindings = Object.fromEntries(
    savedGraph.nodes.flatMap((node) =>
      isExternalAgentWorkflowPreviewData(node.data)
        ? [[node.id, node.data.agent_binding?.agent_id]]
        : [],
    ),
  )
  expect(bindings).toEqual({
    'external-agent': replacement.id,
    matching: includeMatching ? replacement.id : null,
    'same-name': null,
    'other-workspace': null,
    connected: connectedAgent.id,
  })
  expect(savedGraph.nodes.find((node) => node.id === 'external-agent')?.data).toMatchObject({
    agent_task: 'Review the contract terms.',
  })
  expect(savedGraph.nodes.find((node) => node.id === 'matching')?.data).toMatchObject({
    agent_task: 'Flag any unusual liability clauses.',
    agent_declared_outputs: [{ name: 'liability_notes', type: 'string', required: true }],
  })
  expect(savedGraph.edges.map(({ source, target }) => [source, target])).toEqual(
    graph.edges.map(({ source, target }) => [source, target]),
  )
})

it('restores the external agent and its settings from a serialized draft after remounting the graph', async () => {
  const { panel, unmount } = await setup({
    graph: createExternalAgentWorkflowGraph({ nodeData: { error_strategy: 'fail-branch' } }),
  })
  await panel.getByRole('button', { name: 'Change', exact: true }).click()
  await page.getByRole('button', { name: /Document Review Agent/ }).click()
  const changed = page.getByRole('region', {
    name: 'Document Review Agent Node configuration panel',
    exact: true,
  })
  await expect.element(changed).toBeVisible()
  await changed
    .getByRole('textbox', { name: 'Agent task', exact: true })
    .fill('Review the saved contract.')
  await changed.getByRole('textbox', { name: 'Wait limit', exact: true }).fill('25')
  await userEvent.tab()
  await changed.getByRole('combobox', { name: 'On timeout', exact: true }).click()
  await page.getByRole('option', { name: 'Cancel and retry', exact: true }).click()
  await changed.getByRole('textbox', { name: 'Max retries', exact: true }).fill('2')
  await userEvent.tab()
  await changed.getByRole('textbox', { name: 'Retry interval', exact: true }).fill('45')
  await userEvent.tab()
  await changed.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await changed.getByRole('button', { name: 'New output', exact: true }).click()
  await changed.getByRole('textbox', { name: 'Field name', exact: true }).fill('review_notes')
  await changed.getByRole('button', { name: 'Confirm', exact: true }).click()
  await changed.getByRole('button', { name: 'Fail Branch', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^None/ }).click()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  const expectedGraph = {
    nodes: expect.arrayContaining([
      expect.objectContaining({
        id: 'external-agent',
        data: expect.objectContaining({
          agent_node_kind: 'external_a2a',
          title: 'Document Review Agent',
          agent_binding: expect.objectContaining({
            agent_id: '44444444-4444-4444-8444-444444444444',
            binding_epoch: expect.any(String),
          }),
          agent_task: 'Review the saved contract.',
          agent_declared_outputs: expect.arrayContaining([
            expect.objectContaining({ name: 'review_notes' }),
          ]),
          external_wait: {
            enabled: true,
            wait_seconds: 1500,
            on_timeout: 'cancel_and_retry',
            additional_retries: 2,
            retry_interval_seconds: 45,
          },
        }),
      }),
    ]),
    edges: expect.arrayContaining([
      expect.objectContaining({ source: 'policy', target: 'external-agent' }),
    ]),
  }
  await expect
    .poll(async () => {
      const saved = await readDraft()
      const graph = saved.graph as WorkflowDataUpdater
      const agent = graph.nodes.find((node) => node.id === 'external-agent')
      return { graph, strategy: agent?.data.error_strategy, defaults: agent?.data.default_value }
    })
    .toMatchObject({ graph: expectedGraph, strategy: undefined, defaults: undefined })
  const saved = await readDraft()
  expect(saved.graph).toMatchObject(expectedGraph)
  const savedGraph = saved.graph as WorkflowDataUpdater
  const savedAgent = savedGraph.nodes.find((node) => node.id === 'external-agent')
  expect(savedAgent?.data).not.toHaveProperty('error_strategy')
  expect(savedAgent?.data).not.toHaveProperty('default_value')
  await unmount()
  await expect.element(changed).not.toBeInTheDocument()
  const { panel: restored, canvas } = await setup({
    graph: savedGraph,
    name: 'Document Review Agent',
  })
  await expect.element(canvas.getByText('Document Review Agent', { exact: true })).toBeVisible()
  await expect
    .element(restored.getByRole('textbox', { name: 'Agent task', exact: true }))
    .toHaveTextContent('Review the saved contract.')
  await restored.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await expect
    .element(restored.getByRole('button', { name: 'Delete review_notes', exact: true }))
    .toBeInTheDocument()
  await expect
    .element(restored.getByRole('textbox', { name: 'Wait limit', exact: true }))
    .toHaveValue('25')
  await expect
    .element(restored.getByRole('combobox', { name: 'On timeout', exact: true }))
    .toHaveTextContent('Cancel and retry')
  await expect
    .element(restored.getByRole('textbox', { name: 'Max retries', exact: true }))
    .toHaveValue('2')
  await expect
    .element(restored.getByRole('textbox', { name: 'Retry interval', exact: true }))
    .toHaveValue('45')
  await expect.element(restored.getByRole('button', { name: 'None', exact: true })).toBeVisible()
})

it('allows running the newly selected agent after rebinding a node that was waiting', async () => {
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        _singleRunningStatus: NodeRunningStatus.Paused,
        _isSingleRun: false,
      },
    }),
  })
  const run = panel.getByRole('button', { name: /Run this step/i })
  await expect.element(run).toBeDisabled()
  await panel.getByRole('button', { name: 'Change', exact: true }).click()
  await page.getByRole('button', { name: /Document Review Agent/ }).click()
  const rebound = page.getByRole('region', {
    name: 'Document Review Agent Node configuration panel',
    exact: true,
  })
  await expect.element(rebound.getByRole('button', { name: /Run this step/i })).toBeEnabled()
  await expect.element(rebound.getByRole('button', { name: /Document Review Agent/ })).toBeVisible()
})

it('saves an edited default output, removes only the failure connection, and restores both from the draft', async () => {
  const { panel, canvas, unmount } = await setup({
    graph: createExternalAgentWorkflowGraph({ withErrorBranches: true }),
  })
  for (const name of ['Failure connection', 'Normal connection', 'Unrelated connection']) {
    await expect.element(canvas.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await panel.getByRole('button', { name: 'Fail Branch', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^Default Value/ }).click()
  const fallback = panel.getByRole('textbox', { name: 'text', exact: true })
  await expect.element(fallback).toHaveValue('')
  await expect
    .element(canvas.getByRole('button', { name: 'Failure connection', exact: true }))
    .not.toBeInTheDocument()
  for (const name of ['Normal connection', 'Unrelated connection']) {
    await expect.element(canvas.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await fallback.fill('The contract could not be reviewed. Please try again.')
  await panel.getByRole('button', { name: 'Output Variables', exact: true }).click()
  await panel.getByText('text', { exact: true }).first().hover()
  await panel.getByRole('button', { name: 'Edit text', exact: true }).click()
  await panel.getByRole('textbox', { name: 'Field name', exact: true }).fill('summary')
  await panel.getByRole('button', { name: 'Confirm', exact: true }).click()
  await expect
    .element(panel.getByRole('textbox', { name: 'summary', exact: true }))
    .toHaveValue('The contract could not be reviewed. Please try again.')
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  const defaultValue = [
    {
      key: 'summary',
      type: 'string',
      value: 'The contract could not be reviewed. Please try again.',
    },
  ]
  await expect
    .poll(async () => {
      const saved = await readDraft()
      return (saved.graph as WorkflowDataUpdater).nodes.find((node) => node.id === 'external-agent')
        ?.data.default_value
    })
    .toEqual(defaultValue)
  const saved = await readDraft()
  const savedGraph = saved.graph as WorkflowDataUpdater
  expect(savedGraph.nodes.find((node) => node.id === 'external-agent')?.data).toMatchObject({
    error_strategy: 'default-value',
    default_value: defaultValue,
    agent_declared_outputs: expect.arrayContaining([expect.objectContaining({ name: 'summary' })]),
  })
  expect(savedGraph.edges.map((edge) => edge.id)).toEqual(
    expect.arrayContaining(['normal-connection', 'unrelated-connection']),
  )
  expect(savedGraph.edges.map((edge) => edge.id)).not.toContain('failure-connection')
  await unmount()
  await expect.element(panel).not.toBeInTheDocument()
  const { panel: restored, canvas: restoredCanvas } = await setup({ graph: savedGraph })
  await expect
    .element(restored.getByRole('button', { name: 'Default Value', exact: true }))
    .toBeVisible()
  await expect
    .element(restored.getByRole('textbox', { name: 'summary', exact: true }))
    .toHaveValue(defaultValue[0]!.value)
  await expect
    .element(restoredCanvas.getByRole('button', { name: 'Failure connection', exact: true }))
    .not.toBeInTheDocument()
  for (const name of ['Normal connection', 'Unrelated connection']) {
    await expect.element(restoredCanvas.getByRole('button', { name, exact: true })).toBeVisible()
  }
  await restored.getByRole('button', { name: 'Default Value', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^Fail Branch/ }).click()
  await expect
    .element(restored.getByRole('textbox', { name: 'summary', exact: true }))
    .not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  await expect
    .poll(async () => {
      const saved = await readDraft()
      return (saved.graph as WorkflowDataUpdater).nodes.find((node) => node.id === 'external-agent')
        ?.data
    })
    .toMatchObject({ error_strategy: 'fail-branch' })
  const failBranchDraft = await readDraft()
  expect(
    (failBranchDraft.graph as WorkflowDataUpdater).nodes.find(
      (node) => node.id === 'external-agent',
    )?.data,
  ).not.toHaveProperty('default_value')
})

it('edits a boolean output fallback through its switch and saves the boolean value', async () => {
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        agent_declared_outputs: [{ name: 'approved', type: 'boolean', required: false }],
      },
    }),
  })
  await panel.getByRole('button', { name: 'None', exact: true }).click()
  await page.getByRole('menuitemradio', { name: /^Default Value/ }).click()
  const approved = panel.getByRole('switch', { name: 'approved', exact: true })
  await expect.element(approved).not.toBeChecked()
  await approved.click()
  await expect.element(approved).toBeChecked()
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  await expect
    .poll(async () => {
      const saved = await readDraft()
      return (saved.graph as WorkflowDataUpdater).nodes.find((node) => node.id === 'external-agent')
        ?.data.default_value
    })
    .toEqual([{ key: 'approved', type: 'boolean', value: true }])
})

it('hydrates the server binding epoch after first save without overwriting Task edits made during GET', async () => {
  const storage = createSerializedWorkflowDraftStorage()
  const gate = createDeferred<void>()
  draftApi.save.mockImplementation(storage.save)
  draftApi.read.mockImplementation(async (...args) => {
    const response = await storage.read(...args)
    await gate.promise
    return response
  })
  const { panel } = await setup({
    graph: createExternalAgentWorkflowGraph({
      nodeData: {
        agent_binding: {
          binding_type: 'roster_agent',
          agent_id: '22222222-2222-4222-8222-222222222222',
        },
      },
    }),
  })
  const task = panel.getByRole('textbox', { name: 'Agent task', exact: true })
  await task.fill('First saved instructions.')
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  await expect.poll(() => draftApi.read.mock.calls.length).toBe(1)
  await task.fill('New instructions typed while the binding is being read.')
  gate.resolve()
  await expect
    .element(task)
    .toHaveTextContent('New instructions typed while the binding is being read.')
  await page.getByRole('button', { name: 'Save workflow draft', exact: true }).click()
  await expect
    .poll(() => draftApi.save.mock.calls.at(-1)?.[0].body.graph)
    .toMatchObject({
      nodes: expect.arrayContaining([
        expect.objectContaining({
          id: 'external-agent',
          data: expect.objectContaining({
            agent_task: 'New instructions typed while the binding is being read.',
            agent_binding: expect.objectContaining({ binding_epoch: 'server-epoch-1' }),
          }),
        }),
      ]),
    })
  expect(draftApi.save.mock.calls[0]?.[0].body.graph).toMatchObject({
    nodes: expect.arrayContaining([
      expect.objectContaining({
        id: 'external-agent',
        data: expect.objectContaining({
          agent_binding: {
            binding_type: 'roster_agent',
            agent_id: '22222222-2222-4222-8222-222222222222',
          },
        }),
      }),
    ]),
  })
})
