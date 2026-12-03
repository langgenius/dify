import { act, waitFor } from '@testing-library/react'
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

describe('useDifyBuilderSessionController trace capture', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    clientMocks.conversation.mockResolvedValue(conversationPage())
  })

  it('captures outbound commands and inbound frames in order', async () => {
    const started = createSessionView({ version: 1, phase: 'understand' })
    const terminal = createSessionView({
      version: 2,
      phase: 'plan',
      run_status: 'waiting_input',
    })
    clientMocks.create.mockResolvedValue(
      streamOf(
        commandStartedEvent(started),
        {
          event: 'canvas',
          data: {
            session_id: 'session-1',
            operation_id: 'operation-1',
            at_version: 1,
            revision: 1,
            event: 'edit_targets_changed',
            node_ids: ['llm-1'],
          },
        },
        stateEvent(terminal),
      ),
    )

    const { result } = renderSessionHook()
    await act(async () => {
      expect(await result.current.startBuild('app-1', 'make a bot')).toBe(true)
    })

    const { entries } = result.current.getTrace()
    // first entry is the outbound session start, then the inbound frames in arrival order
    expect(entries[0]).toMatchObject({ dir: 'out', kind: 'session_start' })
    const kinds = entries.map((entry) => `${entry.dir}:${entry.kind}`)
    expect(kinds).toContain('in:command_started')
    expect(kinds).toContain('in:canvas')
    expect(kinds).toContain('in:command_finished')
    // seq is strictly increasing
    expect(entries.map((entry) => entry.seq)).toEqual(
      [...entries.map((entry) => entry.seq)].sort((left, right) => left - right),
    )
  })

  it('clears the trace on reset', async () => {
    clientMocks.create.mockResolvedValue(
      streamOf(
        stateEvent(
          createSessionView({
            version: 1,
            run_status: 'failed',
          }),
        ),
      ),
    )
    const { result } = renderSessionHook()
    await act(async () => {
      await result.current.startBuild('app-1', 'x')
    })
    expect(result.current.getTrace().entries.length).toBeGreaterThan(0)

    act(() => {
      result.current.reset()
    })
    expect(result.current.getTrace()).toEqual({ entries: [], truncated: false })
  })

  it('captures restore state before a reconnect stream emits its first event', async () => {
    const processing = createSessionView({ version: 2, phase: 'clarify' })
    const reconnect = createControlledEventStream()
    clientMocks.get.mockResolvedValue(processing)
    clientMocks.stream.mockResolvedValue(reconnect.iterable)
    const { result } = renderSessionHook()
    let restored!: Promise<boolean>

    act(() => {
      restored = result.current.restore(processing.session_id)
    })
    await waitFor(() => expect(clientMocks.stream).toHaveBeenCalledOnce())

    expect(result.current.getTrace().entries).toMatchObject([
      { dir: 'out', kind: 'session_restore', payload: { session_id: processing.session_id } },
      {
        dir: 'in',
        kind: 'session_ready',
        version: 2,
        payload: { ...processing, command_pending: true },
      },
    ])

    await act(async () => {
      reconnect.push(stateEvent({ ...processing, run_status: 'waiting_confirmation' }))
      expect(await restored).toBe(true)
    })
  })

  it('starts a fresh trace buffer for a new session even without an explicit reset', async () => {
    clientMocks.create
      .mockResolvedValueOnce(
        streamOf(
          stateEvent(
            createSessionView({
              session_id: 'session-1',
              version: 1,
              run_status: 'failed',
            }),
          ),
        ),
      )
      .mockResolvedValueOnce(
        streamOf(
          stateEvent(
            createSessionView({
              session_id: 'session-2',
              version: 1,
              run_status: 'failed',
            }),
          ),
        ),
      )

    const { result } = renderSessionHook()
    await act(async () => {
      await result.current.startBuild('app-1', 'first goal')
    })
    expect(result.current.getTrace().entries.length).toBeGreaterThan(0)

    // Second session starts WITHOUT calling reset() in between — this mirrors
    // the real entry path (difyBuilderSendDraftAtom -> startBuild/startEdit),
    // which does not call reset() when the prior session already ended.
    await act(async () => {
      await result.current.startBuild('app-1', 'second goal')
    })

    const { entries } = result.current.getTrace()
    expect(entries.map((entry) => entry.kind)).toEqual([
      'session_start',
      'session_ready',
      'command_ack',
    ])
    expect(entries[0]).toMatchObject({ dir: 'out', kind: 'session_start', seq: 1 })
    expect(entries[0]?.payload).toMatchObject({ goal_text: 'second goal' })
    expect(entries.some((entry) => JSON.stringify(entry.payload).includes('first goal'))).toBe(
      false,
    )
    expect(entries.some((entry) => JSON.stringify(entry.payload).includes('session-1'))).toBe(false)
  })
})
