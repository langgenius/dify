import type { ConversationItem } from '../../types'
import { act, waitFor } from '@testing-library/react'
import { createDifyBuilderRuntime } from '@/test/fixtures/dify-builder'
import {
  builderDefaultModelQueryKey,
  builderModel,
  builderModelListQueryKey,
  createBuilderQueryClient,
} from '../../__tests__/model-fixtures'
import {
  difyBuilderCanRetryPromptAtom,
  difyBuilderDraftAtom,
  difyBuilderErrorAtom,
  difyBuilderRuntimeAtom,
  difyBuilderSendDraftAtom,
} from '../../state'
import {
  difyBuilderActiveSessionIdAtom,
  difyBuilderConversationAtom,
  difyBuilderConversationHasMoreAtom,
  difyBuilderSessionBusyAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
} from '../state'
import {
  commandStartedEvent,
  conversationPage,
  createControlledEventStream,
  createSessionView,
  renderSessionHook,
  stateEvent,
  streamOf,
} from './fixtures'

const clientMocks = vi.hoisted(() => ({
  create: vi.fn(),
  get: vi.fn(),
  conversation: vi.fn(),
  stream: vi.fn(),
  action: vi.fn(),
  message: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { createMockBuilderConsole } = await import('./mock-console')
  return createMockBuilderConsole(actual, {
    post: clientMocks.create,
    bySessionId: {
      get: clientMocks.get,
      conversation: { get: clientMocks.conversation },
      stream: { get: clientMocks.stream },
      actions: { post: clientMocks.action },
      messages: { post: clientMocks.message },
    },
  })
})

describe('useDifyBuilderSessionController lifecycle', () => {
  it('keeps a completed conversation pointer and restores durable history', async () => {
    const completed = createSessionView({
      run_status: 'complete',
      canvas_read_only: false,
      conversation_last_seq: 0,
    })
    clientMocks.get.mockResolvedValue(completed)
    clientMocks.conversation.mockResolvedValue(
      conversationPage([
        {
          seq: 0,
          at_version: 1,
          kind: 'user',
          payload: { text: 'Original request', turn_id: 'original-turn' },
        },
      ]),
    )
    const { result, store } = renderSessionHook()
    await act(async () => {
      expect(await result.current.restore('session-1')).toBe(true)
    })
    expect(store.get(difyBuilderActiveSessionIdAtom)).toBe('session-1')
    expect(store.get(difyBuilderConversationAtom)[0]?.payload).toMatchObject({
      text: 'Original request',
    })
    expect(clientMocks.create).not.toHaveBeenCalled()
  })

  beforeEach(() => {
    vi.resetAllMocks()
    clientMocks.conversation.mockResolvedValue(conversationPage())
  })

  it('refreshes model availability after a rejected creation and can retry in the same app', async () => {
    clientMocks.create.mockRejectedValueOnce({
      data: {
        status: 400,
        body: { status: 400, code: 'builder_model_unavailable', message: 'Provider changed' },
      },
    })
    const queryClient = createBuilderQueryClient()
    const { result, store } = renderSessionHook(undefined, undefined, { queryClient })

    await act(async () => {
      expect(
        await result.current.startBuild('app-1', 'Build an expense assistant', builderModel),
      ).toBe(false)
    })

    expect(store.get(difyBuilderSessionLastErrorAtom)).toEqual({
      code: 'builder_model_unavailable',
    })
    expect(store.get(difyBuilderSessionBusyAtom)).toBe(false)
    expect(store.get(difyBuilderSessionViewAtom)).toBeNull()
    expect(store.get(difyBuilderActiveSessionIdAtom)).toBeNull()
    expect(queryClient.getQueryState(builderDefaultModelQueryKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(builderModelListQueryKey)?.isInvalidated).toBe(true)
    expect(clientMocks.get).not.toHaveBeenCalled()
    expect(clientMocks.create).toHaveBeenCalledOnce()

    const waiting = createSessionView({ run_status: 'waiting_input', canvas_read_only: false })
    clientMocks.create.mockResolvedValueOnce(
      streamOf(commandStartedEvent(waiting), stateEvent(waiting)),
    )
    await act(async () => {
      expect(
        await result.current.startBuild('app-1', 'Build an expense assistant', builderModel),
      ).toBe(true)
    })
    expect(store.get(difyBuilderSessionLastErrorAtom)).toBe('')
    expect(store.get(difyBuilderSessionViewAtom)?.session_id).toBe('session-1')
    expect(clientMocks.create).toHaveBeenCalledTimes(2)
  })

  it.each([
    { code: 'builder_model_availability_unknown', canRetry: true },
    { code: 'builder_model_not_allowed', canRetry: false },
  ])(
    'restores the opening prompt and selects recovery by code for $code',
    async ({ code, canRetry }) => {
      const prompt = 'Build a support workflow'
      clientMocks.create.mockRejectedValueOnce({
        data: { status: 400, code, message: 'Model request failed.' },
      })
      const queryClient = createBuilderQueryClient()
      const { result, store } = renderSessionHook(undefined, undefined, { queryClient })
      store.set(difyBuilderRuntimeAtom, createDifyBuilderRuntime({ session: result.current }))
      store.set(difyBuilderDraftAtom, prompt)
      await act(async () => {
        expect(await store.set(difyBuilderSendDraftAtom, builderModel)).toBe(false)
      })
      expect(store.get(difyBuilderDraftAtom)).toBe(prompt)
      expect(store.get(difyBuilderCanRetryPromptAtom)).toBe(canRetry)
      expect(queryClient.getQueryState(builderModelListQueryKey)?.isInvalidated).toBe(true)
      expect(clientMocks.create).toHaveBeenCalledOnce()
    },
  )

  it('keeps an unsent prompt when draft sync fails after a failed session restore', async () => {
    const prepare = (saveDraft: boolean) =>
      saveDraft ? Promise.reject(new Error('Draft sync failed')) : Promise.resolve()
    clientMocks.stream.mockRejectedValueOnce({ status: 403 })
    const { result, store } = renderSessionHook(prepare, undefined, { scripted: false })
    store.set(difyBuilderRuntimeAtom, createDifyBuilderRuntime({ session: result.current }))

    await act(async () => {
      expect(await result.current.restore('previous-session')).toBe(false)
    })
    expect(store.get(difyBuilderActiveSessionIdAtom)).toBe('previous-session')
    expect(store.get(difyBuilderSessionViewAtom)).toBeNull()

    store.set(difyBuilderDraftAtom, 'Build a new workflow')
    await act(async () => {
      expect(await store.set(difyBuilderSendDraftAtom, builderModel)).toBe(false)
    })

    expect(clientMocks.create).not.toHaveBeenCalled()
    expect(store.get(difyBuilderSessionLastErrorAtom)).toBe('Draft sync failed')
    expect(store.get(difyBuilderDraftAtom)).toBe('Build a new workflow')
  })

  it.each([
    { endpoint: 'stream', status: 403, code: 'forbidden' },
    { endpoint: 'action', status: 409, code: 'conflict' },
    { endpoint: 'action', status: 400, code: 'builder_model_availability_unknown' },
  ] as const)(
    'does not offer the saved opening prompt again when $endpoint fails with $code',
    async ({ endpoint, status, code }) => {
      const view = createSessionView({
        run_status: 'waiting_input',
        canvas_read_only: false,
        last_command_id: '',
      })
      const stream = createControlledEventStream()
      stream.push({ event: 'session_ready', data: view })
      clientMocks.create.mockResolvedValueOnce({ session: view, requires_start: true })
      clientMocks.stream.mockResolvedValue(stream.iterable)
      clientMocks[endpoint].mockRejectedValueOnce({ data: { status, code } })
      clientMocks.get.mockRejectedValue(new Error('Snapshot unavailable'))
      const { result, store } = renderSessionHook(undefined, undefined, { scripted: false })
      store.set(difyBuilderRuntimeAtom, createDifyBuilderRuntime({ session: result.current }))
      store.set(difyBuilderDraftAtom, 'Build a support workflow')

      await act(async () => {
        expect(await store.set(difyBuilderSendDraftAtom, builderModel)).toBe(false)
      })

      expect(clientMocks[endpoint]).toHaveBeenCalledOnce()
      expect(store.get(difyBuilderActiveSessionIdAtom)).toBe(view.session_id)
      expect(store.get(difyBuilderDraftAtom)).toBe('')
      expect(store.get(difyBuilderCanRetryPromptAtom)).toBe(false)
    },
  )

  it.each([
    { code: 'builder_model_unavailable', refresh: true },
    { code: 'builder_model_not_allowed', refresh: true },
    { code: 'builder_model_availability_unknown', refresh: true },
    { code: 'builder_model_invocation_failed', refresh: false },
  ])(
    'refreshes workspace models only for streamed admission failures: $code',
    async ({ code, refresh }) => {
      const view = createSessionView({ run_status: 'waiting_input' })
      clientMocks.get.mockResolvedValue(view)
      clientMocks.create.mockResolvedValueOnce(
        streamOf(commandStartedEvent(view), {
          event: 'error',
          data: {
            session_id: view.session_id,
            command_id: 'command-1',
            code,
            message: 'Model error',
          },
        }),
      )
      const queryClient = createBuilderQueryClient()
      const { result, store } = renderSessionHook(undefined, undefined, { queryClient })

      await act(async () => {
        expect(await result.current.startBuild('app-1', 'Build a workflow', builderModel)).toBe(
          false,
        )
      })

      expect(store.get(difyBuilderSessionLastErrorAtom)).toMatchObject({ code })
      expect(queryClient.getQueryState(builderDefaultModelQueryKey)?.isInvalidated).toBe(refresh)
      expect(queryClient.getQueryState(builderModelListQueryKey)?.isInvalidated).toBe(refresh)
    },
  )

  it.each([false, true])(
    'preserves a streamed model failure and only offers to resend an uncommitted turn (committed=%s)',
    async (committed) => {
      const waiting = createSessionView({ run_status: 'waiting_input', canvas_read_only: false })
      const prompt = 'Build a support workflow'
      clientMocks.get.mockResolvedValue(waiting)
      clientMocks.message.mockImplementationOnce(({ body }) => {
        if (committed) {
          clientMocks.get.mockResolvedValue({ ...waiting, version: 2, conversation_last_seq: 0 })
          clientMocks.conversation.mockResolvedValue(
            conversationPage([
              {
                kind: 'user',
                seq: 0,
                at_version: 2,
                payload: { text: prompt, turn_id: body.client_turn_id },
              },
            ]),
          )
        }
        return streamOf(commandStartedEvent(waiting), {
          event: 'error',
          data: {
            session_id: waiting.session_id,
            command_id: 'command-1',
            message: 'Builder model invocation failed.',
            code: 'builder_model_invocation_failed',
            recoverable: true,
          },
        })
      })
      const { result, store } = renderSessionHook()
      store.set(difyBuilderRuntimeAtom, createDifyBuilderRuntime({ session: result.current }))
      store.set(difyBuilderDraftAtom, prompt)
      await act(async () => {
        expect(await result.current.restore(waiting.session_id)).toBe(true)
        expect(await store.set(difyBuilderSendDraftAtom, builderModel)).toBe(false)
      })
      expect(store.get(difyBuilderSessionLastErrorAtom)).toMatchObject({
        code: 'builder_model_invocation_failed',
      })
      expect(store.get(difyBuilderErrorAtom)).toBe('')
      expect(store.get(difyBuilderDraftAtom)).toBe(committed ? '' : prompt)
      expect(store.get(difyBuilderCanRetryPromptAtom)).toBe(!committed)
      expect(clientMocks.message).toHaveBeenCalledOnce()
    },
  )

  it('accepts a terminal error when GET confirms the same command durably advanced', async () => {
    const waiting = createSessionView({
      version: 2,
      run_status: 'waiting_input',
    })
    const latest = createSessionView({
      ...waiting,
      version: 3,
      last_command_id: 'command-1',
    })
    clientMocks.action.mockResolvedValue(
      streamOf(commandStartedEvent(waiting), {
        event: 'error',
        data: {
          code: 'command_finished_unavailable',
          message: 'step failed',
          session_id: waiting.session_id,
          command_id: 'command-1',
        },
      }),
    )
    clientMocks.get.mockResolvedValue(latest)
    const { result, store } = renderSessionHook()
    act(() => {
      store.set(difyBuilderSessionViewAtom, waiting)
      store.set(difyBuilderActiveSessionIdAtom, waiting.session_id)
    })

    await act(async () => {
      expect(await result.current.runAction('approve_plan')).toBe(true)
    })

    expect(clientMocks.get).toHaveBeenCalledOnce()
    expect(store.get(difyBuilderSessionViewAtom)).toEqual(latest)
    expect(store.get(difyBuilderSessionLastErrorAtom)).toBe('')
  })

  it('rejects an unexpected command EOF when reconciliation shows no advance', async () => {
    const started = createSessionView()
    const unchanged = createSessionView({
      run_status: 'waiting_input',
    })
    clientMocks.create.mockResolvedValue(streamOf(commandStartedEvent(started)))
    clientMocks.get.mockResolvedValue(unchanged)
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.startBuild('app-1', 'Build a support workflow')).toBe(false)
    })

    expect(store.get(difyBuilderSessionViewAtom)).toEqual(unchanged)
    expect(store.get(difyBuilderSessionLastErrorAtom)).toContain('terminal event')
  })

  it('does not treat another command version as success after an existing action EOF', async () => {
    const waiting = createSessionView({
      version: 2,
      run_status: 'waiting_input',
    })
    const advancedByAnotherCommand = createSessionView({
      ...waiting,
      version: 3,
      last_command_id: 'another-command',
    })
    clientMocks.action.mockResolvedValue(streamOf(commandStartedEvent(waiting)))
    clientMocks.get.mockResolvedValue(advancedByAnotherCommand)
    const { result, store } = renderSessionHook()
    act(() => {
      store.set(difyBuilderSessionViewAtom, waiting)
      store.set(difyBuilderActiveSessionIdAtom, waiting.session_id)
    })

    await act(async () => {
      expect(await result.current.runAction('approve_plan')).toBe(false)
    })

    expect(store.get(difyBuilderSessionViewAtom)).toEqual(advancedByAnotherCommand)
    expect(store.get(difyBuilderSessionLastErrorAtom)).toContain('terminal event')
  })

  it('keeps a thinking restore stream open until the authoritative state arrives', async () => {
    const thinking = createSessionView({
      session_id: 'session-restored',
      run_status: 'processing',
      version: 3,
    })
    const terminal = createSessionView({
      ...thinking,
      version: 4,
      run_status: 'waiting_confirmation',
    })
    clientMocks.get.mockResolvedValue(thinking)
    clientMocks.stream.mockResolvedValue(streamOf(stateEvent(terminal)))
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.restore('session-restored')).toBe(true)
    })

    expect(clientMocks.get).toHaveBeenCalledOnce()
    expect(store.get(difyBuilderSessionViewAtom)).toEqual(terminal)
  })

  it('retries a restore when an active GET stream ends before a state frame', async () => {
    const executing = createSessionView({
      session_id: 'session-restored',
      run_status: 'processing',
      version: 3,
    })
    const waiting = createSessionView({
      ...executing,
      version: 4,
      run_status: 'waiting_input',
    })
    clientMocks.get.mockResolvedValueOnce(executing).mockResolvedValueOnce(waiting)
    clientMocks.stream.mockResolvedValueOnce(streamOf())
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.restore('session-restored')).toBe(true)
    })

    expect(clientMocks.get).toHaveBeenCalledTimes(2)
    expect(clientMocks.stream).toHaveBeenCalledOnce()
    expect(store.get(difyBuilderSessionViewAtom)).toEqual(waiting)
  })

  it('restores an interrupted working state through the session snapshot', async () => {
    const interrupted = createSessionView({
      actions: [{ id: 'restart', label: 'Restart from current draft', kind: 'primary' }],
      interrupted: true,
      session_id: 'session-restored',
      run_status: 'processing',
      version: 3,
    })
    clientMocks.get.mockResolvedValue(interrupted)
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.restore('session-restored')).toBe(true)
    })

    expect(clientMocks.get).toHaveBeenCalledOnce()
    expect(clientMocks.stream).not.toHaveBeenCalled()
    expect(store.get(difyBuilderSessionViewAtom)).toEqual(interrupted)
    expect(store.get(difyBuilderActiveSessionIdAtom)).toBe('session-restored')
    expect(store.get(difyBuilderSessionLastErrorAtom)).toBe('')
  })

  it('restores the latest history page and prepends an older complete group', async () => {
    const olderGroup: ConversationItem[] = [
      {
        seq: 0,
        at_version: 1,
        kind: 'form' as const,
        payload: { variant: 'testdata' as const, fields: [], values: {} },
      },
      {
        seq: 1,
        at_version: 1,
        kind: 'assistant_turn' as const,
        payload: {
          turn_id: 'turn-1',
          stage_id: 'build.await_testdata',
          execution: { status: 'completed' },
          reply_text: 'Provide test data.',
          cards: ['form'],
        },
      },
    ]
    const latestItem = {
      seq: 2,
      at_version: 2,
      kind: 'notice' as const,
      payload: { text: 'Waiting for input' },
    }
    const view = createSessionView({
      conversation_last_seq: 2,
      run_status: 'waiting_input',
    })
    clientMocks.get.mockResolvedValue(view)
    clientMocks.conversation
      .mockResolvedValueOnce(conversationPage([latestItem], true))
      .mockResolvedValueOnce(conversationPage(olderGroup))
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.restore('session-1')).toBe(true)
    })
    expect(store.get(difyBuilderConversationAtom)).toEqual([latestItem])
    expect(store.get(difyBuilderConversationHasMoreAtom)).toBe(true)

    await act(async () => {
      expect(await result.current.loadOlderConversation()).toBe(true)
    })

    expect(clientMocks.conversation).toHaveBeenLastCalledWith(
      {
        params: { session_id: 'session-1' },
        query: { before_seq: 2, limit: 20 },
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(store.get(difyBuilderConversationAtom).map((item) => item.seq)).toEqual([0, 1, 2])
    expect(store.get(difyBuilderConversationHasMoreAtom)).toBe(false)
  })

  it('bounds restored history to the session snapshot sequence', async () => {
    const snapshotItem = {
      seq: 2,
      at_version: 2,
      kind: 'notice' as const,
      payload: { text: 'Snapshot item' },
    }
    const futureItem = {
      seq: 3,
      at_version: 3,
      kind: 'notice' as const,
      payload: { text: 'Future item' },
    }
    const view = createSessionView({
      conversation_last_seq: 2,
      run_status: 'waiting_input',
      version: 2,
    })
    clientMocks.get.mockResolvedValue(view)
    clientMocks.conversation.mockResolvedValue(conversationPage([snapshotItem, futureItem]))
    const { result, store } = renderSessionHook()

    await act(async () => {
      expect(await result.current.restore('session-1')).toBe(true)
    })

    expect(clientMocks.conversation).toHaveBeenCalledWith(
      {
        params: { session_id: 'session-1' },
        query: { before_seq: 3, limit: 20 },
      },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(store.get(difyBuilderConversationAtom)).toEqual([snapshotItem])
  })

  it('does not restore an obsolete error after reset while its response body is being read', async () => {
    let resolveBody!: (value: unknown) => void
    const body = new Promise((resolve) => {
      resolveBody = resolve
    })
    const response = new Response(null, { status: 409 })
    const clone = new Response(null, { status: 409 })
    vi.spyOn(clone, 'json').mockReturnValue(body)
    const cloneSpy = vi.spyOn(response, 'clone').mockReturnValue(clone)
    clientMocks.create.mockRejectedValue(response)
    const { result, store } = renderSessionHook()
    let pending!: Promise<boolean>
    act(() => {
      pending = result.current.startBuild('app-1', 'Build a workflow')
    })
    await waitFor(() => expect(cloneSpy).toHaveBeenCalled())
    act(() => result.current.reset())
    await act(async () => {
      resolveBody({ code: 'conflict' })
      expect(await pending).toBe(false)
    })
    expect(store.get(difyBuilderSessionLastErrorAtom)).toBe('')
    expect(store.get(difyBuilderSessionViewAtom)).toBeNull()
  })
})
