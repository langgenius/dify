import type { AgentCallCandidateRef } from '@dify/contracts/api/console/agent/types.gen'
import { focusManager, onlineManager } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { replacePromptEditorText } from '@/app/components/base/prompt-editor/plugins/__tests__/test-helpers'
import { AgentPermission } from '@/features/agent-v2/acl'
import { consoleQuery } from '@/service/console'
import { createExternalAgentAsset, createExternalAgentDetail } from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import {
  api,
  buildDraftKey,
  changeMode,
  chatInput,
  cleanupConfigureTest,
  complete,
  composerKey,
  confirm,
  createBuildDraft,
  createComposer,
  createEnvironment,
  createSoul,
  modeButton,
  prefix,
  promptEditor,
  receive,
  restartButton,
  send,
  setupConfigureTest,
  ssePost,
} from './configure-test-env'

beforeEach(setupConfigureTest)
afterEach(cleanupConfigureTest)

describe('Shared draft and private sessions', () => {
  const draftAt = (updatedAt: number) => ({
    id: 'draft-1',
    agent_id: 'agent-1',
    draft_type: 'draft' as const,
    updated_at: updatedAt,
  })

  // spec: agent-v2-authoring/another-edit-arrives-before-a-save-completes
  it('waits for the last edit before showing the confirmed draft save time', async () => {
    const env = createEnvironment()
    const first = createDeferred<ReturnType<typeof createComposer>>()
    const second = createDeferred<ReturnType<typeof createComposer>>()
    api.syncSharedDraft.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    env.render()
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'true'))
    await replacePromptEditorText(promptEditor(), 'First edit')
    await waitFor(() => expect(api.syncSharedDraft).toHaveBeenCalledOnce())
    expect(screen.getByText(`${prefix}.publishBar.syncing`)).toBeVisible()
    await replacePromptEditorText(promptEditor(), 'Second edit')
    await act(async () => first.resolve({ ...createComposer(), draft: draftAt(1710000100) }))
    await waitFor(() => expect(api.syncSharedDraft).toHaveBeenCalledTimes(2))
    expect(screen.getByText(`${prefix}.publishBar.syncing`)).toBeVisible()
    expect(screen.queryByText(/publishBar\.saved/)).not.toBeInTheDocument()

    await act(async () => second.resolve({ ...createComposer(), draft: draftAt(1710000200) }))
    expect(await screen.findByText(/publishBar\.savedAt/)).toBeVisible()
    expect(env.queryClient.getQueryData(composerKey)?.draft?.updated_at).toBe(1710000200)
  })

  // spec: agent-v2-authoring/a-pending-edit-loses-its-connection
  it('keeps offline edits unsynced until the reconnected editor receives confirmation', async () => {
    const user = userEvent.setup()
    const env = createEnvironment()
    const save = createDeferred<ReturnType<typeof createComposer>>()
    api.syncSharedDraft.mockReturnValueOnce(save.promise)
    env.render()
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'true'))
    act(() => {
      env.disconnectCollaboration()
    })
    await replacePromptEditorText(promptEditor(), 'Offline edit')
    expect(screen.getByText(`${prefix}.publishBar.notSynced`)).toBeVisible()
    expect(screen.queryByText(/publishBar\.saved/)).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: `${prefix}.collaboration.reconnect` }))
    expect(await screen.findByText(`${prefix}.publishBar.syncing`)).toBeVisible()
    await act(async () => save.resolve({ ...createComposer(), draft: draftAt(1710000300) }))
    expect(await screen.findByText(/publishBar\.savedAt/)).toBeVisible()
    expect(promptEditor()).toHaveTextContent('Offline edit')
  })

  // spec: agent-v2-authoring/a-pending-edit-loses-its-connection
  it('replaces the previous save time when a shared edit fails', async () => {
    const env = createEnvironment({ composer: { ...createComposer(), draft: draftAt(1710000100) } })
    api.syncSharedDraft.mockRejectedValueOnce(new Error('Save failed'))
    env.render()
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'true'))
    expect(screen.getByText(/publishBar\.savedAt/)).toBeVisible()
    await replacePromptEditorText(promptEditor(), 'Unconfirmed edit')
    expect(await screen.findByText(`${prefix}.publishBar.notSynced`)).toBeVisible()
    expect(screen.queryByText(/publishBar\.saved/)).not.toBeInTheDocument()
  })

  // spec: agent-v2-authoring/a-collaborator-saves-the-draft
  it('shows the saved time from a remote draft without refetching the composer', async () => {
    const env = createEnvironment()
    env.render()
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'true'))
    act(() => env.updateSharedDraft(createSoul('Remote edit'), draftAt(1710000400)))
    expect(await screen.findByText(/publishBar\.savedAt/)).toBeVisible()
    expect(env.queryClient.getQueryData(composerKey)?.draft?.updated_at).toBe(1710000400)
    expect(api.getComposer).not.toHaveBeenCalled()
  })

  it('updates shared configuration and publication while preserving the Preview conversation and chat input', async () => {
    const user = userEvent.setup()
    const env = createEnvironment()
    env.render('?mode=preview')
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'true'))
    await send(user, 'preview')
    await receive(0, 'preview-1', 'My private answer')
    await complete()
    await user.type(chatInput('preview'), 'My next question')
    const remoteSoul = createSoul('Instructions edited by Bob')
    api.getComposer.mockResolvedValue({
      ...createComposer(remoteSoul),
      active_config_is_published: true,
      active_config_snapshot: { id: 'published-by-bob', version: 3 },
    })

    await act(async () => {
      env.updateSharedDraft(remoteSoul)
      env.notifyPublication()
    })

    await waitFor(() => expect(promptEditor()).toHaveTextContent('Instructions edited by Bob'))
    expect(screen.getByText('My private answer')).toBeVisible()
    expect(chatInput('preview')).toHaveValue('My next question')
    expect(api.refresh).not.toHaveBeenCalled()
    expect(api.discard).not.toHaveBeenCalled()
    await user.click(chatInput('preview'))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(ssePost).toHaveBeenCalledTimes(2))
    expect(ssePost.mock.calls[1]?.[1].body).toMatchObject({ conversation_id: 'preview-1' })
  })

  it('stages remote edits and publication without replacing a private Build result or chat input', async () => {
    const user = userEvent.setup()
    const env = createEnvironment({ buildDraft: createBuildDraft() })
    env.render()
    expect(await screen.findByText('Earlier answer')).toBeVisible()
    await user.type(chatInput(), 'My private Build request')
    const remoteSoul = createSoul('Other editors shared instructions')
    api.getComposer.mockResolvedValue(createComposer(remoteSoul))

    await act(async () => {
      env.updateSharedDraft(remoteSoul)
      env.notifyPublication()
    })

    await waitFor(() => expect(api.getComposer).toHaveBeenCalled())
    expect(promptEditor()).toHaveTextContent('Built instructions')
    expect(chatInput()).toHaveValue('My private Build request')
    expect(screen.getByText('Earlier answer')).toBeVisible()
    expect(api.refresh).not.toHaveBeenCalled()
    expect(api.discard).not.toHaveBeenCalled()
    expect(api.syncSharedDraft).not.toHaveBeenCalled()
  })
})

describe('Configure page loading and access', () => {
  it('checks the build draft while waiting for the composer', async () => {
    createEnvironment({ composer: null }).render()
    expect(
      screen.getByRole('region', { name: 'agentV2.agentDetail.sections.configure' }),
    ).toHaveAttribute('aria-busy', 'true')
    expect(
      screen.getByRole('progressbar', { name: 'agentV2.agentDetail.sections.configure' }),
    ).toBeVisible()
    expect(
      screen.queryByRole('textbox', { name: `${prefix}.prompt.label` }),
    ).not.toBeInTheDocument()
    await waitFor(() => expect(api.getBuildDraft).toHaveBeenCalled())
  })

  it('waits for the active build draft before initializing the editor', async () => {
    const env = createEnvironment()
    const draft = createDeferred<ReturnType<typeof createBuildDraft>>()
    api.getBuildDraft.mockReturnValue(draft.promise)
    env.render()
    expect(
      screen.getByRole('progressbar', { name: 'agentV2.agentDetail.sections.configure' }),
    ).toBeVisible()
    await act(async () => draft.resolve(createBuildDraft()))
    expect(
      await screen.findByRole('textbox', { name: `${prefix}.prompt.label` }),
    ).toHaveTextContent('Built instructions')
    expect(promptEditor()).toHaveAttribute('contenteditable', 'false')
  })

  it('recovers the editable composer after an initial request failure', async () => {
    const env = createEnvironment({ composer: null })
    api.getComposer.mockRejectedValue(new Error('request failed'))
    env.render('?mode=preview')
    await waitFor(() => expect(promptEditor()).toHaveAttribute('contenteditable', 'false'))
    api.getComposer.mockResolvedValue(createComposer(createSoul('Recovered instructions')))
    await act(async () => {
      await env.queryClient.refetchQueries({ queryKey: composerKey })
    })
    await waitFor(() => expect(promptEditor()).toHaveTextContent('Recovered instructions'))
    expect(promptEditor()).toHaveAttribute('contenteditable', 'true')
  })

  it('restores Preview from the URL without querying a build draft', () => {
    createEnvironment().render('?mode=preview')
    expect(modeButton('preview')).toBeChecked()
    expect(chatInput('preview')).toBeVisible()
    expect(
      screen.queryByRole('textbox', { name: `${prefix}.build.inputPlaceholder` }),
    ).not.toBeInTheDocument()
    expect(api.getBuildDraft).not.toHaveBeenCalled()
  })

  it('preserves unrelated URL parameters when switching modes before a build run', async () => {
    const user = userEvent.setup()
    const view = createEnvironment().render('?source=shared-link')
    await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
    await changeMode(user, 'preview')
    expect(view.onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('mode')).toBe('preview')
    expect(view.onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('source')).toBe('shared-link')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await changeMode(user, 'build')
    await waitFor(() => expect(modeButton('build')).toBeChecked())
    expect(view.onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('mode')).toBe(false)
    expect(view.onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.get('source')).toBe('shared-link')
  })

  it('falls back to Build when the agent preview capability is disabled', async () => {
    createEnvironment({ previewEnabled: false }).render('?mode=preview')
    await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
    expect(modeButton('preview')).toBeDisabled()
    expect(modeButton('build')).toBeChecked()
    expect(
      await screen.findByRole('textbox', { name: `${prefix}.build.inputPlaceholder` }),
    ).toBeVisible()
  })

  it('opens Preview when the agent preview capability is enabled', async () => {
    createEnvironment({ previewEnabled: true }).render('?mode=preview')
    await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
    expect(modeButton('preview')).toBeEnabled()
    expect(modeButton('preview')).toBeChecked()
    expect(chatInput('preview')).toBeVisible()
  })

  it.each([
    [AgentPermission.Edit, true, false, false],
    [AgentPermission.TestAndRun, false, true, false],
    [AgentPermission.ReleaseAndVersion, false, false, true],
  ] as const)(
    'keeps edit, run and publish independent for %s',
    async (permission, canEdit, canRun, canPublish) => {
      createEnvironment({ permissions: [AgentPermission.Preview, permission] }).render()
      await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
      expect(promptEditor()).toHaveAttribute('contenteditable', String(canEdit))
      expect(modeButton('build')).toBeDisabled()
      expect(screen.queryByRole('button', { name: 'agentV2.agentDetail.publish' }) !== null).toBe(
        canPublish,
      )
      expect(
        screen.queryByRole('textbox', {
          name: new RegExp(`${prefix}.preview.inputPlaceholder`),
        }) !== null,
      ).toBe(canRun)
      expect(api.saveComposer).not.toHaveBeenCalled()
    },
  )

  async function previewUnstartedCall({
    kind,
    reason,
    edit,
    cached = false,
  }: {
    kind: AgentCallCandidateRef['kind']
    reason: string
    edit: boolean
    cached?: boolean
  }) {
    const user = userEvent.setup()
    const env = createEnvironment({
      permissions: [
        AgentPermission.Preview,
        AgentPermission.TestAndRun,
        ...(edit ? [AgentPermission.Edit] : []),
      ],
    })
    const asset = createExternalAgentAsset({ enabled: false, name: 'Delivery analyst' })
    const references = {
      items: [{ target: { id: asset.id, kind }, name: asset.name, state: 'disabled' as const }],
    }
    api.getCallAgentReferences.mockResolvedValue(references)
    if (cached) {
      env.queryClient.setQueryData(
        consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryKey({
          input: { params: { agent_id: 'agent-1' } },
        }),
        references,
      )
    }
    env.queryClient.setQueryData(
      consoleQuery.externalAgents.byAgentId.get.queryKey({
        input: { params: { agent_id: asset.id } },
      }),
      createExternalAgentDetail({ asset }),
    )
    env.render('?mode=preview')
    await send(user, 'preview')
    await waitFor(() => expect(ssePost).toHaveBeenCalledOnce())
    await act(async () => {
      ssePost.mock.calls[0]![2].onAgentCall?.({
        conversation_id: 'preview-1',
        message_id: 'message-0',
        task_id: 'task-0',
        data: {
          call_id: 'call-1',
          target_kind: kind,
          target_id: asset.id,
          status: 'not_executed',
          status_details: { lifecycle_status: 'not_executed', reason },
          reply_state: 'no_reply',
          created_at: '2026-12-18T02:55:37Z',
        },
      })
    })
    const trigger = await screen.findByRole('button', { name: /toolCallLimit.notExecuted/ })
    await user.click(trigger)
    return { asset, trigger }
  }

  it.each([
    { kind: 'dify', reason: 'deleted', edit: false, cached: false },
    { kind: 'external', reason: 'disabled', edit: false, cached: true },
    { kind: 'dify', reason: 'forbidden', edit: true, cached: false },
    { kind: 'external', reason: 'forbidden', edit: true, cached: false },
  ] as const)(
    'skips preview directory lookups for $kind $reason (edit: $edit, cached: $cached)',
    async (options) => {
      const { asset, trigger } = await previewUnstartedCall(options)
      expect(api.getCallAgentReferences).not.toHaveBeenCalled()
      expect(screen.queryByText(asset.name)).not.toBeInTheDocument()
      expect(trigger).not.toHaveTextContent(asset.id)
      expect(screen.getByRole('note')).not.toHaveTextContent(asset.name)
    },
  )

  it('shows a disabled target by its readable name in Preview', async () => {
    const { asset, trigger } = await previewUnstartedCall({
      kind: 'external',
      reason: 'disabled',
      edit: true,
    })
    expect(await within(trigger).findByText(asset.name)).toBeVisible()
    expect(api.getCallAgentReferences).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: 'agent-1' },
    })
  })

  it('keeps the normal draft editable when the build draft is missing despite existing chat history', async () => {
    createEnvironment().render()
    expect(
      await screen.findByRole('textbox', { name: `${prefix}.prompt.label` }),
    ).toHaveTextContent('Draft instructions')
    expect(promptEditor()).toHaveAttribute('contenteditable', 'true')
    expect(screen.queryByRole('button', { name: 'custom.apply' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'agentV2.agentDetail.publish' })).toBeEnabled()
  })

  it('saves Create agents as needed from the editable shared draft', async () => {
    const user = userEvent.setup()
    createEnvironment().render('?mode=preview')
    api.saveComposer.mockImplementation(async ({ body }) => {
      const saved = createComposer(body.agent_soul)
      api.getComposer.mockResolvedValue(saved)
      return saved
    })
    const toggle = await screen.findByRole('switch', {
      name: `${prefix}.callAgents.temporaryAgents.title`,
    })
    expect(toggle).not.toBeChecked()
    await user.click(toggle)
    await waitFor(() => expect(toggle).toBeChecked())
    expect(api.saveComposer).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { agent_id: 'agent-1' },
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({ allow_temporary_agents: true }),
        }),
      }),
    )
  })

  it('shows the current Call agent status in a read-only Build draft', async () => {
    const asset = createExternalAgentAsset({ enabled: false })
    const candidate: AgentCallCandidateRef = { agent_id: asset.id, kind: 'external' }
    const deletedCandidate: AgentCallCandidateRef = {
      agent_id: '66666666-6666-4666-8666-666666666666',
      kind: 'dify',
    }
    const savedCalls = { call_agents: [candidate, deletedCandidate] }
    const env = createEnvironment({
      composer: createComposer(createSoul('Draft instructions', savedCalls)),
      buildDraft: createBuildDraft(
        createSoul('Built instructions', { ...savedCalls, allow_temporary_agents: true }),
      ),
    })
    api.getCallAgentReferences.mockResolvedValue({
      items: [
        { target: { id: asset.id, kind: 'external' }, name: asset.name, state: 'disabled' },
        { target: { id: deletedCandidate.agent_id, kind: 'dify' }, state: 'deleted' },
      ],
    })
    env.queryClient.setQueryData(
      consoleQuery.externalAgents.byAgentId.get.queryKey({
        input: { params: { agent_id: asset.id } },
      }),
      createExternalAgentDetail({ asset }),
    )

    env.render()

    expect(promptEditor()).toHaveAttribute('contenteditable', 'false')
    const details = await screen.findByRole('button', { name: new RegExp(asset.name) })
    expect(within(details).getByText('agentRoster.external.filters.disabled')).toBeVisible()
    expect(screen.getByText(`${prefix}.callAgents.status.deleted`)).toBeVisible()
    expect(api.getCallAgentReferences).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: 'agent-1' },
    })
    expect(
      screen.queryByRole('button', { name: `${prefix}.callAgents.add` }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: `${prefix}.callAgents.selectAgent` }),
    ).not.toBeInTheDocument()
    const toggle = screen.getByRole('switch', {
      name: `${prefix}.callAgents.temporaryAgents.title`,
    })
    expect(toggle).toBeChecked()
    expect(toggle).toHaveAttribute('aria-disabled', 'true')
  })

  it('does not refresh a stale build draft on window focus or reconnect', async () => {
    const env = createEnvironment({ buildDraft: createBuildDraft() })
    env.render()
    await act(async () => {
      await env.queryClient.invalidateQueries({ queryKey: buildDraftKey, refetchType: 'none' })
      focusManager.setFocused(false)
      focusManager.setFocused(true)
      onlineManager.setOnline(false)
      onlineManager.setOnline(true)
    })
    expect(api.getBuildDraft).not.toHaveBeenCalled()
    expect(promptEditor()).toHaveTextContent('Built instructions')
  })
})

describe('Configure chat sessions', () => {
  it('keeps keyboard focus on the mode control when entering Preview', async () => {
    const user = userEvent.setup()
    createEnvironment({ conversationId: null }).render()
    await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
    await user.click(modeButton('build'))
    await user.keyboard('{ArrowRight}')
    await waitFor(() => expect(modeButton('preview')).toBeChecked())
    await waitFor(() => expect(chatInput('preview')).toBeVisible())
    expect(modeButton('preview')).toHaveFocus()
  })

  it('runs and restarts Preview through its own conversation without creating a build draft', async () => {
    const user = userEvent.setup()
    createEnvironment().render('?mode=preview')
    expect(restartButton()).toBeDisabled()
    await send(user, 'preview')
    await receive(0, 'preview-1', 'Preview answer')
    await complete()
    expect(await screen.findByText('Preview answer')).toBeVisible()
    expect(ssePost).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      expect.objectContaining({ body: expect.objectContaining({ query: 'Review this tender' }) }),
      expect.anything(),
    )
    expect(api.track).toHaveBeenCalledWith('agent_preview_mode_run', {
      agent_scope: 'global',
    })
    expect(promptEditor()).toHaveAttribute('contenteditable', 'true')
    expect(api.checkout).not.toHaveBeenCalled()
    await user.click(restartButton())
    await waitFor(() => expect(screen.queryByText('Preview answer')).not.toBeInTheDocument())
    expect(api.refresh).not.toHaveBeenCalled()
    expect(restartButton()).toBeDisabled()
    await send(user, 'preview')
    await waitFor(() => expect(ssePost).toHaveBeenCalledTimes(2))
    expect(ssePost.mock.calls[1]?.[1].body).toEqual(
      expect.objectContaining({ conversation_id: '', parent_message_id: null }),
    )
    await receive(1, 'preview-2', 'New preview answer')
    await complete(1)
    await changeMode(user, 'build')
    await waitFor(() => expect(modeButton('build')).toBeChecked())
    expect(api.refresh).toHaveBeenLastCalledWith({ params: { agent_id: 'agent-1' } })
  })

  it('clears Build through confirmation and leaves later Preview messages intact', async () => {
    const user = userEvent.setup()
    createEnvironment().render()
    // The answer renders through the lazily imported Markdown renderer, whose first import can
    // take longer than the default lookup timeout when this test runs on its own.
    expect(await screen.findByText('Earlier answer', {}, { timeout: 5000 })).toBeVisible()
    await user.click(restartButton())
    expect(api.refresh).not.toHaveBeenCalled()
    await confirm(user)
    await waitFor(() => expect(screen.queryByText('Earlier answer')).not.toBeInTheDocument())
    await changeMode(user, 'preview')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await send(user, 'preview')
    await receive(0, 'preview-1', 'A new preview answer')
    await complete()
    expect(await screen.findByText('A new preview answer')).toBeVisible()
    expect(api.discard).not.toHaveBeenCalled()
  })

  it('starts a fresh Preview conversation when the page is closed and reopened', async () => {
    const user = userEvent.setup()
    const view = createEnvironment().render('?mode=preview')
    await send(user, 'preview')
    await receive(0, 'preview-1', 'Previous preview answer')
    await complete()
    expect(await screen.findByText('Previous preview answer')).toBeVisible()
    view.show(false)
    expect(screen.queryByText('Previous preview answer')).not.toBeInTheDocument()
    view.show(true)
    await send(user, 'preview', 'New preview request')
    await waitFor(() => expect(ssePost).toHaveBeenCalledTimes(2))
    expect(ssePost.mock.calls[1]?.[1].body).toMatchObject({ conversation_id: '' })
    expect(screen.queryByText('Previous preview answer')).not.toBeInTheDocument()
  })

  it('does not enable restart for an empty Build conversation', async () => {
    const user = userEvent.setup()
    createEnvironment({ conversationId: null }).render()
    await screen.findByRole('textbox', { name: `${prefix}.prompt.label` })
    expect(restartButton()).toBeDisabled()
    await user.click(restartButton())
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(api.refresh).not.toHaveBeenCalled()
  })

  it('restores the normal composer and keeps a stale build draft hidden until a new run', async () => {
    const user = userEvent.setup()
    createEnvironment({ buildDraft: createBuildDraft() }).render('?mode=preview')
    expect(promptEditor()).toHaveTextContent('Draft instructions')
    await changeMode(user, 'build')
    await waitFor(() => expect(modeButton('build')).toBeChecked())
    expect(promptEditor()).toHaveTextContent('Draft instructions')
    expect(promptEditor()).toHaveAttribute('contenteditable', 'true')
    expect(screen.queryByRole('button', { name: 'custom.apply' })).not.toBeInTheDocument()
    expect(api.checkout).not.toHaveBeenCalled()
    await changeMode(user, 'preview')
    expect(modeButton('preview')).toBeChecked()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(api.discard).not.toHaveBeenCalled()
  })

  it('shows active Build chat features as read-only using the build snapshot', async () => {
    const user = userEvent.setup()
    createEnvironment({
      composer: createComposer(
        createSoul('Draft instructions', { app_features: { opening_statement: 'Draft opening' } }),
      ),
      buildDraft: createBuildDraft(
        createSoul('Built instructions', { app_features: { opening_statement: 'Build opening' } }),
      ),
    }).render()
    await user.click(screen.getByRole('button', { name: `${prefix}.preview.chatFeatures` }))
    const panel = within(
      await screen.findByRole('dialog', { name: `${prefix}.chatFeatures.title` }),
    )
    expect(panel.getByText('Build opening')).toBeVisible()
    const opener = panel.getByRole('switch', { name: 'appDebug.feature.conversationOpener.title' })
    expect(opener).toHaveAttribute('aria-disabled', 'true')
    await user.click(opener)
    expect(opener).toBeChecked()
    expect(api.saveComposer).not.toHaveBeenCalled()
  })
})
