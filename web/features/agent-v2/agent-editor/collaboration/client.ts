import type {
  AgentAppComposerResponse,
  AgentSoulConfig,
} from '@dify/contracts/api/console/agent/types.gen'
import type { Cursor, OpId } from 'loro-crdt'
import type { Socket } from 'socket.io-client'
import type { AgentPendingDraftStore } from './pending-store'
import { LoroDoc, VersionVector } from 'loro-crdt'
import { v4 as uuidv4 } from 'uuid'
import { changeConfig, decodeUpdate, encodeUpdate, readConfig } from './document'

export type AgentPresence = {
  session_id: string
  user_id: string
  name: string
  avatar_url: string | null
  section: string | null
  cursor: { anchor: number; focus: number } | null
}
export type AgentCollaborationState = {
  currentUserId?: string
  status: 'connecting' | 'ready' | 'offline' | 'error'
  users: AgentPresence[]
  config?: AgentSoulConfig
  pending: boolean
  published?: boolean
  draft?: AgentAppComposerResponse['draft']
}
type SyncResult = {
  ok: boolean
  snapshot?: string
  users?: AgentPresence[]
  error?: string
  state?: Pick<AgentAppComposerResponse, 'active_config_is_published' | 'draft'>
  user_id?: string
  tenant_id?: string
}
type AnchoredCursor = {
  source: NonNullable<AgentPresence['cursor']>
  anchor: Cursor
  focus: Cursor
}

const releaseCursor = (cursor?: AnchoredCursor) => {
  cursor?.anchor.free()
  cursor?.focus.free()
}

/** One tab owns its transport and unacknowledged CRDT updates, never another user's session. */
export class AgentCollaborationClient {
  readonly agentId: string
  readonly socket: Socket
  readonly doc = new LoroDoc()
  state: AgentCollaborationState = { status: 'connecting', users: [], pending: false }
  private pending: string[] = []
  private sending: Promise<void> | undefined
  private initialized = false
  private stopped = false
  private heartbeat: ReturnType<typeof setInterval> | undefined
  private tabActive = true
  private presence: Pick<AgentPresence, 'section' | 'cursor'> = { section: null, cursor: null }
  private readonly promptBases = new Map<string, OpId[]>()
  private connection = 0
  private readonly activeRequests = new Set<(error: Error) => void>()
  private readonly confirmed = new VersionVector(undefined)
  private readonly onChange: (state: AgentCollaborationState) => void
  private readonly onPublished: () => void
  private rawUsers: AgentPresence[] = []
  private readonly remoteCursors = new Map<string, AnchoredCursor>()
  private localCursor: AnchoredCursor | undefined
  private presenceTimer: ReturnType<typeof setTimeout> | undefined
  private readonly pendingStore: AgentPendingDraftStore | undefined
  private readonly cacheId = uuidv4()
  private cacheScope: string | undefined
  private readonly cachedRecords = new Map<string, string>()
  private cacheWrites: Promise<void> = Promise.resolve()

  constructor(
    agentId: string,
    socket: Socket,
    onChange: (state: AgentCollaborationState) => void,
    onPublished: () => void,
    pendingStore?: AgentPendingDraftStore,
  ) {
    this.agentId = agentId
    this.socket = socket
    this.onChange = onChange
    this.onPublished = onPublished
    this.pendingStore = pendingStore
  }

  private notify(patch: Partial<AgentCollaborationState>) {
    if (patch.users) this.captureUsers(patch.users)
    this.state = {
      ...this.state,
      ...patch,
      users: this.resolveUsers(),
      pending: this.pending.length > 0,
    }
    this.onChange(this.state)
  }

  private anchorCursor(cursor: NonNullable<AgentPresence['cursor']>): AnchoredCursor | undefined {
    const text = this.doc.getText('prompt')
    const length = Array.from(text.toString()).length
    const anchor = text.getCursor(
      text.convertPos(Math.min(length, cursor.anchor), 'unicode', 'utf16') ?? text.length,
      0,
    )
    const focus = text.getCursor(
      text.convertPos(Math.min(length, cursor.focus), 'unicode', 'utf16') ?? text.length,
      0,
    )
    if (!anchor || !focus) {
      anchor?.free()
      focus?.free()
      return undefined
    }
    return { source: cursor, anchor, focus }
  }

  private resolveCursor(cursor: AnchoredCursor): AgentPresence['cursor'] {
    const text = this.doc.getText('prompt')
    const anchor = this.doc.getCursorPos(cursor.anchor)
    const focus = this.doc.getCursorPos(cursor.focus)
    if (!anchor || !focus) return null
    return {
      anchor: text.convertPos(anchor.offset, 'utf16', 'unicode') ?? 0,
      focus: text.convertPos(focus.offset, 'utf16', 'unicode') ?? 0,
    }
  }

  private captureUsers(users: AgentPresence[]) {
    const active = new Set(
      users
        .filter((user) => user.section === 'prompt' && user.cursor)
        .map((user) => user.session_id),
    )
    for (const [session, cursor] of this.remoteCursors) {
      if (!active.has(session)) {
        releaseCursor(cursor)
        this.remoteCursors.delete(session)
      }
    }
    for (const user of users) {
      if (!user.cursor || user.section !== 'prompt') continue
      const current = this.remoteCursors.get(user.session_id)
      if (
        current?.source.anchor === user.cursor.anchor &&
        current.source.focus === user.cursor.focus
      )
        continue
      releaseCursor(current)
      const cursor = this.anchorCursor(user.cursor)
      if (cursor) this.remoteCursors.set(user.session_id, cursor)
      else this.remoteCursors.delete(user.session_id)
    }
    this.rawUsers = users
  }

  private resolveUsers() {
    return this.rawUsers.map((user) => {
      const cursor = this.remoteCursors.get(user.session_id)
      return cursor ? { ...user, cursor: this.resolveCursor(cursor) } : user
    })
  }

  private request(event: string, payload: object): Promise<SyncResult> {
    return new Promise((resolve, reject) => {
      if (this.stopped || !this.socket.connected) {
        reject(new Error('offline'))
        return
      }
      const fail = (error: Error) => {
        this.activeRequests.delete(fail)
        reject(error)
      }
      this.activeRequests.add(fail)
      this.socket.timeout(10000).emit(event, payload, (error: Error | null, result: SyncResult) => {
        this.activeRequests.delete(fail)
        if (this.stopped || error || !result?.ok)
          fail(error ?? new Error(result?.error ?? 'unavailable'))
        else resolve(result)
      })
    })
  }

  private transportDisconnected = () => {
    this.connection++
    for (const fail of this.activeRequests) fail(new Error('offline'))
    this.notify({ status: 'offline', users: [] })
  }

  private importSnapshot({ snapshot, state }: SyncResult) {
    if (!snapshot) throw new Error('missing_snapshot')
    const update = decodeUpdate(snapshot)
    const checkpoint = new LoroDoc()
    let metadata: SyncResult['state']
    try {
      checkpoint.import(update)
      const version = checkpoint.version()
      try {
        for (const [peer, counter] of version.toJSON()) {
          if ((this.confirmed.get(peer) ?? 0) < counter) this.confirmed.setEnd({ peer, counter })
        }
        this.doc.import(update)
        const current = this.doc.version()
        try {
          // An older checkpoint can contribute edits without describing the merged draft.
          if (version.compare(current) === 0) metadata = state
        } finally {
          current.free()
        }
      } finally {
        version.free()
      }
    } finally {
      checkpoint.free()
    }
    this.rememberPrompt()
    this.notify({
      config: readConfig(this.doc),
      ...(metadata && { published: metadata.active_config_is_published, draft: metadata.draft }),
      ...(this.pending.length ? { published: false } : {}),
    })
  }

  private rememberPrompt() {
    const prompt = this.doc.getText('prompt').toString()
    this.promptBases.delete(prompt)
    this.promptBases.set(prompt, this.doc.frontiers())
    // Keep recent editor baselines for queued inputs without retaining unbounded text copies.
    if (this.promptBases.size > 100) this.promptBases.delete(this.promptBases.keys().next().value!)
  }

  private async restorePending(result: SyncResult, connection: number) {
    if (!this.pendingStore) return
    if (!result.user_id || !result.tenant_id) throw new Error('missing_identity')
    const scope = JSON.stringify([result.tenant_id, result.user_id, this.agentId])
    if (this.cacheScope && this.cacheScope !== scope) {
      this.initialized = false
      throw new Error('identity_changed')
    }
    this.cacheScope = scope
    const records = await this.pendingStore.load(scope)
    if (this.stopped || connection !== this.connection) return
    for (const record of records) {
      if (this.cachedRecords.get(record.id) === record.snapshot) continue
      this.doc.import(decodeUpdate(record.snapshot))
      this.cachedRecords.set(record.id, record.snapshot)
      this.pending.push(record.snapshot)
    }
  }

  private savePendingSnapshot(): Promise<void> {
    const store = this.pendingStore
    const scope = this.cacheScope
    if (!store || !scope || !this.pending.length) return Promise.resolve()
    const snapshot = encodeUpdate(this.doc.export({ mode: 'snapshot' }))
    this.cacheWrites = this.cacheWrites
      .catch(() => undefined)
      .then(async () => {
        await store.save(scope, this.cacheId, snapshot)
        this.cachedRecords.set(this.cacheId, snapshot)
      })
    return this.cacheWrites
  }

  private async waitForCacheWrites() {
    let writes: Promise<void>
    do {
      writes = this.cacheWrites
      await writes
    } while (writes !== this.cacheWrites)
  }

  private join = async () => {
    const connection = ++this.connection
    this.notify({ status: 'connecting', currentUserId: undefined, users: [] })
    try {
      const result = await this.request('agent_join', { agent_id: this.agentId })
      if (this.stopped || connection !== this.connection) return
      if (this.pendingStore) await this.restorePending(result, connection)
      if (this.stopped || connection !== this.connection) return
      this.importSnapshot(result)
      this.initialized = true
      this.notify({ status: 'ready', currentUserId: result.user_id, users: result.users ?? [] })
      this.sendPresence()
      await this.savePendingSnapshot()
      await this.flush()
    } catch {
      if (!this.stopped && connection === this.connection)
        this.notify({ status: this.socket.connected ? 'error' : 'offline', users: [] })
    }
  }

  connect() {
    this.socket.on('connect', this.join)
    this.socket.on('disconnect', this.transportDisconnected)
    this.socket.on('connect_error', this.transportDisconnected)
    this.socket.on('agent_update', (result: SyncResult) => {
      if (this.initialized) this.importSnapshot(result)
    })
    this.socket.on('agent_presence', (result: SyncResult) =>
      this.notify({ users: result.users ?? [] }),
    )
    this.socket.on('agent_published', this.onPublished)
    this.heartbeat = setInterval(this.sendPresence, 15000)
    if (this.socket.connected) void this.join()
    else this.socket.connect()
  }

  setConfig(previous: AgentSoulConfig, next: AgentSoulConfig) {
    if (!this.initialized) throw new Error('not_ready')
    const previousPrompt = previous.prompt?.system_prompt ?? ''
    const changesPrompt = previousPrompt !== (next.prompt?.system_prompt ?? '')
    const stalePrompt = changesPrompt && previousPrompt !== this.doc.getText('prompt').toString()
    const promptBase = stalePrompt ? this.promptBases.get(previousPrompt) : undefined
    if (stalePrompt && !promptBase) throw new Error('prompt_changed')
    const from = this.doc.version()
    try {
      const nextPromptBase = changeConfig(this.doc, previous, next, promptBase)
      this.rememberPrompt()
      if (changesPrompt) this.promptBases.set(next.prompt?.system_prompt ?? '', nextPromptBase)
      const update = this.doc.export({ mode: 'update', from })
      this.pending.push(encodeUpdate(update))
    } finally {
      from.free()
    }
    this.notify({
      config: readConfig(this.doc),
      published: false,
      ...(this.state.status === 'error' && this.socket.connected ? { status: 'ready' } : {}),
    })
    void this.savePendingSnapshot().catch(() => {
      if (!this.stopped) this.notify({ status: 'error' })
    })
    void this.drain().catch(() => undefined)
  }

  private drain(): Promise<void> {
    if (this.sending) return this.sending
    const connection = this.connection
    const run = async () => {
      while (this.pending.length) {
        if (this.stopped) return
        if (this.state.status !== 'ready') throw new Error('offline')
        if (this.pendingStore) await this.waitForCacheWrites()
        if (this.stopped || connection !== this.connection) return
        const sentCount = this.pending.length
        const cachedRecords = new Map(this.cachedRecords)
        const update = encodeUpdate(this.doc.export({ mode: 'update', from: this.confirmed }))
        const result = await this.request('agent_sync', { agent_id: this.agentId, update })
        if (this.pendingStore && this.cacheScope) {
          await this.pendingStore.acknowledge(this.cacheScope, cachedRecords)
          if (this.stopped || connection !== this.connection) return
          for (const [id, snapshot] of cachedRecords) {
            if (this.cachedRecords.get(id) === snapshot) this.cachedRecords.delete(id)
          }
        }
        this.pending.splice(0, sentCount)
        this.importSnapshot(result)
      }
      this.notify({})
    }
    this.sending = run()
      .catch((error: unknown) => {
        if (this.stopped || connection !== this.connection) return
        this.notify({ status: this.socket.connected ? 'error' : 'offline', users: [] })
        throw error
      })
      .finally(() => {
        this.sending = undefined
      })
    return this.sending
  }

  /** Resolve only after the server has committed all edits queued by this tab. */
  async flush() {
    if (this.stopped || this.state.status !== 'ready') throw new Error('offline')
    do {
      await this.drain()
      if (this.stopped || this.state.status !== 'ready') throw new Error('offline')
    } while (this.pending.length)
  }

  setTabActive(active: boolean) {
    if (this.tabActive === active) return
    this.tabActive = active
    this.sendPresence()
  }

  setPresence(section: string | null, cursor: AgentPresence['cursor'] = null) {
    const previousSection = this.presence.section
    releaseCursor(this.localCursor)
    this.localCursor = section === 'prompt' && cursor ? this.anchorCursor(cursor) : undefined
    this.presence = { section, cursor }
    clearTimeout(this.presenceTimer)
    if (section !== previousSection || cursor === null) this.sendPresence()
    else this.presenceTimer = setTimeout(this.sendPresence, 100)
  }

  private sendPresence = () => {
    clearTimeout(this.presenceTimer)
    if (this.state.status !== 'ready') return
    // Keep local anchors while away, including across heartbeats and reconnects.
    if (this.tabActive && this.localCursor)
      this.presence.cursor = this.resolveCursor(this.localCursor)
    const location = this.tabActive ? this.presence : { section: null, cursor: null }
    this.socket.emit('agent_presence', { agent_id: this.agentId, ...location })
  }

  disconnect() {
    if (this.stopped) return
    this.stopped = true
    clearInterval(this.heartbeat)
    clearTimeout(this.presenceTimer)
    for (const fail of this.activeRequests) fail(new Error('offline'))
    this.socket.emit('agent_leave', { agent_id: this.agentId })
    this.socket.removeAllListeners()
    this.socket.disconnect()
    this.doc.free()
    this.confirmed.free()
    releaseCursor(this.localCursor)
    for (const cursor of this.remoteCursors.values()) releaseCursor(cursor)
  }
}
