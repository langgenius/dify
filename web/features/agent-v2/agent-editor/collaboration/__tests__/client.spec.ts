import type { Socket } from 'socket.io-client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AgentCollaborationClient } from '../client'
import { changeConfig, readConfig } from '../document'
import { initialSoul, TestServer, TestSocket } from './transport-test-env'

const clients: AgentCollaborationClient[] = []
const servers: TestServer[] = []

function createClient(server: TestServer, id: string, onPublished = vi.fn()) {
  const socket = new TestSocket(id, server)
  const client = new AgentCollaborationClient(
    'agent-1',
    socket as unknown as Socket,
    vi.fn(),
    onPublished,
  )
  clients.push(client)
  client.connect()
  return { client, socket, onPublished }
}

function createServer() {
  const server = new TestServer()
  servers.push(server)
  return server
}

afterEach(() => {
  for (const client of clients.splice(0)) client.disconnect()
  for (const server of servers.splice(0)) server.doc.free()
})

describe('shared Agent draft transport', () => {
  it('merges two editors changing separate fields and typing in the prompt before either acknowledgement', async () => {
    const server = createServer()
    const { client: alice } = createClient(server, 'alice')
    const { client: bob } = createClient(server, 'bob')
    await vi.waitFor(() =>
      expect([alice.state.status, bob.state.status]).toEqual(['ready', 'ready']),
    )
    const aliceBefore = alice.state.config!
    const bobBefore = bob.state.config!
    alice.setConfig(aliceBefore, {
      ...aliceBefore,
      model: { ...aliceBefore.model!, model: 'alice-model' },
      prompt: { ...aliceBefore.prompt, system_prompt: 'Alice Hello' },
    })
    bob.setConfig(bobBefore, {
      ...bobBefore,
      config_note: 'Bob config_note',
      prompt: { ...bobBefore.prompt, system_prompt: 'Hello Bob' },
    })

    expect(server.requests).toHaveLength(2)
    server.apply(server.requests[1]!)
    server.apply(server.requests[0]!)
    await Promise.all([alice.flush(), bob.flush()])

    expect(alice.state.config).toEqual(bob.state.config)
    expect(alice.state.config?.prompt?.system_prompt).toBe('Alice Hello Bob')
    expect(alice.state.config?.model?.model).toBe('alice-model')
    expect(alice.state.config?.config_note).toBe('Bob config_note')
    expect(readConfig(server.doc)).toEqual(alice.state.config)
  })

  it('holds publication flush until its own edit receives a committed server acknowledgement', async () => {
    const server = createServer()
    const { client } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    const before = client.state.config!
    client.setConfig(before, { ...before, config_note: 'must be published' })
    const request = server.requests[0]!
    let flushed = false
    const flush = client.flush().then(() => {
      flushed = true
    })

    server.apply(request, false)
    await Promise.resolve()
    expect(client.state.config?.config_note).toBe('must be published')
    expect(client.state.pending).toBe(true)
    expect(flushed).toBe(false)

    server.acknowledge(request)
    await flush
    expect(flushed).toBe(true)
    expect(client.state.pending).toBe(false)
  })

  it('keeps a received remote prompt insertion when a queued local input still carries its previous text', async () => {
    const server = createServer()
    const { client: alice } = createClient(server, 'alice')
    const { client: bob } = createClient(server, 'bob')
    await vi.waitFor(() =>
      expect([alice.state.status, bob.state.status]).toEqual(['ready', 'ready']),
    )
    const aliceInputBaseline = alice.state.config!
    const bobBefore = bob.state.config!
    bob.setConfig(bobBefore, {
      ...bobBefore,
      prompt: { ...bobBefore.prompt, system_prompt: 'Remote Hello' },
    })
    server.apply(server.requests[0]!)
    await bob.flush()

    alice.setConfig(aliceInputBaseline, {
      ...aliceInputBaseline,
      prompt: { ...aliceInputBaseline.prompt, system_prompt: 'Hello!' },
    })
    alice.setConfig(
      { ...aliceInputBaseline, prompt: { system_prompt: 'Hello!' } },
      { ...aliceInputBaseline, prompt: { system_prompt: 'Hello!!' } },
    )
    server.apply(server.requests[0]!)
    await vi.waitFor(() => expect(server.requests).toHaveLength(1))
    server.apply(server.requests[0]!)
    await alice.flush()

    expect(alice.state.config?.prompt?.system_prompt).toBe('Remote Hello!!')
    expect(bob.state.config).toEqual(alice.state.config)
  })

  it('retries an acknowledged-lost edit and merges disconnected edits without restoring stale server fields', async () => {
    const server = createServer()
    const { client, socket } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    const before = client.state.config!
    client.setConfig(before, {
      ...before,
      prompt: { ...before.prompt, system_prompt: 'Hello offline' },
    })
    const lostAck = server.requests[0]!
    server.apply(lostAck, false)
    lostAck.ack(new Error('ack timeout'))
    await vi.waitFor(() => expect(client.state.status).toBe('error'))
    socket.disconnect()
    await expect(client.flush()).rejects.toThrow('offline')
    const serverBefore = readConfig(server.doc)
    changeConfig(server.doc, serverBefore, {
      ...serverBefore,
      config_note: 'changed while disconnected',
    })

    socket.connect()
    await vi.waitFor(() => expect(server.requests).toHaveLength(1))
    server.apply(server.requests[0]!)
    await client.flush()

    expect(client.state.config?.prompt?.system_prompt).toBe('Hello offline')
    expect(client.state.config?.config_note).toBe('changed while disconnected')
    expect(client.state.pending).toBe(false)
  })

  it('recovers when a disconnected request fails after the replacement connection has already joined', async () => {
    const server = createServer()
    const { client, socket } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    const before = client.state.config!
    client.setConfig(before, { ...before, config_note: 'survives reconnect' })
    const oldConnectionRequest = server.requests.shift()!
    socket.disconnect()
    socket.connect()
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    oldConnectionRequest.ack(new Error('old connection timed out'))

    await vi.waitFor(() => expect(server.requests).toHaveLength(1))
    server.apply(server.requests[0]!)
    await client.flush()

    expect(client.state.status).toBe('ready')
    expect(readConfig(server.doc).config_note).toBe('survives reconnect')
  })

  it('sends the corrected cumulative draft after the server rejects an earlier intermediate edit', async () => {
    const server = createServer()
    const { client } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    const before = client.state.config!
    client.setConfig(before, { ...before, config_note: 'rejected intermediate state' })
    const rejected = server.requests.shift()!
    rejected.ack(null, { ok: false, error: 'invalid_update' })
    await vi.waitFor(() => expect(client.state.status).toBe('error'))
    const correctionBase = client.state.config!

    client.setConfig(correctionBase, { ...correctionBase, config_note: 'corrected state' })
    expect(server.requests).toHaveLength(1)
    server.apply(server.requests[0]!)
    await client.flush()

    expect(readConfig(server.doc).config_note).toBe('corrected state')
    expect(client.state.pending).toBe(false)
    expect(client.state.status).toBe('ready')
  })

  // spec: agent-v2-authoring/a-collaborator-saves-the-draft
  it('ignores the save time of an older checkpoint delivered after a newer one', async () => {
    const server = createServer()
    const { client, socket } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    const original = server.snapshot()
    const receive = (snapshot: string, updatedAt: number) =>
      socket.deliver('agent_update', {
        snapshot,
        state: {
          active_config_is_published: false,
          draft: { id: 'draft-1', agent_id: 'agent-1', draft_type: 'draft', updated_at: updatedAt },
        },
      })

    changeConfig(server.doc, initialSoul(), { ...initialSoul(), config_note: 'Remote change' })
    receive(server.snapshot(), 1710000200)
    receive(original, 1710000100)

    expect(client.state.draft?.updated_at).toBe(1710000200)
  })

  it('keeps local pending edits unpublished when an older published checkpoint arrives', async () => {
    const server = createServer()
    server.published = true
    const { client } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.published).toBe(true))
    const oldPublishedSnapshot = server.snapshot()
    const before = client.state.config!
    client.setConfig(before, { ...before, config_note: 'not in the published checkpoint' })

    server.broadcast('agent_update', {
      ok: true,
      snapshot: oldPublishedSnapshot,
      state: { active_config_is_published: true },
    })
    expect(client.state.published).toBe(false)
    server.apply(server.requests[0]!)
    await client.flush()
    expect(client.state.published).toBe(false)

    server.published = true
    server.broadcast('agent_update', {
      ok: true,
      snapshot: server.snapshot(),
      state: { active_config_is_published: true },
    })
    expect(client.state.published).toBe(true)
  })

  it('keeps a remote Unicode caret attached to its text across another editor insertion and repeated awareness', async () => {
    const server = createServer()
    changeConfig(server.doc, readConfig(server.doc), {
      ...initialSoul(),
      prompt: { system_prompt: '🙂Hello' },
    })
    const { client: alice } = createClient(server, 'alice')
    const { client: bob, socket: bobSocket } = createClient(server, 'bob')
    await vi.waitFor(() =>
      expect([alice.state.status, bob.state.status]).toEqual(['ready', 'ready']),
    )
    bob.setPresence('prompt', { anchor: 1, focus: 3 })
    const before = alice.state.config!

    alice.setConfig(before, { ...before, prompt: { system_prompt: '🚀🙂Hello' } })
    expect(alice.state.users.find((user) => user.user_id === 'bob')?.cursor).toEqual({
      anchor: 2,
      focus: 4,
    })
    server.apply(server.requests[0]!)
    await alice.flush()
    alice.setPresence('tools')
    expect(alice.state.users.find((user) => user.user_id === 'bob')?.cursor).toEqual({
      anchor: 2,
      focus: 4,
    })

    bobSocket.disconnect()
    expect(alice.state.users.some((user) => user.user_id === 'bob')).toBe(false)
    bobSocket.connect()
    await vi.waitFor(() =>
      expect(alice.state.users.find((user) => user.user_id === 'bob')?.cursor).toEqual({
        anchor: 2,
        focus: 4,
      }),
    )
    expect(alice.state.users.filter((user) => user.user_id === 'bob')).toHaveLength(1)
  })

  it('coalesces rapid prompt cursor moves while publishing section changes and blur immediately', async () => {
    const server = createServer()
    const { client } = createClient(server, 'alice')
    await vi.waitFor(() => expect(client.state.status).toBe('ready'))
    client.setPresence('prompt', { anchor: 0, focus: 0 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      client.setPresence('prompt', { anchor: 1, focus: 1 })
      client.setPresence('prompt', { anchor: 2, focus: 2 })
      expect(server.users.get('alice')?.cursor).toEqual({ anchor: 0, focus: 0 })
      await vi.advanceTimersByTimeAsync(100)
      expect(server.users.get('alice')?.cursor).toEqual({ anchor: 2, focus: 2 })

      client.setPresence('prompt', { anchor: 3, focus: 3 })
      client.setPresence(null)
      expect(server.users.get('alice')).toMatchObject({ section: null, cursor: null })
      await vi.advanceTimersByTimeAsync(100)
      expect(server.users.get('alice')).toMatchObject({ section: null, cursor: null })
    } finally {
      vi.useRealTimers()
    }
  })

  // spec: agent-v2-authoring/an-editor-switches-away-from-a-tab
  it('keeps the tab online but hides its section and selection until it regains focus', async () => {
    vi.useFakeTimers()
    try {
      const server = createServer()
      const { client: editor, socket } = createClient(server, 'alice')
      const { client: viewer } = createClient(server, 'bob')
      const location = () => viewer.state.users.find((user) => user.session_id === 'alice')
      await vi.waitFor(() => expect(viewer.state.users).toHaveLength(2))
      editor.setPresence('prompt', { anchor: 1, focus: 1 })
      expect(location()?.cursor).toEqual({ anchor: 1, focus: 1 })

      // Switch while the latest selection is still queued for delivery.
      editor.setPresence('prompt', { anchor: 1, focus: 4 })
      editor.setTabActive(false)
      expect(location()).toMatchObject({ section: null, cursor: null })
      await vi.advanceTimersByTimeAsync(15_000)
      expect(location()).toMatchObject({ section: null, cursor: null })
      socket.disconnect()
      socket.connect()
      await vi.waitFor(() => expect(editor.state.status).toBe('ready'))
      expect(location()).toMatchObject({ section: null, cursor: null })

      editor.setTabActive(true)
      expect(location()).toMatchObject({ section: 'prompt', cursor: { anchor: 1, focus: 4 } })
      editor.setPresence('tools')
      editor.setTabActive(false)
      expect(location()).toMatchObject({ section: null, cursor: null })
      editor.setTabActive(true)
      expect(location()).toMatchObject({ section: 'tools', cursor: null })
    } finally {
      vi.useRealTimers()
    }
  })

  it('clears disconnected presence and preserves separate section and prompt cursor locations on rejoin', async () => {
    const server = createServer()
    const { client: alice } = createClient(server, 'alice')
    const { client: bob, socket: bobSocket, onPublished } = createClient(server, 'bob')
    await vi.waitFor(() =>
      expect([alice.state.status, bob.state.status]).toEqual(['ready', 'ready']),
    )
    alice.setPresence('prompt', { anchor: 1, focus: 4 })
    bob.setPresence('tools')

    expect(bob.state.users.find((user) => user.user_id === 'alice')).toMatchObject({
      section: 'prompt',
      cursor: { anchor: 1, focus: 4 },
    })
    expect(alice.state.users.find((user) => user.user_id === 'bob')).toMatchObject({
      section: 'tools',
      cursor: null,
    })
    const config = alice.state.config
    server.broadcast('agent_published', { ok: true })
    expect(onPublished).toHaveBeenCalledOnce()
    expect(alice.state.config).toEqual(config)

    bobSocket.disconnect()
    expect(alice.state.users.map((user) => user.user_id)).toEqual(['alice'])
    expect(bob.state.users).toEqual([])
    bobSocket.connect()
    await vi.waitFor(() =>
      expect(alice.state.users.find((user) => user.user_id === 'bob')?.section).toBe('tools'),
    )
    expect(bob.state.currentUserId).toBe(server.userId)
    expect(readConfig(server.doc)).toEqual(initialSoul())
  })
})
