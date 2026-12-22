import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentPresence } from '../client'
import { LoroDoc } from 'loro-crdt'
import { changeConfig, decodeUpdate, encodeUpdate } from '../document'

export type Reply = {
  ok: boolean
  snapshot?: string
  users?: AgentPresence[]
  error?: string
  user_id?: string
  tenant_id?: string
  state?: { active_config_is_published: boolean }
}
type Ack = (error: Error | null, result?: Reply) => void
type Request = {
  socket: TestSocket
  event: string
  payload: { agent_id: string; update?: string }
  ack: Ack
}

export const initialSoul = (): AgentSoulConfig =>
  ({
    prompt: { system_prompt: 'Hello' },
    config_note: 'original',
    model: { model: 'original-model', model_provider: 'provider', plugin_id: 'provider' },
  }) as AgentSoulConfig

/** Boundary: this Socket.IO test transport controls delivery and acknowledgements, using real Loro documents. */
export class TestServer {
  readonly doc = new LoroDoc()
  readonly sockets: TestSocket[] = []
  readonly requests: Request[] = []
  readonly users = new Map<string, AgentPresence>()
  published = false
  userId = 'user-1'
  tenantId = 'tenant-1'

  constructor() {
    changeConfig(this.doc, {} as AgentSoulConfig, initialSoul())
  }

  snapshot() {
    return encodeUpdate(this.doc.export({ mode: 'snapshot' }))
  }

  request(request: Request) {
    if (request.event === 'agent_join') {
      this.users.set(request.socket.id, {
        session_id: request.socket.id,
        user_id: request.socket.id,
        name: request.socket.id,
        avatar_url: null,
        section: null,
        cursor: null,
      })
      request.ack(null, {
        ok: true,
        user_id: this.userId,
        tenant_id: this.tenantId,
        snapshot: this.snapshot(),
        users: [...this.users.values()],
        state: { active_config_is_published: this.published },
      })
      this.broadcastPresence()
      return
    }
    this.requests.push(request)
  }

  apply(request: Request, acknowledge = true) {
    this.requests.splice(this.requests.indexOf(request), 1)
    this.doc.import(decodeUpdate(request.payload.update!))
    this.published = false
    this.broadcast('agent_update', {
      ok: true,
      snapshot: this.snapshot(),
      state: { active_config_is_published: this.published },
    })
    if (acknowledge) this.acknowledge(request)
  }

  acknowledge(request: Request) {
    request.ack(null, {
      ok: true,
      snapshot: this.snapshot(),
      state: { active_config_is_published: this.published },
    })
  }

  broadcast(event: string, payload: Reply) {
    for (const socket of this.sockets) {
      if (socket.connected) socket.deliver(event, payload)
    }
  }

  broadcastPresence() {
    this.broadcast('agent_presence', { ok: true, users: [...this.users.values()] })
  }

  remove(socket: TestSocket) {
    this.users.delete(socket.id)
    this.broadcastPresence()
  }
}

export class TestSocket {
  connected = true
  private readonly listeners = new Map<string, Set<(...args: unknown[]) => void>>()

  readonly id: string
  readonly server: TestServer

  constructor(id: string, server: TestServer) {
    this.id = id
    this.server = server
    server.sockets.push(this)
  }

  on(event: string, handler: (...args: unknown[]) => void) {
    const handlers = this.listeners.get(event) ?? new Set()
    handlers.add(handler)
    this.listeners.set(event, handlers)
    return this
  }

  timeout() {
    return {
      emit: (event: string, payload: Request['payload'], ack: Ack) =>
        this.server.request({ socket: this, event, payload, ack }),
    }
  }

  emit(event: string, payload: Record<string, unknown>) {
    if (event === 'agent_presence') {
      const user = this.server.users.get(this.id)
      if (user)
        this.server.users.set(this.id, {
          ...user,
          section: payload.section as string | null,
          cursor: payload.cursor as AgentPresence['cursor'],
        })
      this.server.broadcastPresence()
    }
    if (event === 'agent_leave') this.server.remove(this)
  }

  deliver(event: string, ...args: unknown[]) {
    for (const handler of this.listeners.get(event) ?? []) handler(...args)
  }

  connect() {
    this.connected = true
    this.deliver('connect')
  }

  disconnect() {
    this.connected = false
    this.server.remove(this)
    this.deliver('disconnect')
  }

  removeAllListeners() {
    this.listeners.clear()
  }
}
