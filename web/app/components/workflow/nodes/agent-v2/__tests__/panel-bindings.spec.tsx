import type {
  AgentAppComposerResponse,
  AgentInviteOptionsResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { WorkflowAgentComposerResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { zWorkflowAgentComposerResponse } from '@dify/contracts/api/console/apps/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { replacePromptEditorText } from '@/app/components/base/prompt-editor/plugins/__tests__/test-helpers'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createData, createPanelEnvironment } from './panel-test-env'

const api = vi.hoisted(() => ({
  loadRoster: vi.fn(),
  loadComposer: vi.fn(),
  references: vi.fn(),
  candidates: vi.fn(),
  card: vi.fn(),
  copyApp: vi.fn(),
  copySnippet: vi.fn(),
  saveComposer: vi.fn(),
  saveToRoster: vi.fn(),
}))
// boundary: keep real Agent queries and mutations while controlling Console responses.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const { createExternalAgentAsset, createExternalAgentCapabilities } =
    await import('@/test/console/external-agents')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.get': api.loadRoster,
      'agent.byAgentId.difyctlPat.get': async () => ({ enabled: false }),
      'externalAgents.capabilities.get': () => createExternalAgentCapabilities(),
      'externalAgents.get': () => ({
        items: [createExternalAgentAsset()],
        total: 1,
        limit: 20,
        page: 1,
      }),
      'apps.byAppId.trace.get': async () => ({ enabled: false, tracing_provider: null }),
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get': api.loadComposer,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.references.get':
        api.references,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.get': api.candidates,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.byKind.byTargetId.card.get':
        api.card,
      'snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get': api.loadComposer,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.copyFromRoster.post': api.copyApp,
      'snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.copyFromRoster.post':
        api.copySnippet,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put': api.saveComposer,
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post':
        api.saveToRoster,
      'agent.byAgentId.buildDraft.get': () =>
        Promise.reject(
          createHttpError(new Response(null, { status: 404 }), { message: 'No build draft' }),
        ),
    }),
  }
})

const inlineBinding = {
  binding_type: 'inline_agent' as const,
  agent_id: 'inline-agent',
  current_snapshot_id: 'snapshot-1',
}
const createComposer = (overrides: Partial<WorkflowAgentComposerResponse> = {}) =>
  zWorkflowAgentComposerResponse.parse({
    variant: 'workflow',
    agent_soul: { schema_version: 1, prompt: { system_prompt: 'Follow the request' } },
    node_job: {},
    save_options: [],
    soul_lock: { locked: false },
    agent: {
      id: 'inline-agent',
      name: 'Inline Agent',
      description: '',
      scope: 'workflow_only',
      status: 'active',
    },
    binding: {
      ...inlineBinding,
      id: 'binding-1',
      node_id: 'agent-node',
      workflow_id: 'workflow-1',
    },
    ...overrides,
  } satisfies WorkflowAgentComposerResponse)
const rosterComposer = zAgentAppComposerResponse.parse({
  variant: 'agent_app',
  active_config_is_published: true,
  save_options: [],
  agent: { id: TEST_AGENT_ID, name: 'Nadia', description: '', scope: 'roster', status: 'active' },
  agent_soul: { schema_version: 1, prompt: { system_prompt: 'Read-only roster instructions' } },
} satisfies AgentAppComposerResponse)
const child = { kind: 'dify', agent_id: '11111111-1111-4111-8111-111111111111' } as const
const published = createComposer({
  agent: rosterComposer.agent,
  binding: { ...createComposer().binding!, binding_type: 'roster_agent', agent_id: TEST_AGENT_ID },
  soul_lock: { locked: true },
  agent_soul: {
    schema_version: 1,
    prompt: { system_prompt: 'Published instructions' },
    call_agents: [child],
    allow_temporary_agents: true,
  },
})
const calls = 'agentV2.agentDetail.configure.callAgents'
const params = { app_id: 'app-1', node_id: 'agent-node' }
const rosterPrefix = 'workflowAgent.nodes.agent.roster'
const trigger = () => screen.getByRole('button', { name: new RegExp(`${rosterPrefix}.openPanel`) })
const environment = (options: Parameters<typeof createPanelEnvironment>[0] = {}) => {
  const env = createPanelEnvironment(options)
  env.queryClient.setQueryData(
    consoleQuery.agent.byAgentId.composer.get.queryKey({
      input: { params: { agent_id: TEST_AGENT_ID } },
    }),
    rosterComposer,
  )
  for (const agentId of [TEST_AGENT_ID, 'inline-agent', 'saved-agent']) {
    env.queryClient.setQueryData(
      consoleQuery.workspaces.current.agents.byAgentId.skills.get.queryKey({
        input: { params: { agent_id: agentId } },
      }),
      { agent_id: agentId, data: [] },
    )
  }
  env.queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-2' } } }),
    createAgentFixture({ id: 'agent-2', name: 'Mara' }),
  )
  return env
}
const seedInline = (env: ReturnType<typeof environment>, composer = createComposer()) => {
  env.queryClient.setQueryData(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
      input: { params: { app_id: 'app-1', node_id: 'agent-node' } },
    }),
    composer,
  )
}

beforeEach(() => {
  const target = { kind: child.kind, id: child.agent_id }
  api.references
    .mockReset()
    .mockResolvedValue({ items: [{ target, name: 'Researcher', state: 'available' }] })
  api.candidates.mockReset().mockResolvedValue({
    items: [{ target, name: 'Researcher', version_id: 'v1' }],
    has_more: false,
    can_connect_external: false,
  })
  api.card.mockReset().mockResolvedValue({
    target,
    can_edit: false,
    card: {
      name: 'Researcher',
      description: 'Published skills',
      version_id: 'v1',
      input_modes: [],
      output_modes: [],
      inputs: [],
      skills: [],
    },
  })
  api.loadRoster.mockReset()
  api.loadComposer.mockReset().mockResolvedValue(createComposer())
  api.copyApp.mockReset().mockResolvedValue(createComposer())
  api.copySnippet.mockReset().mockResolvedValue(createComposer())
  api.saveComposer.mockReset().mockResolvedValue(createComposer())
  api.saveToRoster.mockReset().mockResolvedValue(
    createComposer({
      binding: {
        ...createComposer().binding!,
        binding_type: 'roster_agent',
        agent_id: 'saved-agent',
      },
    }),
  )
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = input instanceof Request ? input.url : String(input)
    if (new URL(url).pathname !== '/console/api/agent/invite-options')
      throw new Error(`Unexpected request: ${url}`)
    return Response.json({
      data: [
        {
          id: 'agent-2',
          name: 'Mara',
          description: 'Tender Analyst',
          icon: 'M',
          icon_background: '#D1E9FF',
          icon_type: 'emoji',
          role: 'Analyst',
          agent_kind: 'dify_agent',
          scope: 'roster',
          source: 'roster',
          status: 'active',
          active_config_snapshot_id: 'snapshot-2',
        },
      ],
      has_more: false,
      limit: 8,
      page: 1,
      total: 1,
    } satisfies AgentInviteOptionsResponse)
  })
})

describe('Agent panel bindings', () => {
  it('keeps the task editable and lets the user replace an unavailable roster agent', async () => {
    const user = userEvent.setup()
    api.loadRoster.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
    const env = environment({
      data: createData({
        agent_binding: { binding_type: 'roster_agent', agent_id: 'unavailable-agent' },
        agent_task: 'Review tender',
      }),
    })
    env.render()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${rosterPrefix}.unavailable`)
    const task = screen.getByRole('textbox', { name: 'workflowAgent.nodes.agent.task.label' })
    expect(task).toHaveTextContent('Review tender')
    expect(task).toHaveAttribute('contenteditable', 'true')
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.change` }))
    await user.click(await screen.findByRole('button', { name: /Mara/ }))
    await waitFor(() =>
      expect(env.getNodeData()).toMatchObject({
        agent_binding: { binding_type: 'roster_agent', agent_id: 'agent-2' },
        agent_task: 'Review tender',
      }),
    )
    expect(screen.queryByText(`${rosterPrefix}.unavailable`)).not.toBeInTheDocument()
  })

  it('distinguishes a failed roster lookup and restores the same binding on retry', async () => {
    const user = userEvent.setup()
    const binding = { binding_type: 'roster_agent' as const, agent_id: 'recovering-agent' }
    api.loadRoster.mockRejectedValue(createHttpError(new Response(null, { status: 503 })))
    const env = environment({ data: createData({ agent_binding: binding }) })
    env.render()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${rosterPrefix}.loadFailed`)
    api.loadRoster.mockResolvedValue(createAgentFixture({ id: binding.agent_id, name: 'Iris' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(await screen.findByText('Iris')).toBeVisible()
    expect(trigger()).toBeEnabled()
    expect(screen.queryByText(`${rosterPrefix}.loadFailed`)).not.toBeInTheDocument()
    expect(env.getNodeData().agent_binding).toEqual(binding)
  })

  // spec: agent-v2-authoring/inspect-a-linked-agent
  it('opens the published roster configuration read-only and links to its owning console', async () => {
    api.loadComposer.mockResolvedValue(published)
    const user = userEvent.setup()
    const env = environment({ readonly: true })
    env.render()
    await user.click(trigger())
    const dialog = within(await screen.findByRole('dialog', { name: 'Nadia' }))
    expect(dialog.getByRole('button', { name: `${rosterPrefix}.makeCopy` })).toBeDisabled()
    expect(dialog.getByRole('link', { name: `${rosterPrefix}.editInConsole` })).toHaveAttribute(
      'href',
      `/agents/${TEST_AGENT_ID}/configure`,
    )
    expect(await dialog.findByText('Published instructions')).toBeVisible()
    expect(dialog.queryByText('Read-only roster instructions')).not.toBeInTheDocument()
    expect(await dialog.findByRole('button', { name: /Researcher/ })).toBeVisible()
    expect(api.references).toHaveBeenCalledWith({ params })
    expect(dialog.queryByRole('button', { name: `${calls}.add` })).not.toBeInTheDocument()
    expect(dialog.getByRole('switch', { name: new RegExp(calls) })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(dialog.getByRole('textbox')).toHaveAttribute('contenteditable', 'false')
    await user.click(dialog.getByRole('button', { name: /Researcher/ }))
    expect(await screen.findByText('Published skills')).toBeVisible()
    expect(api.card).toHaveBeenCalledWith({
      params: { ...params, kind: 'dify', target_id: child.agent_id },
    })
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByText('Published skills')).not.toBeInTheDocument())
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Nadia' })).not.toBeInTheDocument(),
    )
  })

  it.each([
    { view: 'a previous version', state: { isRestoring: true } },
    { view: 'run history', state: { historyWorkflowData: { id: 'run-1', status: 'succeeded' } } },
  ])(
    'inspects the linked agent in $view independently of the current workflow draft',
    async ({ state }) => {
      const user = userEvent.setup()
      const env = environment()
      const { store } = env.render()
      act(() => store.setState(state))
      await user.click(trigger())
      const dialog = within(await screen.findByRole('dialog', { name: 'Nadia' }))
      expect(await dialog.findByText('Read-only roster instructions')).toBeVisible()
      expect(dialog.getByRole('textbox')).toHaveAttribute('contenteditable', 'false')
      expect(dialog.getByRole('button', { name: `${rosterPrefix}.makeCopy` })).toBeDisabled()
      expect(api.loadComposer).not.toHaveBeenCalled()
    },
  )

  it('shows published instructions and calls without exposing pending edits in history', async () => {
    const user = userEvent.setup()
    const env = environment()
    const snapshot = { id: 'version-1', version: 1 }
    const input = { params: { agent_id: TEST_AGENT_ID } }
    env.queryClient.setQueryData(consoleQuery.agent.byAgentId.composer.get.queryKey({ input }), {
      ...rosterComposer,
      active_config_is_published: false,
      active_config_snapshot: snapshot,
    })
    env.queryClient.setQueryData(
      consoleQuery.agent.byAgentId.versions.byVersionId.get.queryKey({
        input: { params: { ...input.params, version_id: snapshot.id } },
      }),
      { ...snapshot, config_snapshot: published.agent_soul },
    )
    env.queryClient.setQueryData(
      consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryKey({ input }),
      {
        items: [
          {
            target: { kind: child.kind, id: child.agent_id },
            name: 'Researcher',
            state: 'available',
          },
        ],
      },
    )
    const { store } = env.render()
    act(() => store.setState({ isRestoring: true }))
    await user.click(trigger())
    const dialog = within(await screen.findByRole('dialog', { name: 'Nadia' }))
    expect(await dialog.findByText('Published instructions')).toBeVisible()
    expect(dialog.queryByText('Read-only roster instructions')).not.toBeInTheDocument()
    expect(await dialog.findByRole('button', { name: /Researcher/ })).toBeVisible()
    expect(dialog.queryByRole('button', { name: `${calls}.add` })).not.toBeInTheDocument()
    expect(api.loadComposer).not.toHaveBeenCalled()
    expect(api.references).not.toHaveBeenCalled()
  })

  it('does not fall back to an unpublished draft when a historical version is inaccessible', async () => {
    const user = userEvent.setup()
    const env = environment()
    const input = { params: { agent_id: TEST_AGENT_ID } }
    env.queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input }),
      createAgentFixture({ name: 'Nadia', permission_keys: ['agent.acl.preview'] }),
    )
    env.queryClient.setQueryData(consoleQuery.agent.byAgentId.composer.get.queryKey({ input }), {
      ...rosterComposer,
      active_config_is_published: false,
      active_config_snapshot: { id: 'version-1', version: 1 },
    })
    const { store } = env.render()
    act(() => store.setState({ isRestoring: true }))
    await user.click(trigger())
    const dialog = within(await screen.findByRole('dialog', { name: 'Nadia' }))
    expect(await dialog.findByRole('alert')).toHaveTextContent(`${rosterPrefix}.unavailable`)
    expect(dialog.queryByText('Read-only roster instructions')).not.toBeInTheDocument()
    expect(api.loadComposer).not.toHaveBeenCalled()
  })

  it('keeps inline Agent details and Retry readable without node editing controls in a read-only workflow', async () => {
    const user = userEvent.setup()
    const copy = createComposer({ agent_soul: published.agent_soul })
    api.loadComposer.mockResolvedValue(copy)
    api.card.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const env = environment({ readonly: true, data: createData({ agent_binding: inlineBinding }) })
    seedInline(env, copy)
    env.render()
    expect(screen.queryByRole('button', { name: `${rosterPrefix}.change` })).not.toBeInTheDocument()
    await user.click(trigger())
    const dialog = within(await screen.findByRole('dialog', { name: 'Inline Agent' }))
    const details = await dialog.findByRole('button', { name: 'Researcher' })
    await user.hover(details)
    expect(dialog.getByRole('textbox')).toHaveAttribute('contenteditable', 'false')
    for (const action of ['add', 'remove', 'selectAgent']) {
      expect(
        dialog.queryByRole('button', { name: new RegExp(`${calls}.${action}`) }),
      ).not.toBeInTheDocument()
    }
    expect(dialog.queryByRole('button', { name: 'common.operation.more' })).not.toBeInTheDocument()
    const toggle = dialog.getByRole('switch', { name: new RegExp(calls) })
    expect(toggle).toHaveAttribute('aria-disabled', 'true')
    expect(toggle).toBeChecked()
    await user.click(details)
    await user.click(await screen.findByRole('button', { name: 'common.operation.retry' }))
    expect(await screen.findByText('Published skills')).toBeVisible()
    expect(api.card).toHaveBeenCalledTimes(2)
    expect(api.saveComposer).not.toHaveBeenCalled()
    expect(api.saveToRoster).not.toHaveBeenCalled()
  })

  // spec: agent-v2-authoring/edit-a-copy-without-changing-its-source
  it('saves copied delegation only on the node and reopens with the updated candidates and switch', async () => {
    const user = userEvent.setup()
    const prompt = { system_prompt: `Ask [§agent:${child.agent_id}:Researcher§]` }
    const copy = createComposer({
      config_revision: 'r1',
      agent_soul: { ...published.agent_soul, prompt },
      node_job: { workflow_prompt: 'Review the tender', session_generation: child.agent_id },
    })
    const removed = {
      ...copy,
      config_revision: 'r2',
      agent_soul: { ...copy.agent_soul, call_agents: [] },
    }
    const disabled = {
      ...removed,
      config_revision: 'r3',
      agent_soul: { ...removed.agent_soul, allow_temporary_agents: false },
    }
    api.loadComposer.mockResolvedValueOnce(published).mockResolvedValue(copy)
    api.copyApp.mockResolvedValue(copy)
    api.saveComposer.mockResolvedValueOnce(removed).mockResolvedValueOnce(disabled)

    const env = environment()
    env.render()
    await user.click(trigger())
    await screen.findByText('Published instructions')
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.makeCopy` }))
    const remove = await screen.findByRole('button', { name: new RegExp(`${calls}.remove`) })
    const toggle = () => screen.getByRole('switch', { name: new RegExp(calls) })
    const checklistKey = consoleQuery.apps.byAppId.workflows.draft.callAgentChecklist.get.queryKey({
      input: { params: { app_id: params.app_id } },
    })
    env.queryClient.setQueryData(checklistKey, { status: 'valid', findings: [] })
    expect(toggle()).toBeChecked()
    await user.click(remove)
    await waitFor(() => expect(remove).not.toBeInTheDocument())
    expect(api.saveComposer).toHaveBeenCalledWith({
      params,
      body: expect.objectContaining({
        save_strategy: 'node_job_only',
        variant: 'workflow',
        binding: inlineBinding,
        expected_config_revision: 'r1',
        soul_lock: { locked: false },
        node_job: expect.objectContaining({ workflow_prompt: 'Review the tender' }),
        agent_soul: expect.objectContaining({
          call_agents: [],
          prompt: expect.objectContaining(prompt),
        }),
      }),
    })
    expect(env.queryClient.getQueryState(checklistKey)?.isInvalidated).toBe(true)
    expect(api.saveComposer.mock.calls[0]?.[0].body.node_job).not.toHaveProperty(
      'session_generation',
    )
    await user.click(toggle())
    await waitFor(() => expect(toggle()).not.toBeChecked())
    expect(api.saveComposer).toHaveBeenLastCalledWith({
      params,
      body: expect.objectContaining({
        expected_config_revision: 'r2',
        agent_soul: expect.objectContaining({ allow_temporary_agents: false, call_agents: [] }),
      }),
    })
    api.loadComposer.mockResolvedValue(disabled)
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(trigger())
    expect(await screen.findByRole('switch', { name: new RegExp(calls) })).not.toBeChecked()
    expect(screen.getByText(`${calls}.empty.title`)).toBeVisible()
    expect(
      screen.getByRole('textbox', { name: 'agentV2.agentDetail.configure.prompt.label' }),
    ).toHaveTextContent('Researcher')
    expect(
      env.queryClient.getQueryData(
        consoleQuery.agent.byAgentId.composer.get.queryKey({
          input: { params: { agent_id: TEST_AGENT_ID } },
        }),
      ),
    ).toEqual(rosterComposer)
  })

  it('adds a candidate to a new inline agent and reads it back on a fresh mount', async () => {
    const user = userEvent.setup()
    const original = createComposer({ config_revision: 'r1' })
    const added = createComposer({
      config_revision: 'r2',
      agent_soul: { ...original.agent_soul, call_agents: [child] },
    })
    api.loadComposer.mockResolvedValue(original)
    api.saveComposer.mockRejectedValueOnce(new TypeError('Response lost')).mockResolvedValue(added)
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    const view = env.render()
    await user.click(
      await screen.findByRole('button', { name: new RegExp(`${rosterPrefix}.openPanel`) }),
    )
    await user.click(await screen.findByRole('button', { name: `${calls}.add` }))
    await user.click(await screen.findByRole('button', { name: /Researcher/ }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: /Researcher/ }))
    await waitFor(() => expect(api.saveComposer).toHaveBeenCalledTimes(2))
    expect(api.saveComposer.mock.calls[1]).toEqual(api.saveComposer.mock.calls[0])
    expect(api.candidates).toHaveBeenCalledWith({ params, query: { page: 1, limit: 10 } })
    expect(api.saveComposer).toHaveBeenCalledWith({
      params,
      body: {
        variant: 'workflow',
        save_strategy: 'add_call_agent',
        candidate_agent_id: child.agent_id,
        candidate_kind: child.kind,
        expected_config_revision: 'r1',
        idempotency_key: expect.any(String),
      },
    })
    expect(await screen.findByRole('button', { name: new RegExp(`${calls}.remove`) })).toBeVisible()
    view.unmount()
    api.loadComposer.mockResolvedValue(added)
    environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: true }),
    }).render()
    expect(await screen.findByRole('button', { name: 'Researcher' })).toBeVisible()
    expect(
      screen.getByRole('textbox', { name: 'agentV2.agentDetail.configure.prompt.label' }),
    ).toHaveTextContent('Follow the request')
  })

  async function queueRosterSaveDuringRemoval() {
    const user = userEvent.setup()
    const initial = createComposer({
      config_revision: 'r1',
      agent_soul: { call_agents: [child], prompt: { system_prompt: 'Ask' } },
    })
    const prompt = { system_prompt: `Ask [§agent:${child.agent_id}:Researcher§]` }
    const mentioned = {
      ...initial,
      config_revision: 'r2',
      agent_soul: { ...initial.agent_soul, prompt },
    }
    api.loadComposer.mockResolvedValue(initial)
    const promptWrite = createDeferred<WorkflowAgentComposerResponse>()
    const removal = createDeferred<WorkflowAgentComposerResponse>()
    api.saveComposer.mockReturnValueOnce(promptWrite.promise).mockReturnValueOnce(removal.promise)
    const removed = {
      ...mentioned,
      config_revision: 'r3',
      agent_soul: { ...mentioned.agent_soul, call_agents: [] },
    }
    environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: true }),
    }).render()
    const remove = await screen.findByRole('button', { name: new RegExp(`${calls}.remove`) })
    const editor = screen.getByRole('textbox', {
      name: 'agentV2.agentDetail.configure.prompt.label',
    })
    await replacePromptEditorText(editor, prompt.system_prompt)
    await user.click(remove)
    await waitFor(() => expect(api.saveComposer).toHaveBeenCalledOnce())
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(
      await screen.findByRole('menuitem', { name: 'agentRoster.roster.saveToRoster' }),
    )
    const title = 'agentRoster.roster.saveToRosterDialog.title'
    await act(async () => promptWrite.resolve(mentioned))
    await waitFor(() => expect(api.saveComposer).toHaveBeenCalledTimes(2))
    expect(screen.queryByRole('dialog', { name: title })).not.toBeInTheDocument()
    return { user, mentioned, removal, removed, title, prompt }
  }

  it('cancels the queued roster save when the candidate removal conflicts', async () => {
    const { mentioned, removal, title } = await queueRosterSaveDuringRemoval()
    api.loadComposer.mockResolvedValue({ ...mentioned, config_revision: 'concurrent' })
    await act(async () => removal.reject(createHttpError(new Response(null, { status: 409 }))))
    await screen.findByRole('alert')
    expect(screen.queryByRole('dialog', { name: title })).not.toBeInTheDocument()
    expect(api.saveComposer).toHaveBeenCalledTimes(2)
    expect(api.saveToRoster).not.toHaveBeenCalled()
  })

  it('queues Save to roster behind a dirty prompt and candidate removal', async () => {
    const { user, removal, removed, title, prompt } = await queueRosterSaveDuringRemoval()
    api.loadComposer.mockResolvedValue(removed)
    await act(async () => removal.resolve(removed))
    const dialog = within(await screen.findByRole('dialog', { name: title }))
    await user.type(dialog.getByRole('textbox', { name: /name/i }), 'Saved Agent')
    await user.click(dialog.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expect(api.saveToRoster).toHaveBeenCalledWith({
        params,
        body: expect.objectContaining({ expected_config_revision: 'r3' }),
      }),
    )
    const [first, second] = api.saveComposer.mock.calls
    expect(first?.[0].body.agent_soul.prompt.system_prompt).toBe(prompt.system_prompt)
    expect(first?.[0].body.agent_soul).not.toHaveProperty('call_agents')
    expect(second?.[0].body).toMatchObject({
      expected_config_revision: 'r2',
      agent_soul: { prompt, call_agents: [] },
    })
  })

  it('reads the latest node after a conflict and waits for an explicit retry', async () => {
    const user = userEvent.setup()
    const original = createComposer({ config_revision: 'r1' })
    const updated = createComposer({
      config_revision: 'r2',
      agent_soul: { prompt: { system_prompt: 'Updated elsewhere' } },
    })
    api.loadComposer.mockResolvedValue(original)
    api.saveComposer
      .mockRejectedValueOnce(createHttpError(new Response(null, { status: 409 })))
      .mockResolvedValueOnce({
        ...updated,
        config_revision: 'r3',
        agent_soul: { ...updated.agent_soul, call_agents: [child] },
      })
    const env = environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: true }),
    })
    env.render()
    await user.click(await screen.findByRole('button', { name: `${calls}.add` }))
    api.loadComposer.mockResolvedValue(updated)
    await user.click(await screen.findByRole('button', { name: /Researcher/ }))
    await screen.findByRole('alert')
    expect(api.saveComposer).toHaveBeenCalledOnce()
    await user.click(screen.getByRole('button', { name: /Researcher/ }))
    await screen.findByRole('button', { name: new RegExp(`${calls}.remove`) })
    expect(api.saveComposer).toHaveBeenLastCalledWith({
      params,
      body: expect.objectContaining({
        save_strategy: 'add_call_agent',
        expected_config_revision: 'r2',
      }),
    })
    expect(api.saveComposer.mock.calls[1]?.[0].body.idempotency_key).not.toBe(
      api.saveComposer.mock.calls[0]?.[0].body.idempotency_key,
    )
    expect(
      screen.getByRole('textbox', { name: 'agentV2.agentDetail.configure.prompt.label' }),
    ).toHaveTextContent('Updated elsewhere')
  })

  it('requires an agent and persists a roster selection from the real selector', async () => {
    const user = userEvent.setup()
    const env = environment({ data: createData({ agent_binding: undefined }) })
    env.render()
    expect(screen.getByText(/^workflow.errorMsg.fieldRequired/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.change` }))
    await user.click(await screen.findByRole('button', { name: /Mara/ }))
    await waitFor(() =>
      expect(env.getNodeData().agent_binding).toEqual({
        binding_type: 'roster_agent',
        agent_id: 'agent-2',
      }),
    )
    expect(await screen.findByText('Mara')).toBeVisible()
    expect(screen.queryByText(/^workflow.errorMsg.fieldRequired/)).not.toBeInTheDocument()
    expect(env.syncDraft).toHaveBeenCalled()
  })

  it.each([
    { kind: 'app', collaborationEnabled: false, appId: 'app-1', mode: 'workflow' },
    { kind: 'snippet', snippetId: 'snippet-1' },
  ] satisfies EditorResource[])(
    'copies a roster agent through the $kind endpoint and opens the new inline agent',
    async (resource) => {
      const user = userEvent.setup()
      const env = environment({ resource })
      env.render()
      await user.click(trigger())
      await user.click(screen.getByRole('button', { name: `${rosterPrefix}.makeCopy` }))
      const request = resource.kind === 'app' ? api.copyApp : api.copySnippet
      await waitFor(() =>
        expect(request).toHaveBeenCalledExactlyOnceWith({
          params:
            resource.kind === 'app'
              ? { app_id: 'app-1', node_id: 'agent-node' }
              : { snippet_id: 'snippet-1', node_id: 'agent-node' },
          body: { source_agent_id: TEST_AGENT_ID },
        }),
      )
      await waitFor(() => expect(env.getNodeData().agent_binding).toEqual(inlineBinding))
      expect(await screen.findByText('Follow the request')).toBeVisible()
      expect(env.syncDraft).toHaveBeenCalled()
    },
  )

  it('keeps a new binding pending until creation completes and preserves the task and outputs', async () => {
    const user = userEvent.setup()
    const created = createDeferred<WorkflowAgentComposerResponse>()
    api.saveComposer.mockReturnValue(created.promise)
    const outputs = [{ name: 'report', type: 'string' as const }]
    const env = environment({
      data: createData({ agent_task: 'Review tender', agent_declared_outputs: outputs }),
    })
    env.render()
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.change` }))
    await user.click(await screen.findByRole('button', { name: /startFromScratch/ }))
    await waitFor(() =>
      expect(env.getNodeData().agent_binding).toEqual({ binding_type: 'inline_agent' }),
    )
    expect(screen.queryByText('Follow the request')).not.toBeInTheDocument()
    await act(async () => created.resolve(createComposer()))
    await waitFor(() => expect(env.getNodeData().agent_binding).toEqual(inlineBinding))
    expect(env.getNodeData()).toMatchObject({
      agent_task: 'Review tender',
      agent_declared_outputs: outputs,
    })
    expect(await screen.findByText('Follow the request')).toBeVisible()
    expect(api.saveComposer).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { app_id: 'app-1', node_id: 'agent-node' },
        body: expect.objectContaining({
          variant: 'workflow',
          save_strategy: 'node_job_only',
          binding: { binding_type: 'inline_agent' },
        }),
      }),
    )
  })

  async function loadInlineComposer(openOnLoad: boolean) {
    const user = userEvent.setup()
    const loaded = createDeferred<WorkflowAgentComposerResponse>()
    api.loadComposer.mockReturnValue(loaded.promise)
    const env = environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: openOnLoad }),
    })
    env.render()
    expect(
      screen.queryByRole('button', { name: new RegExp(`${rosterPrefix}.openPanel`) }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await act(async () => loaded.resolve(createComposer()))
    return { user }
  }

  it('waits for its composer and requires clicking the trigger when not requested by graph', async () => {
    const { user } = await loadInlineComposer(false)
    await screen.findByRole('button', { name: new RegExp(`${rosterPrefix}.openPanel`) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(trigger())
    expect(await screen.findByText('Follow the request')).toBeVisible()
  })

  it('waits for its composer before automatically opening an inline panel when requested by graph', async () => {
    await loadInlineComposer(true)
    expect(await screen.findByText('Follow the request')).toBeVisible()
  })

  it('retains the ready trigger while refetching an existing inline agent', async () => {
    const user = userEvent.setup()
    const loaded = createDeferred<WorkflowAgentComposerResponse>()
    api.loadComposer.mockReturnValue(loaded.promise)
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    seedInline(env)
    env.render()
    const rosterTrigger = trigger()
    await user.click(rosterTrigger)
    await waitFor(() => expect(api.loadComposer).toHaveBeenCalled())
    expect(rosterTrigger).not.toHaveAttribute('aria-busy')
    expect(await screen.findByText('Follow the request')).toBeVisible()
    await act(async () => loaded.resolve(createComposer()))
  })

  it('retries a failed composer request and then opens the recovered agent', async () => {
    const user = userEvent.setup()
    api.loadComposer.mockRejectedValue(new Error('Composer unavailable'))
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    env.queryClient.setQueryDefaults(
      consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.key(),
      { retryDelay: 0 },
    )
    env.render()
    const retry = await screen.findByRole('button', { name: 'common.operation.retry' })
    expect(screen.getByRole('alert')).toHaveTextContent(
      'agentRoster.roster.nodeSelector.createInlineFailed',
    )
    api.loadComposer.mockResolvedValue(createComposer())
    await user.click(retry)
    await user.click(
      await screen.findByRole('button', { name: new RegExp(`${rosterPrefix}.openPanel`) }),
    )
    expect(await screen.findByText('Follow the request')).toBeVisible()
  })

  it('opens a pending inline binding and completes creation through the composer service', async () => {
    const user = userEvent.setup()
    const env = environment({
      data: createData({ agent_binding: { binding_type: 'inline_agent' } }),
    })
    env.render()
    expect(trigger()).toHaveAttribute('aria-busy', 'true')
    await user.click(trigger())
    expect(await screen.findByText('Follow the request')).toBeVisible()
    expect(api.saveComposer).toHaveBeenCalledOnce()
    expect(env.getNodeData().agent_binding).toEqual(inlineBinding)
  })

  it('does not offer another blank inline agent for an existing inline binding', async () => {
    const user = userEvent.setup()
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    seedInline(env)
    env.render()
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.change` }))
    await screen.findByRole('button', { name: /Mara/ })
    expect(screen.queryByRole('button', { name: /startFromScratch/ })).not.toBeInTheDocument()
  })

  it('waits for the canvas to save before reading the clean inline revision for Save to roster', async () => {
    const user = userEvent.setup()
    const initial = createComposer({ config_revision: 'before-task' })
    api.loadComposer.mockResolvedValue(initial)
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    seedInline(env, initial)
    env.render()
    await user.click(trigger())
    await user.click(await screen.findByRole('button', { name: 'common.operation.more' }))
    const canvasSave = createDeferred<void>()
    env.syncDraft.mockReturnValueOnce(canvasSave.promise)
    await user.click(
      await screen.findByRole('menuitem', { name: 'agentRoster.roster.saveToRoster' }),
    )
    const title = 'agentRoster.roster.saveToRosterDialog.title'
    expect(screen.queryByRole('dialog', { name: title })).not.toBeInTheDocument()
    api.loadComposer.mockResolvedValue({ ...initial, config_revision: 'after-task' })
    await act(async () => canvasSave.resolve())
    const dialog = within(await screen.findByRole('dialog', { name: title }))
    await user.type(dialog.getByRole('textbox', { name: /name/i }), 'Saved Agent')
    await user.click(dialog.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expect(api.saveToRoster).toHaveBeenCalledWith({
        params,
        body: expect.objectContaining({ expected_config_revision: 'after-task' }),
      }),
    )
    expect(api.saveComposer).not.toHaveBeenCalled()
  })

  it('saves an edited copy with its own latest revision and rebinds the node to the roster', async () => {
    const user = userEvent.setup()
    const copy = createComposer({ agent_soul: published.agent_soul, config_revision: 'copied' })
    const edited = createComposer({
      agent_soul: { ...copy.agent_soul, allow_temporary_agents: false },
      config_revision: 'edited',
    })
    api.loadComposer.mockResolvedValueOnce(published).mockResolvedValue(copy)
    api.copyApp.mockResolvedValue(copy)
    api.saveComposer.mockResolvedValue(edited)
    const env = environment()
    env.queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'saved-agent' } } }),
      createAgentFixture({ id: 'saved-agent', name: 'Saved Agent' }),
    )
    api.loadRoster.mockResolvedValue(createAgentFixture({ id: 'saved-agent', name: 'Saved Agent' }))
    env.queryClient.setQueryData(
      consoleQuery.agent.byAgentId.composer.get.queryKey({
        input: { params: { agent_id: 'saved-agent' } },
      }),
      {
        ...rosterComposer,
        agent: { ...rosterComposer.agent, id: 'saved-agent', name: 'Saved Agent' },
      },
    )
    env.render()
    await user.click(trigger())
    await screen.findByText('Published instructions')
    await user.click(screen.getByRole('button', { name: `${rosterPrefix}.makeCopy` }))
    const toggle = await screen.findByRole('switch', { name: new RegExp(calls) })
    await user.click(toggle)
    await waitFor(() => expect(toggle).not.toBeChecked())
    api.loadComposer.mockResolvedValue(edited)
    expect(api.saveComposer).toHaveBeenCalledWith({
      params,
      body: expect.objectContaining({
        expected_config_revision: 'copied',
        agent_soul: expect.objectContaining({ call_agents: [child] }),
      }),
    })
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(
      await screen.findByRole('menuitem', { name: 'agentRoster.roster.saveToRoster' }),
    )
    const dialog = within(
      await screen.findByRole('dialog', { name: 'agentRoster.roster.saveToRosterDialog.title' }),
    )
    await user.type(dialog.getByRole('textbox', { name: /name/i }), 'Saved Agent')
    await user.click(dialog.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expect(env.getNodeData().agent_binding).toEqual({
        binding_type: 'roster_agent',
        agent_id: 'saved-agent',
      }),
    )
    expect(await screen.findByRole('dialog', { name: 'Saved Agent' })).toBeVisible()
    expect(api.saveToRoster).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          new_agent_name: 'Saved Agent',
          save_strategy: 'save_to_roster',
          expected_config_revision: 'edited',
        }),
      }),
    )
  })

  it('keeps the reviewed version and inline binding when the roster save conflicts', async () => {
    const user = userEvent.setup()
    const copy = createComposer({
      agent_soul: published.agent_soul,
      config_revision: 'before-edit',
    })
    const saved = createComposer({
      ...copy,
      config_revision: 'reviewed',
      agent_soul: { ...copy.agent_soul, prompt: { system_prompt: 'Edited prompt' } },
    })
    api.loadComposer.mockResolvedValue(copy)
    api.saveComposer.mockResolvedValue(saved)
    api.saveToRoster.mockRejectedValue(
      createHttpError(new Response(null, { status: 409 }), {
        code: 'agent_version_conflict_error',
      }),
    )
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    seedInline(env, copy)
    env.render()
    await user.click(trigger())
    await replacePromptEditorText(
      await screen.findByRole('textbox', { name: 'agentV2.agentDetail.configure.prompt.label' }),
      'Edited prompt',
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(
      await screen.findByRole('menuitem', { name: 'agentRoster.roster.saveToRoster' }),
    )
    const dialog = within(
      await screen.findByRole('dialog', { name: 'agentRoster.roster.saveToRosterDialog.title' }),
    )
    const name = dialog.getByRole('textbox', { name: /name/i })
    await user.type(name, 'Saved Agent')
    act(() => seedInline(env, { ...saved, config_revision: 'concurrent' }))
    const submit = dialog.getByRole('button', { name: 'common.operation.save' })
    await user.click(submit)
    await waitFor(() => expect(api.saveToRoster).toHaveBeenCalledOnce())
    expect(api.saveToRoster).toHaveBeenCalledWith({
      params,
      body: expect.objectContaining({
        expected_config_revision: 'reviewed',
        save_strategy: 'save_to_roster',
      }),
    })
    await waitFor(() => expect(submit).toBeEnabled())
    expect(name).toHaveValue('Saved Agent')
    expect(env.getNodeData().agent_binding).toEqual(inlineBinding)
    expect(api.saveToRoster).toHaveBeenCalledOnce()
  })

  async function editInlineDraft() {
    const user = userEvent.setup()
    const original = createComposer({ config_revision: 'r1' })
    const env = environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: true }),
    })
    seedInline(env, original)
    api.loadComposer.mockResolvedValue(original)
    env.render()
    const textbox = await screen.findByRole('textbox', {
      name: 'agentV2.agentDetail.configure.prompt.label',
    })
    await replacePromptEditorText(textbox, 'Local instructions')
    return { user, textbox, router: env.router }
  }

  it('restores focus and keeps the draft after cancelling an offline discard', async () => {
    const { user, textbox } = await editInlineDraft()
    api.saveComposer.mockRejectedValueOnce(new TypeError('Offline'))
    const close = screen.getByRole('button', { name: 'common.operation.close' })
    await user.click(close)
    await user.click(await screen.findByRole('button', { name: 'permission.discard.keepEditing' }))
    await waitFor(() => expect(close).toHaveFocus())
    expect(textbox).toHaveTextContent('Local instructions')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()

    api.saveComposer.mockResolvedValueOnce(
      createComposer({ agent_soul: { prompt: { system_prompt: 'Local instructions' } } }),
    )
    await user.keyboard('{Enter}')
    await waitFor(() => expect(textbox).not.toBeInTheDocument())
    expect(api.saveComposer).toHaveBeenCalledTimes(2)
  })

  it('allows explicit discard when an inline save fails offline', async () => {
    const { user, textbox } = await editInlineDraft()
    api.saveComposer.mockRejectedValueOnce(new TypeError('Offline'))
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
    expect(textbox).toHaveTextContent('Local instructions')
    expect(screen.queryByText('workflow.draftConflict.unsaved')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'permission.discard.confirm' }))
    await waitFor(() => expect(textbox).not.toBeInTheDocument())
    expect(api.saveComposer).toHaveBeenCalledOnce()
  })

  async function openConflictingDraft() {
    const { user, textbox, router } = await editInlineDraft()
    api.saveComposer.mockRejectedValueOnce(createHttpError(new Response(null, { status: 409 })))
    api.loadComposer.mockResolvedValue(
      createComposer({
        config_revision: 'r2',
        agent_soul: { prompt: { system_prompt: 'Someone else edited' } },
      }),
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await screen.findByText('workflow.draftConflict.unsaved')
    expect(textbox).toHaveTextContent('Local instructions')
    return { user, textbox, router }
  }

  it('blocks Back after an inline save conflict until the user discards the draft', async () => {
    const { user, textbox, router } = await openConflictingDraft()

    await act(() => router.navigate(-1))
    await user.click(await screen.findByRole('button', { name: 'permission.discard.keepEditing' }))
    expect(router.state.location.pathname).toBe('/app/app-1/workflow')
    expect(textbox).toHaveTextContent('Local instructions')
    expect(screen.getByText('workflow.draftConflict.unsaved')).toBeVisible()

    await act(() => router.navigate(-1))
    await user.click(await screen.findByRole('button', { name: 'permission.discard.confirm' }))
    expect(await screen.findByRole('heading', { name: 'Apps' })).toBeVisible()
    expect(api.saveComposer).toHaveBeenCalledOnce()
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
  })

  it('keeps a conflicting inline draft until the editor confirms discarding it', async () => {
    const { user, textbox } = await openConflictingDraft()
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
    await user.keyboard('{Escape}')
    await user.click(await screen.findByRole('button', { name: 'permission.discard.keepEditing' }))
    expect(textbox).toHaveTextContent('Local instructions')
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await user.click(await screen.findByRole('button', { name: 'permission.discard.confirm' }))
    await waitFor(() => expect(textbox).not.toBeInTheDocument())
    expect(api.saveComposer).toHaveBeenCalledOnce()
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
  })

  it('reloads the latest inline draft only after confirmation and resumes saving at its revision', async () => {
    const { user } = await openConflictingDraft()
    api.loadComposer.mockResolvedValue(
      createComposer({
        config_revision: 'r3',
        agent_soul: { prompt: { system_prompt: 'Most recent instructions' } },
      }),
    )
    await user.click(screen.getByRole('button', { name: 'workflow.draftConflict.resolve' }))
    await user.click(
      await screen.findByRole('button', { name: 'workflow.draftConflict.confirmReload' }),
    )
    await screen.findByText('Most recent instructions')
    expect(screen.queryByText('workflow.draftConflict.unsaved')).not.toBeInTheDocument()
    const textbox = screen.getByRole('textbox', {
      name: 'agentV2.agentDetail.configure.prompt.label',
    })
    await replacePromptEditorText(textbox, 'Change after reload')
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() => expect(api.saveComposer).toHaveBeenCalledTimes(2))
    expect(api.saveComposer.mock.lastCall?.[0].body).toMatchObject({
      expected_config_revision: 'r3',
      agent_soul: { prompt: { system_prompt: 'Change after reload' } },
    })
  })

  it('updates the graph snapshot when the real inline workspace saves a changed prompt', async () => {
    const user = userEvent.setup()
    const env = environment({ data: createData({ agent_binding: inlineBinding }) })
    seedInline(env)
    api.saveComposer.mockResolvedValue(
      createComposer({
        binding: { ...createComposer().binding!, current_snapshot_id: 'snapshot-2' },
        agent_soul: { prompt: { system_prompt: 'New instructions' } },
      }),
    )
    env.render()
    await user.click(trigger())
    await screen.findByText('Follow the request')
    const dialog = within(screen.getByRole('dialog'))
    const editor = dialog.getByRole('textbox', {
      name: 'agentV2.agentDetail.configure.prompt.label',
    })
    await user.click(editor)
    await user.paste(' New instructions')
    await user.click(dialog.getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() =>
      expect(env.getNodeData().agent_binding).toEqual({
        ...inlineBinding,
        current_snapshot_id: 'snapshot-2',
      }),
    )
    expect(api.saveComposer).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: expect.stringContaining('New instructions'),
            }),
          }),
        }),
      }),
    )
  })

  it('recovers an inline panel requested by the workflow graph', async () => {
    const env = environment({
      data: createData({ agent_binding: inlineBinding, _openInlineAgentPanel: true }),
    })
    seedInline(env)
    env.render()
    expect(await screen.findByText('Follow the request')).toBeVisible()
    await waitFor(() => expect(env.getNodeData()._openInlineAgentPanel).toBe(false))
  })
})
