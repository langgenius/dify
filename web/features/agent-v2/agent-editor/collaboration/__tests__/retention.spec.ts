import type { Socket } from 'socket.io-client'
import type { AgentPendingDraftRecord, AgentPendingDraftStore } from '../pending-store'
import { afterEach, expect, it, vi } from 'vitest'
import { AgentCollaborationClient } from '../client'
import { changeConfig, readConfig } from '../document'
import { TestServer, TestSocket } from './transport-test-env'

/** Boundary: browser persistence is tested separately with native IndexedDB; these tests control its completed writes. */
class MemoryPendingStore implements AgentPendingDraftStore {
  private readonly scopes = new Map<string, Map<string, string>>()

  load(scope: string): Promise<AgentPendingDraftRecord[]> {
    return Promise.resolve(
      [...(this.scopes.get(scope) ?? [])].map(([id, snapshot]) => ({ id, snapshot })),
    )
  }

  save(scope: string, id: string, snapshot: string) {
    const records = this.scopes.get(scope) ?? new Map<string, string>()
    records.set(id, snapshot)
    this.scopes.set(scope, records)
    return Promise.resolve()
  }

  acknowledge(scope: string, acknowledged: ReadonlyMap<string, string>) {
    const records = this.scopes.get(scope)
    for (const [id, snapshot] of acknowledged) {
      if (records?.get(id) === snapshot) records.delete(id)
    }
    return Promise.resolve()
  }
}

const clients = new Set<AgentCollaborationClient>()
const servers = new Set<TestServer>()
const scope = (user = 'user-1') => JSON.stringify(['tenant-1', user, 'agent-1'])

function createServer() {
  const server = new TestServer()
  servers.add(server)
  return server
}

function createClient(server: TestServer, id: string, store: AgentPendingDraftStore) {
  const socket = new TestSocket(id, server)
  const client = new AgentCollaborationClient(
    'agent-1',
    socket as unknown as Socket,
    vi.fn(),
    vi.fn(),
    store,
  )
  clients.add(client)
  client.connect()
  return {
    client,
    socket,
    close() {
      clients.delete(client)
      client.disconnect()
    },
  }
}

afterEach(() => {
  for (const client of clients) client.disconnect()
  clients.clear()
  for (const server of servers) server.doc.free()
  servers.clear()
})

it('restores an edit after a lost ACK and page recreation while preserving newer shared fields', async () => {
  const server = createServer()
  const store = new MemoryPendingStore()
  const first = createClient(server, 'old-tab', store)
  await vi.waitFor(() => expect(first.client.state.status).toBe('ready'))
  const before = first.client.state.config!
  first.client.setConfig(before, { ...before, prompt: { system_prompt: 'Hello retained' } })
  await vi.waitFor(() => expect(server.requests).toHaveLength(1))
  const lostAck = server.requests[0]!
  server.apply(lostAck, false)
  expect(await store.load(scope())).toHaveLength(1)
  first.close()
  const sharedBefore = readConfig(server.doc)
  changeConfig(server.doc, sharedBefore, {
    ...sharedBefore,
    config_note: 'newer shared configuration',
  })

  const recreated = createClient(server, 'new-tab', store)
  await vi.waitFor(() => expect(server.requests).toHaveLength(1))
  expect(recreated.client.state.config?.prompt?.system_prompt).toBe('Hello retained')
  expect(recreated.client.state.config?.config_note).toBe('newer shared configuration')
  server.apply(server.requests[0]!)
  await recreated.client.flush()
  lostAck.ack(null, { ok: true, snapshot: server.snapshot() })

  expect(await store.load(scope())).toEqual([])
  expect(recreated.client.state.config).toEqual(readConfig(server.doc))
})

it('restores independent offline tab records as a merged draft without overwriting either editor', async () => {
  const server = createServer()
  const store = new MemoryPendingStore()
  const alice = createClient(server, 'alice-tab', store)
  const bob = createClient(server, 'bob-tab', store)
  await vi.waitFor(() =>
    expect([alice.client.state.status, bob.client.state.status]).toEqual(['ready', 'ready']),
  )
  alice.socket.disconnect()
  bob.socket.disconnect()
  const aliceBefore = alice.client.state.config!
  const bobBefore = bob.client.state.config!
  alice.client.setConfig(aliceBefore, { ...aliceBefore, config_note: 'Alice offline edit' })
  bob.client.setConfig(bobBefore, {
    ...bobBefore,
    model: { ...bobBefore.model!, model: 'Bob offline model' },
  })
  await vi.waitFor(async () => expect(await store.load(scope())).toHaveLength(2))
  alice.close()
  bob.close()
  const sharedBefore = readConfig(server.doc)
  changeConfig(server.doc, sharedBefore, {
    ...sharedBefore,
    prompt: { system_prompt: 'Remote prompt' },
  })

  const recovered = createClient(server, 'recovered-tab', store)
  await vi.waitFor(() => expect(server.requests).toHaveLength(1))
  expect(recovered.client.state.config).toMatchObject({
    config_note: 'Alice offline edit',
    model: { model: 'Bob offline model' },
    prompt: { system_prompt: 'Remote prompt' },
  })
  server.apply(server.requests[0]!)
  await recovered.client.flush()

  expect(await store.load(scope())).toEqual([])
  expect(readConfig(server.doc)).toEqual(recovered.client.state.config)
})

it('blocks uploads and local editing after the authenticated identity changes on reconnect', async () => {
  const server = createServer()
  const store = new MemoryPendingStore()
  const oldIdentity = createClient(server, 'old-account-tab', store)
  await vi.waitFor(() => expect(oldIdentity.client.state.status).toBe('ready'))
  oldIdentity.socket.disconnect()
  const before = oldIdentity.client.state.config!
  oldIdentity.client.setConfig(before, { ...before, config_note: 'old account pending edit' })
  await vi.waitFor(async () => expect(await store.load(scope())).toHaveLength(1))
  server.userId = 'different-user'

  oldIdentity.socket.connect()
  await vi.waitFor(() => expect(oldIdentity.client.state.status).toBe('error'))
  await expect(oldIdentity.client.flush()).rejects.toThrow()
  expect(() =>
    oldIdentity.client.setConfig(oldIdentity.client.state.config!, {
      ...before,
      config_note: 'new edit',
    }),
  ).toThrow()
  expect(server.requests).toHaveLength(0)

  const newIdentity = createClient(server, 'new-account-tab', store)
  await vi.waitFor(() => expect(newIdentity.client.state.status).toBe('ready'))
  expect(newIdentity.client.state.config?.config_note).toBe('original')
  expect(await store.load(scope('different-user'))).toEqual([])
  expect(await store.load(scope())).toHaveLength(1)
})

it('rejects an in-flight flush when the editor closes and retains its unacknowledged draft', async () => {
  const server = createServer()
  const store = new MemoryPendingStore()
  const editor = createClient(server, 'closing-tab', store)
  await vi.waitFor(() => expect(editor.client.state.status).toBe('ready'))
  const before = editor.client.state.config!
  editor.client.setConfig(before, { ...before, config_note: 'retained while closing' })
  await vi.waitFor(() => expect(server.requests).toHaveLength(1))
  const storedBeforeClose = await store.load(scope())
  const inFlight = editor.client.flush()

  editor.close()
  await expect(inFlight).rejects.toThrow('offline')

  await expect(editor.client.flush()).rejects.toThrow('offline')
  expect(await store.load(scope())).toEqual(storedBeforeClose)
  expect(storedBeforeClose).toHaveLength(1)
  expect(readConfig(server.doc).config_note).toBe('original')
})
