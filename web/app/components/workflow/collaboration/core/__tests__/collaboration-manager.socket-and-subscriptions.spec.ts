import type { GraphReloadRequest, WorkflowSyncRequest } from '../../types/collaboration'
import type { Node } from '@/app/components/workflow/types'
import type { ExternalAgentWorkflowPreviewNodeData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import * as websocketManager from '../websocket-manager'
import {
  createCollaborationTestEnvironment,
  createEdge,
  createNode,
} from './test-collaboration-session'
import { createSocket } from './test-socket'

const { webSocketClient } = websocketManager
const { createSession, connect, transports, setup, cleanup } = createCollaborationTestEnvironment()
beforeEach(setup)
afterEach(cleanup)

it.each([
  [401, 'unauthorized', 'denied'],
  [403, 'not_entitled', 'denied'],
  [503, 'collaboration_unavailable', 'unavailable'],
] as const)(
  'reports a %s join response after the socket connects',
  async (status, msg, expectedFailure) => {
    const { manager, receive, acknowledge, emit } = await createSession({
      connected: false,
      role: 'pending',
    })
    const failures = vi.fn()
    manager.onJoinFailure(failures)
    receive('connect')
    expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)
    acknowledge('user_connect', { msg }, status)
    expect(failures).toHaveBeenLastCalledWith(expectedFailure)
    expect(manager.canPersistLocalGraph()).toBe(false)
  },
)

it.each([
  [401, undefined],
  [{ msg: 'unauthorized' }, undefined],
  [{ msg: 'access denied' }, 401],
] as const)('treats an unauthorized join acknowledgement as denied', async (body, status) => {
  const { manager, receive, acknowledge } = await createSession({
    connected: false,
    role: 'pending',
  })
  const failures = vi.fn()
  manager.onJoinFailure(failures)
  receive('connect')
  acknowledge('user_connect', body, status)
  expect(failures).toHaveBeenLastCalledWith('denied')
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('starts joining before notifying connection listeners', async () => {
  const { manager, receive, emit } = await createSession({ connected: false, role: 'pending' })
  const userConnectCountsWhenConnected: number[] = []
  const onStateChange = vi.fn((state: { isConnected?: boolean }) => {
    if (state.isConnected)
      userConnectCountsWhenConnected.push(
        emit.mock.calls.filter(([event]) => event === 'user_connect').length,
      )
  })
  manager.onStateChange(onStateChange)
  receive('connect')
  expect(onStateChange).toHaveBeenCalledWith({ isConnected: true })
  expect(userConnectCountsWhenConnected).toEqual([1])
})

it('resolves avatar URLs over the active room socket without sending file or account IDs', async () => {
  const { manager, emit } = await createSession({ appId: 'editor' })
  const pending = manager.getOnlineUserAvatars('editor')
  const ack = emit.mock.calls.find(([event]) => event === 'get_online_user_avatars')?.[1]
  expect(emit).toHaveBeenCalledWith('get_online_user_avatars', expect.any(Function))
  if (typeof ack !== 'function') throw new TypeError('Missing avatar acknowledgement')

  const avatars = { 'other-sid': 'https://example.com/signed-avatar.png' }
  ack(null, avatars)
  await expect(pending).resolves.toEqual(avatars)
  await expect(manager.getOnlineUserAvatars('another-editor')).resolves.toEqual({})
  expect(emit).toHaveBeenCalledTimes(1)
})

it('resolves a successful empty avatar acknowledgement without treating it as a failure', async () => {
  const { manager, emit } = await createSession({ appId: 'editor' })
  const pending = manager.getOnlineUserAvatars('editor')
  const ack = emit.mock.calls.find(([event]) => event === 'get_online_user_avatars')?.[1]
  if (typeof ack !== 'function') throw new TypeError('Missing avatar acknowledgement')

  ack(null, {})
  await expect(pending).resolves.toEqual({})
})

it('rejects an avatar request when the active socket acknowledgement fails', async () => {
  const { manager, emit } = await createSession({ appId: 'editor' })
  const pending = manager.getOnlineUserAvatars('editor')
  const ack = emit.mock.calls.find(([event]) => event === 'get_online_user_avatars')?.[1]
  if (typeof ack !== 'function') throw new TypeError('Missing avatar acknowledgement')

  ack(new Error('avatar acknowledgement timed out'))
  await expect(pending).rejects.toThrow('avatar acknowledgement timed out')
})

it('drops an avatar acknowledgement that completes after the active room switches', async () => {
  const { manager, store, emit } = await createSession({ appId: 'editor' })
  const pending = manager.getOnlineUserAvatars('editor')
  const ack = emit.mock.calls.find(([event]) => event === 'get_online_user_avatars')?.[1]
  if (typeof ack !== 'function') throw new TypeError('Missing avatar acknowledgement')

  const next = createSocket('socket-other-editor')
  transports.set('other-editor', next)
  await connect(manager, 'other-editor', store)
  ack(null, { 'old-room-sid': 'https://example.com/old-room-avatar.png' })

  await expect(pending).resolves.toEqual({})
})

it('handles a status and join acknowledgement delivered synchronously', async () => {
  const { manager, receive, emit, socket } = await createSession({
    connected: false,
    role: 'pending',
  })
  emit.mockImplementation((event, ...args) => {
    if (event === 'user_connect') {
      receive('status', { isLeader: true })
      const ack = args[1]
      if (typeof ack === 'function') ack({ msg: 'connected' })
    }
    return socket
  })
  receive('connect')
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)
  expect(manager.canPersistLocalGraph()).toBe(true)
})

it('resumes the same page on reconnect and ignores the old join acknowledgement', async () => {
  const { manager, receive, acknowledge, emit, socket } = await createSession({
    connected: false,
    role: 'pending',
  })
  const failures = vi.fn()
  manager.onJoinFailure(failures)
  receive('connect')
  const initialJoin = emit.mock.calls.find(([event]) => event === 'user_connect')
  const oldAck = initialJoin?.[2]
  if (typeof oldAck !== 'function') throw new TypeError('Missing initial join acknowledgement')

  receive('disconnect', 'transport close')
  socket.id = 'new-session'
  receive('connect')
  const joins = emit.mock.calls.filter(([event]) => event === 'user_connect')
  expect(joins).toHaveLength(2)
  const initialResume = initialJoin?.[1].resume
  const resumed = joins[1]?.[1].resume
  expect(initialResume.page_id).toEqual(expect.any(String))
  expect(resumed.page_id).toBe(initialResume.page_id)
  expect(resumed.sequence).toBeGreaterThan(initialResume.sequence)
  receive('status', { isLeader: true })
  acknowledge('user_connect', { msg: 'connected' })
  oldAck({ msg: 'not_entitled' }, 403)
  expect(failures).toHaveBeenLastCalledWith(null)
  // A fresh CRDT must still recover the authoritative graph after reconnect.
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('joins with a different page credential when the workflow is opened in a new page', async () => {
  const appId = 'same-workflow'
  const first = await createSession({ appId, preserveEmits: true })
  const firstJoin = first.emit.mock.calls.find(([event]) => event === 'user_connect')?.[1]
  first.manager.disconnect(first.connectionId)

  const second = await createSession({ appId, preserveEmits: true })
  const secondJoin = second.emit.mock.calls.find(([event]) => event === 'user_connect')?.[1]
  expect(secondJoin.resume.page_id).toEqual(expect.any(String))
  expect(secondJoin.resume.page_id).not.toBe(firstJoin.resume.page_id)
})

it('keeps the existing canvas blocked when an established session cannot rejoin', async () => {
  const { manager, acknowledge } = await createSession({ nodes: [createNode('local')] })
  const failures = vi.fn()
  manager.onJoinFailure(failures)
  manager.emitCursorMove({ x: 1, y: 2, userId: 'user-1', timestamp: 1 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  acknowledge('user_connect', { msg: 'not_entitled' }, 403)
  expect(failures).toHaveBeenLastCalledWith('session_unavailable')
  expect(manager.getNodes()).toEqual([expect.objectContaining({ id: 'local' })])
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('does not start concurrent rejoins and accepts status before the successful acknowledgement', async () => {
  const { manager, acknowledge, receive, emit } = await createSession()
  manager.emitCursorMove({ x: 1, y: 2, userId: 'user-1', timestamp: 1 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  manager.emitCursorMove({ x: 2, y: 3, userId: 'user-1', timestamp: 2 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)
  receive('status', { isLeader: true })
  acknowledge('user_connect', { msg: 'connected' })
  expect(manager.canPersistLocalGraph()).toBe(true)
})

it.each(['before', 'after'] as const)(
  'rejoins after status without an initial acknowledgement and ignores its stale acknowledgement %s the rejoin',
  async (oldAckOrder) => {
    const { manager, acknowledge, emit, receive } = await createSession({
      role: 'pending',
      preserveEmits: true,
    })
    const failures = vi.fn()
    manager.onJoinFailure(failures)
    const initialAck = emit.mock.calls.find(([event]) => event === 'user_connect')?.[2]
    if (typeof initialAck !== 'function')
      throw new TypeError('Missing initial join acknowledgement')

    receive('status', { isLeader: true })
    manager.emitCursorMove({ x: 1, y: 2, userId: 'user-1', timestamp: 1 })
    acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
    expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(2)

    if (oldAckOrder === 'before') initialAck({ msg: 'not_entitled' }, 403)
    receive('status', { isLeader: true })
    acknowledge('user_connect', { msg: 'connected' })
    if (oldAckOrder === 'after') initialAck({ msg: 'not_entitled' }, 403)
    expect(failures).toHaveBeenLastCalledWith(null)
    expect(manager.canPersistLocalGraph()).toBe(true)
  },
)

it('ignores a rejoin acknowledgement after the editor disconnects', async () => {
  const { manager, acknowledge, emit, connectionId } = await createSession()
  manager.emitCursorMove({ x: 1, y: 2, userId: 'user-1', timestamp: 1 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  const rejoinAck = emit.mock.calls.find(([event]) => event === 'user_connect')?.[2]
  if (typeof rejoinAck !== 'function') throw new TypeError('Missing rejoin acknowledgement')

  manager.disconnect(connectionId)
  rejoinAck({ msg: 'not_entitled' }, 403)
  const failures = vi.fn()
  manager.onJoinFailure(failures)
  expect(failures).toHaveBeenLastCalledWith(null)
})

it('waits for the new connection status before rejoining after an automatic reconnect', async () => {
  const { manager, acknowledge, emit, receive, socket } = await createSession()
  receive('disconnect', 'transport close')
  socket.id = 'new-session'
  receive('connect')
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)
  manager.emitCursorMove({ x: 1, y: 2, userId: 'user-1', timestamp: 1 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)

  receive('status', { isLeader: true })
  manager.emitCursorMove({ x: 2, y: 3, userId: 'user-1', timestamp: 2 })
  acknowledge('mouse_move', { msg: 'unauthorized' }, 401)
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(2)
})

it('allows local draft fallback only before the first connection', async () => {
  const { manager, receive } = await createSession({ connected: false, role: 'pending' })
  expect(manager.canUseLocalDraftFallback()).toBe(true)
  receive('connect')
  expect(manager.canUseLocalDraftFallback()).toBe(false)
  receive('disconnect', 'transport close')
  expect(manager.canUseLocalDraftFallback()).toBe(false)
})

async function triggerInitialConnectFailure(defaultUrl: boolean) {
  vi.mocked(websocketManager.isDefaultSocketUrl).mockReturnValue(defaultUrl)
  const { manager, receive, store, connectionId } = await createSession({
    connected: false,
    role: 'pending',
  })
  const ready = vi.fn()
  manager.onGraphReadyChange(ready)
  expect(manager.canPersistLocalGraph()).toBe(false)
  receive('connect_error', new Error('connect failed'))
  expect(manager.canApplyLocalGraphMutation()).toBe(defaultUrl)
  expect(manager.canPersistLocalGraph()).toBe(defaultUrl)
  expect(ready).toHaveBeenLastCalledWith(defaultUrl)
  return { manager, store, connectionId }
}

it('allows local editing after an initial failure for a default socket URL', async () => {
  const { manager, store, connectionId } = await triggerInitialConnectFailure(true)
  expect(webSocketClient.disconnect).toHaveBeenCalledWith('app-1')
  const secondConnection = await connect(manager, 'app-1', store)
  expect(webSocketClient.connect).toHaveBeenCalledTimes(1)
  manager.disconnect(connectionId)
  manager.disconnect(secondConnection)
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('blocks local editing after an initial failure for a non-default socket URL', async () => {
  await triggerInitialConnectFailure(false)
  expect(webSocketClient.disconnect).not.toHaveBeenCalled()
})

it('blocks edits after losing an established session instead of using the local draft', async () => {
  const { manager, receive } = await createSession()
  expect(manager.canApplyLocalGraphMutation()).toBe(true)
  receive('disconnect', 'transport close')
  receive('connect_error', new Error('reconnect failed'))
  expect(manager.canApplyLocalGraphMutation()).toBe(false)
  expect(manager.canPersistLocalGraph()).toBe(false)
  expect(webSocketClient.disconnect).not.toHaveBeenCalled()
})

it('sends cursor and workflow changes only while connected', async () => {
  const { manager, emit, receive } = await createSession()
  const cursor = { x: 11, y: 22, userId: 'user-1', timestamp: 1000 }
  manager.emitCursorMove(cursor)
  manager.emitWorkflowUpdate('app-1')
  expect(emit).toHaveBeenCalledWith(
    'collaboration_event',
    expect.objectContaining({ type: 'mouse_move', data: { x: 11, y: 22 }, userId: 'socket-app-1' }),
    expect.any(Function),
  )
  expect(emit).toHaveBeenCalledWith(
    'collaboration_event',
    expect.objectContaining({
      type: 'workflow_update',
      data: expect.objectContaining({ appId: 'app-1' }),
    }),
    expect.any(Function),
  )
  receive('disconnect', 'transport close')
  emit.mockClear()
  manager.emitCursorMove(cursor)
  manager.emitWorkflowUpdate('app-1')
  expect(emit).not.toHaveBeenCalled()
})

it('includes a graph snapshot and resolves the workflow save acknowledgement', async () => {
  const { manager, messages, acknowledge } = await createSession({ nodes: [createNode('saved')] })
  const saved = manager.requestWorkflowSync()
  expect(messages('sync_request')).toEqual([
    [
      'collaboration_event',
      expect.objectContaining({
        data: { requestId: expect.any(String), graphSnapshot: expect.any(Uint8Array) },
      }),
      expect.any(Function),
    ],
  ])
  acknowledge('sync_request', { success: true, hash: 'hash-2', updatedAt: 2 }, 200)
  await expect(saved).resolves.toEqual({ hash: 'hash-2', updatedAt: 2 })
})

it('rejects a workflow save when the server reports failure', async () => {
  const { manager, acknowledge } = await createSession()
  const saved = manager.requestWorkflowSync()
  acknowledge('sync_request', { success: false, error: 'save failed' }, 502)
  await expect(saved).rejects.toThrow('save failed')
})

it('imports a directed save snapshot even when the local leader flag is stale and acknowledges once', async () => {
  const remote = await createSession({
    appId: 'requester',
    nodes: [createNode('requester-node', 'Requester edit')],
  })
  const snapshot = remote.snapshot()
  const { manager, receive, update } = await createSession({ role: 'follower' })
  receive('graph_update', snapshot)
  const requests = vi.fn<(request: WorkflowSyncRequest) => void>()
  manager.onSyncRequest(requests)
  const acknowledge = vi.fn()
  remote.manager.setNodes(remote.manager.getNodes(), [createNode('requester-node', 'Latest edit')])
  update('sync_request', { requestId: 'request-1', graphSnapshot: remote.snapshot() }, acknowledge)
  expect(manager.getIsLeader()).toBe(false)
  expect(manager.getNodes()[0]?.data.title).toBe('Latest edit')
  expect(requests).toHaveBeenCalledOnce()
  const request = requests.mock.calls[0]![0]
  expect(request.requestId).toBe('request-1')
  request.acknowledge({ success: true, hash: 'hash-1', updatedAt: 1 })
  request.acknowledge({ success: false, error: 'duplicate' })
  expect(acknowledge).toHaveBeenCalledExactlyOnceWith({
    success: true,
    hash: 'hash-1',
    updatedAt: 1,
  })
})

it('rejects a directed save without a valid snapshot', async () => {
  const { manager, update } = await createSession()
  const requested = vi.fn()
  const acknowledge = vi.fn()
  manager.onSyncRequest(requested)
  update('sync_request', { requestId: 'request-without-snapshot' }, acknowledge)
  expect(requested).not.toHaveBeenCalled()
  expect(acknowledge).toHaveBeenCalledWith({
    success: false,
    error: 'Collaborative graph is not ready to save.',
  })
})

it('allows a hidden page-close flush only for the sole trusted leader session', async () => {
  const { manager, receive, socket } = await createSession()
  manager.emitGraphViewState(false)
  const self = { user_id: 'user-1', username: 'User 1', avatar: '', sid: socket.id }
  receive('online_users', { users: [self] })
  expect(manager.canFlushGraphOnPageClose()).toBe(true)
  receive('online_users', { users: [self, { ...self, user_id: 'user-2', sid: 'other-client' }] })
  expect(manager.canFlushGraphOnPageClose()).toBe(false)
  manager.emitGraphViewState(true)
  expect(manager.canFlushGraphOnPageClose()).toBe(true)
})

it('deduplicates rejoin attempts and blocks saving after an unauthorized rejoin', async () => {
  const { manager, acknowledge, emit } = await createSession()
  const cursor = { x: 1, y: 2, userId: 'user-1', timestamp: 1000 }
  manager.emitCursorMove(cursor)
  acknowledge('mouse_move', { msg: 'unauthorized' })
  manager.emitCursorMove(cursor)
  acknowledge('mouse_move', { msg: 'unauthorized' })
  expect(emit.mock.calls.filter(([event]) => event === 'user_connect')).toHaveLength(1)
  acknowledge('user_connect', { msg: 'unauthorized' })
  expect(webSocketClient.disconnect).not.toHaveBeenCalled()
  expect(manager.isConnected()).toBe(true)
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it.each([
  {
    type: 'vars_and_features_update',
    subscribe: 'onVarsAndFeaturesUpdate',
    data: { variables: [] },
    wholeUpdate: true,
  },
  {
    type: 'app_meta_update',
    subscribe: 'onAppMetaUpdate',
    data: { name: 'Renamed app' },
    wholeUpdate: true,
  },
  {
    type: 'app_publish_update',
    subscribe: 'onAppPublishUpdate',
    data: { published_at: 1000 },
    wholeUpdate: true,
  },
  {
    type: 'workflow_update',
    subscribe: 'onWorkflowUpdate',
    data: { appId: 'app-1', timestamp: 1000 },
  },
  {
    type: 'comments_update',
    subscribe: 'onCommentsUpdate',
    data: { appId: 'app-1', timestamp: 1000 },
  },
  {
    type: 'workflow_restore_intent',
    subscribe: 'onRestoreIntent',
    data: { versionId: 'v1', initiatorUserId: 'user-1', initiatorName: 'Alice' },
  },
  {
    type: 'workflow_restore_complete',
    subscribe: 'onRestoreComplete',
    data: { versionId: 'v1', success: true },
  },
] as const)(
  'delivers $type through its public subscription and respects unsubscribe',
  async ({ type, subscribe, data, ...options }) => {
    const { manager, update } = await createSession()
    const handler = vi.fn()
    const unsubscribe = manager[subscribe](handler)
    update(type, data)
    expect(handler).toHaveBeenCalledExactlyOnceWith(
      'wholeUpdate' in options ? { type, data, userId: 'user-1', timestamp: 1000 } : data,
    )
    unsubscribe()
    update(type, data)
    expect(handler).toHaveBeenCalledOnce()
  },
)

it('ignores history notifications without an action', async () => {
  const { manager, update } = await createSession()
  const history = vi.fn()
  manager.onHistoryAction(history)
  update('workflow_history_action', { action: 'undo' })
  update('workflow_history_action', {})
  expect(history).toHaveBeenCalledExactlyOnceWith({ action: 'undo', userId: 'user-1' })
})

it('removes offline cursors and panel viewers while retaining another tab of the same user', async () => {
  const { manager, receive, update } = await createSession()
  const cursors = vi.fn()
  const presence = vi.fn()
  const onlineUsers = vi.fn()
  manager.onCursorUpdate(cursors)
  manager.onNodePanelPresenceUpdate(presence)
  manager.onOnlineUsersUpdate(onlineUsers)
  receive('collaboration_update', {
    type: 'mouse_move',
    userId: 'offline-user',
    data: { x: 1, y: 2 },
    timestamp: 1000,
  })
  for (const clientId of ['tab-a', 'tab-b']) {
    update('node_panel_presence', {
      nodeId: 'n-1',
      action: 'open',
      user: { userId: 'user-1', username: 'Alice' },
      clientId,
      timestamp: 1000,
    })
  }
  expect(cursors).toHaveBeenLastCalledWith({
    'offline-user': { x: 1, y: 2, userId: 'offline-user', timestamp: 1000 },
  })
  const users = [{ user_id: 'user-1', username: 'Alice', avatar: '', sid: 'tab-b' }]
  receive('online_users', { users, leader: 'tab-b' })
  expect(onlineUsers).toHaveBeenLastCalledWith(users)
  expect(manager.getLeaderId()).toBe('tab-b')
  expect(cursors).toHaveBeenLastCalledWith({})
  expect(presence).toHaveBeenLastCalledWith({
    'n-1': { 'tab-b': { userId: 'user-1', username: 'Alice', clientId: 'tab-b', timestamp: 1000 } },
  })
})

it('reports connection loss and recovery through the public state subscription', async () => {
  const { manager, receive } = await createSession()
  const state = vi.fn()
  manager.onStateChange(state)
  receive('disconnect', 'transport close')
  receive('connect_error', new Error('connect failed'))
  receive('connect')
  expect(state.mock.calls).toEqual([
    [{ isConnected: false, disconnectReason: 'transport close' }],
    [{ isConnected: false, error: 'connect failed' }],
    [{ isConnected: true }],
  ])
})

it('imports remote edits while retaining local selection and editor metadata', async () => {
  vi.useFakeTimers()
  const node = createNode('n-1', 'Initial')
  const second = createNode('n-2')
  const remote = await createSession({ appId: 'remote', nodes: [node, second] })
  const selectedNode: Node<{ _localMeta: string }> = {
    ...node,
    data: { ...node.data, selected: true, _localMeta: 'keep-me' },
  }
  const local = await createSession({
    role: 'follower',
    nodes: [selectedNode, second],
  })
  const imported = vi.fn()
  local.manager.onGraphImport(imported)
  local.receive('graph_update', remote.snapshot())
  remote.manager.setNodes(remote.manager.getNodes(), [
    { ...node, data: { ...node.data, title: 'Remote title' } },
    second,
  ])
  const edge = createEdge('e-1', 'n-1', 'n-2')
  remote.manager.setEdges([], [edge])
  local.receive('graph_update', remote.snapshot())
  await vi.runAllTimersAsync()
  expect(local.state.getNodes()[0]?.data).toMatchObject({
    title: 'Remote title',
    selected: true,
    _localMeta: 'keep-me',
  })
  expect(local.state.getEdges()).toEqual([edge])
  expect(imported).toHaveBeenLastCalledWith({
    nodes: local.state.getNodes(),
    edges: [edge],
    replacementId: null,
  })
})

it.each([
  { change: 'a different agent', agentId: 'agent-2' },
  { change: 'a new binding to the same agent', agentId: 'agent-1' },
])(
  'keeps a pending external run across task edits and clears it after switching to $change',
  async ({ agentId }) => {
    vi.useFakeTimers()
    const start = createNode('start')
    const node: Node<ExternalAgentWorkflowPreviewNodeData> = {
      ...createNode('external-agent'),
      data: {
        type: BlockEnum.Agent,
        title: 'External Agent',
        desc: '',
        version: '2',
        agent_node_kind: 'external_a2a',
        agent_task: 'Initial task',
        agent_binding: {
          binding_type: 'roster_agent',
          agent_id: 'agent-1',
          binding_epoch: 'epoch-1',
        },
      },
    }
    const pendingRun = {
      _singleRunningStatus: NodeRunningStatus.Paused,
      _isSingleRun: false,
      _externalSingleRunExecutionId: 'execution-1',
      _externalSingleRunCreatedAt: 1,
    }
    const remote = await createSession({ nodes: [start, node] })
    const local = await createSession({
      role: 'follower',
      nodes: [start, { ...node, data: { ...node.data, ...pendingRun, selected: true } }],
    })
    const readExternalNode = () => {
      const data = local.state.getNodes().find(({ id }) => id === node.id)?.data
      if (!data || !isExternalAgentWorkflowPreviewData(data))
        throw new Error('Expected the external agent node to remain in the workflow')
      return data
    }
    local.receive('graph_update', remote.snapshot())

    const edited = { ...node, data: { ...node.data, agent_task: 'Revised task' } }
    remote.manager.setNodes(remote.manager.getNodes(), [start, edited])
    local.receive('graph_update', remote.snapshot())
    await vi.runAllTimersAsync()
    expect(readExternalNode()).toMatchObject({ ...pendingRun, agent_task: 'Revised task' })

    const binding = {
      binding_type: 'roster_agent' as const,
      agent_id: agentId,
      binding_epoch: 'epoch-2',
    }
    const reboundNode = { ...edited, data: { ...edited.data, agent_binding: binding } }
    remote.manager.setNodes(remote.manager.getNodes(), [start, reboundNode])
    local.receive('graph_update', remote.snapshot())
    await vi.runAllTimersAsync()
    const rebound = readExternalNode()
    expect(rebound).toMatchObject({ agent_binding: binding, selected: true })
    expect(rebound._singleRunningStatus).toBeUndefined()
    expect(rebound._isSingleRun).toBeUndefined()
    expect(rebound._externalSingleRunExecutionId).toBeUndefined()
    expect(rebound._externalSingleRunCreatedAt).toBeUndefined()
  },
)

it('shares workflow connections and ignores old releases after switching workflows', async () => {
  const { manager, store, connectionId } = await createSession()
  const second = await connect(manager, 'app-1')
  expect(webSocketClient.connect).toHaveBeenCalledTimes(1)
  manager.disconnect(connectionId)
  expect(manager.isConnected()).toBe(true)
  const next = createSocket('socket-next')
  transports.set('app-2', next)
  const third = await connect(manager, 'app-2', store)
  next.receive('status', { isLeader: true })
  expect(webSocketClient.disconnect).toHaveBeenCalledWith('app-1')
  manager.disconnect(second)
  expect(manager.isConnected()).toBe(true)
  expect(webSocketClient.disconnect).not.toHaveBeenCalledWith('app-2')
  const leader = vi.fn()
  manager.onLeaderChange(leader)
  manager.disconnect(third)
  expect(webSocketClient.disconnect).toHaveBeenCalledWith('app-2')
  expect(leader).toHaveBeenCalledWith(false)
  expect(manager.isConnected()).toBe(false)
})

function expectLeaderGraphReload(
  session: Awaited<ReturnType<typeof createSession>>,
  requiresGraphReload: boolean,
) {
  const { manager, receive, update, emit, state } = session
  receive('status', { isLeader: true, requiresGraphReload })
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)
  expect(reload).toHaveBeenCalledOnce()
  const request = reload.mock.calls[0]![0]
  expect(manager.isGraphReloadCurrent(request)).toBe(true)
  expect(manager.canPersistLocalGraph()).toBe(false)
  update('graph_resync_request', {})
  expect(emit.mock.calls.filter(([event]) => event === 'graph_event')).toHaveLength(0)
  const latest = createNode('latest', 'Latest HTTP draft')
  state.setNodes([latest])
  expect(manager.replaceGraphFromReactFlow(request)).toBe(true)
  expect(manager.getNodes()).toEqual([expect.objectContaining(latest)])
  expect(manager.canPersistLocalGraph()).toBe(true)
  expect(emit).toHaveBeenCalledWith('graph_event', expect.any(Uint8Array), expect.any(Function))
}

it('stops saving after an import until the leader holds the new graph', async () => {
  const { manager, state, update, snapshot, emit } = await createSession({
    nodes: [createNode('old')],
  })
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)

  expect(manager.requireGraphReload(null)).toBe(true)
  expect(manager.canPersistLocalGraph()).toBe(false)
  expect(manager.canFlushGraphOnPageClose()).toBe(false)
  update('graph_resync_request', {})
  expect(emit.mock.calls.filter(([event]) => event === 'graph_event')).toHaveLength(0)

  state.setNodes([createNode('imported')])
  expect(manager.replaceGraphFromReactFlow(reload.mock.calls[0]![0])).toBe(true)
  expect(manager.getNodes().map(({ id }) => id)).toEqual(['imported'])
  expect(manager.canPersistLocalGraph()).toBe(true)
  expect(manager.canUndo()).toBe(false)
  expect(snapshot()).toBeInstanceOf(Uint8Array)
})

it('ignores a reload that an import overtook', async () => {
  const { manager, state } = await createSession({ nodes: [createNode('old')] })
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)
  manager.requireGraphReload(null)
  manager.requireGraphReload(null)
  const [first, second] = reload.mock.calls.map(([request]) => request)

  expect(manager.replaceGraphFromReactFlow(first!)).toBe(false)
  state.setNodes([createNode('imported')])
  expect(manager.replaceGraphFromReactFlow(second!)).toBe(true)
})

it('has the followers take the graph from the leader after an import', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  const { manager, messages, receive } = await createSession({ role: 'follower' })
  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(true)
  const asked = messages('graph_resync_request').length

  expect(manager.requireGraphReload(null)).toBe(true)
  expect(manager.canPersistLocalGraph()).toBe(false)
  expect(messages('graph_resync_request')).toHaveLength(asked + 1)

  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(false)

  leader.manager.replaceGraphFromCommittedDraft('app-1', [createNode('imported')], [], 'import-1')
  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(true)
})

it('does not trust the replaced graph after a reconnect either', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  const { manager, receive, socket } = await createSession({ role: 'follower' })
  receive('graph_update', leader.snapshot())
  manager.requireGraphReload(null)
  receive('disconnect', 'transport close')
  socket.id = 'new-session'
  receive('connect')
  receive('status', { isLeader: false })

  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(false)

  leader.manager.replaceGraphFromCommittedDraft('app-1', [createNode('imported')], [], 'import-1')
  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(true)
})

it('hands the duty to reload to a follower that becomes the leader', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  const { manager, receive } = await createSession({ role: 'follower' })
  receive('graph_update', leader.snapshot())
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)
  manager.requireGraphReload(null)

  receive('status', { isLeader: true })

  expect(reload).toHaveBeenCalledOnce()
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('asks again when a follower lost the lead before its reload finished', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  const { manager, receive, messages } = await createSession({ role: 'follower' })
  receive('graph_update', leader.snapshot())
  manager.requireGraphReload(null)
  receive('status', { isLeader: true })
  const asked = messages('graph_resync_request').length

  receive('status', { isLeader: false })

  expect(messages('graph_resync_request')).toHaveLength(asked + 1)
  leader.manager.replaceGraphFromCommittedDraft('app-1', [createNode('imported')], [], 'import-1')
  receive('graph_update', leader.snapshot())
  expect(manager.canPersistLocalGraph()).toBe(true)
})

it('gives a follower the import that the graph of the leader comes from', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  leader.manager.replaceGraphFromCommittedDraft('app-1', [createNode('imported')], [], 'import-1')
  const { manager, receive } = await createSession({ role: 'follower' })
  const shown = vi.fn()
  manager.onGraphImport(shown)

  receive('graph_update', leader.snapshot())

  await vi.waitFor(() =>
    expect(shown).toHaveBeenLastCalledWith(
      expect.objectContaining({
        nodes: [expect.objectContaining({ id: 'imported' })],
        replacementId: 'import-1',
      }),
    ),
  )
})

it('drops an edit of the old graph that arrives after an import', async () => {
  const leader = await createSession({ nodes: [createNode('old')] })
  const follower = await createSession({ role: 'follower' })
  follower.receive('graph_update', leader.snapshot())
  follower.manager.setNodes([createNode('old')], [createNode('old'), createNode('late')])
  const late = follower.emit.mock.calls.filter(([event]) => event === 'graph_event').at(-1)![1]

  leader.manager.replaceGraphFromCommittedDraft('app-1', [createNode('imported')], [], 'import-1')
  leader.receive('graph_update', late)

  expect(leader.manager.getNodes().map(({ id }) => id)).toEqual(['imported'])
  follower.receive('graph_update', leader.snapshot())
  expect(follower.manager.getNodes().map(({ id }) => id)).toEqual(['imported'])
})

it('has no shared graph to reload without a connection', async () => {
  const { manager, receive } = await createSession({ nodes: [createNode('old')] })
  receive('disconnect', 'transport close')

  expect(manager.requireGraphReload(null)).toBe(false)
})

it('reloads the new leader from the authoritative graph after transport reconnect', async () => {
  const session = await createSession({
    nodes: [createNode('stale')],
    role: 'leader',
  })
  session.receive('disconnect', 'transport close')
  expect(session.manager.canPersistLocalGraph()).toBe(false)
  session.receive('connect')
  expect(session.manager.getNodes()).toEqual([])
  expectLeaderGraphReload(session, false)
})

it('reloads the new leader from the authoritative graph after editor reentry', async () => {
  const session = await createSession({
    nodes: [createNode('stale')],
    role: 'pending',
  })
  expectLeaderGraphReload(session, true)
})

it('keeps a promoted follower blocked until an authoritative snapshot or reload arrives', async () => {
  const { manager, receive } = await createSession({ nodes: [createNode('stale')] })
  receive('disconnect', 'transport close')
  receive('connect')
  receive('status', { isLeader: false })
  const reload = vi.fn()
  manager.onGraphReloadRequired(reload)
  receive('status', { isLeader: true })
  receive('status', { isLeader: true })
  expect(reload).toHaveBeenCalledOnce()
  manager.setNodes([], [createNode('must-not-save')])
  expect(manager.getNodes()).toEqual([])
  expect(manager.canPersistLocalGraph()).toBe(false)
})

it('retries follower resync until a snapshot arrives and then stops', async () => {
  vi.useFakeTimers()
  const remote = await createSession({ appId: 'remote', nodes: [createNode('snapshot')] })
  const { manager, receive, messages } = await createSession({ role: 'pending' })
  receive('status', { isLeader: false })
  expect(messages('graph_resync_request')).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(1000)
  expect(messages('graph_resync_request')).toHaveLength(2)
  receive('graph_update', remote.snapshot())
  await vi.advanceTimersByTimeAsync(20_000)
  expect(messages('graph_resync_request')).toHaveLength(2)
  expect(manager.canPersistLocalGraph()).toBe(true)
  expect(manager.getNodes()[0]?.id).toBe('snapshot')
})

it('lets the requested snapshot win over an outstanding HTTP reload after promotion', async () => {
  const remote = await createSession({ appId: 'remote', nodes: [createNode('latest', 'Latest')] })
  const { manager, receive, state } = await createSession({ nodes: [createNode('stale')] })
  receive('disconnect', 'transport close')
  receive('connect')
  receive('status', { isLeader: false })
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)
  receive('status', { isLeader: true })
  expect(reload).toHaveBeenCalledOnce()
  const request = reload.mock.calls[0]![0]
  receive('graph_update', remote.snapshot())
  expect(manager.getNodes()[0]?.id).toBe('latest')
  expect(manager.canPersistLocalGraph()).toBe(true)
  expect(manager.isGraphReloadCurrent(request)).toBe(false)
  state.setNodes([createNode('stale-http-result')])
  expect(manager.replaceGraphFromReactFlow(request)).toBe(false)
  expect(manager.getNodes()[0]?.id).toBe('latest')
})

it('rejects an old HTTP reload token after another reconnect', async () => {
  const { manager, receive } = await createSession()
  const reload = vi.fn<(request: GraphReloadRequest) => void>()
  manager.onGraphReloadRequired(reload)
  for (let i = 0; i < 2; i++) {
    receive('disconnect', 'transport close')
    receive('connect')
    receive('status', { isLeader: true })
  }
  const first = reload.mock.calls[0]![0]
  const second = reload.mock.calls[1]![0]
  expect(manager.replaceGraphFromReactFlow(first)).toBe(false)
  expect(manager.isGraphReloadCurrent(second)).toBe(true)
})

it('drops a queued remote graph update after disconnecting', async () => {
  vi.useFakeTimers()
  const remote = await createSession({ appId: 'remote', nodes: [createNode('initial')] })
  const local = await createSession({ role: 'follower' })
  local.receive('graph_update', remote.snapshot())
  await vi.runAllTimersAsync()
  const before = local.state.getNodes()
  remote.manager.setNodes(remote.manager.getNodes(), [createNode('late')])
  local.receive('graph_update', remote.snapshot())
  local.manager.disconnect(local.connectionId)
  await vi.runAllTimersAsync()
  expect(local.state.getNodes()).toEqual(before)
})

it('updates panel presence locally and sends open and close events', async () => {
  const { manager, messages, socket } = await createSession()
  const presence = vi.fn()
  manager.onNodePanelPresenceUpdate(presence)
  const user = { userId: 'user-1', username: 'Alice' }
  manager.emitNodePanelPresence('node-1', true, user)
  expect(presence).toHaveBeenLastCalledWith({
    'node-1': { [socket.id!]: expect.objectContaining(user) },
  })
  manager.emitNodePanelPresence('node-1', false, user)
  expect(presence).toHaveBeenLastCalledWith({})
  expect(messages('node_panel_presence').map(([, payload]) => payload.data.action)).toEqual([
    'open',
    'close',
  ])
})

it('restores graph nodes and selection with real undo and redo, ignoring reentrant mutations', async () => {
  vi.useFakeTimers()
  const node = createNode('n-1', 'Original')
  const { manager, state } = await createSession({
    nodes: [{ ...node, data: { ...node.data, selected: true } }],
  })
  manager.clearUndoStack()
  const edited = state
    .getNodes()
    .map((item) => ({ ...item, data: { ...item.data, title: 'Edited' } }))
  manager.setNodes(state.getNodes(), edited)
  state.setNodes(edited)
  const undoStates = vi.fn()
  manager.onUndoRedoStateChange(undoStates)
  expect(manager.undo()).toBe(true)
  // While the asynchronous undo is applying, an editor echo must not create a new CRDT edit.
  manager.setNodes(manager.getNodes(), [])
  await vi.runAllTimersAsync()
  expect(state.getNodes()[0]?.data).toMatchObject({ title: 'Original', selected: true })
  expect(undoStates).toHaveBeenLastCalledWith({ canUndo: false, canRedo: true })
  expect(manager.redo()).toBe(true)
  await vi.runAllTimersAsync()
  expect(state.getNodes()[0]?.data).toMatchObject({ title: 'Edited', selected: true })
  expect(undoStates).toHaveBeenLastCalledWith({ canUndo: true, canRedo: false })
  manager.setNodes(manager.getNodes(), [])
  expect(manager.getNodes()).toEqual([])
})

it('reports visibility changes and stops listening after disconnect', async () => {
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  const { manager, messages, emit, connectionId } = await createSession()
  visibility.mockReturnValue('hidden')
  document.dispatchEvent(new Event('visibilitychange'))
  expect(messages('graph_view_state')).toEqual([
    [
      'collaboration_event',
      expect.objectContaining({ data: expect.objectContaining({ graphActive: false }) }),
      expect.any(Function),
    ],
  ])
  manager.disconnect(connectionId)
  emit.mockClear()
  visibility.mockReturnValue('visible')
  document.dispatchEvent(new Event('visibilitychange'))
  expect(emit).not.toHaveBeenCalled()
})

it('re-reports offline visibility after reconnect with increasing sequences', async () => {
  const { manager, receive, messages, emit } = await createSession()
  receive('disconnect', 'transport close')
  manager.emitGraphViewState(false)
  expect(messages('graph_view_state')).toHaveLength(0)
  receive('connect')
  receive('status', { isLeader: false })
  const hidden = messages('graph_view_state')[0]![1].data
  expect(hidden.graphActive).toBe(false)
  manager.emitGraphViewState(true)
  emit.mockClear()
  receive('status', { isLeader: false })
  const visible = messages('graph_view_state')[0]![1].data
  expect(visible.graphActive).toBe(true)
  expect(visible.sequence).toBeGreaterThan(hidden.sequence)
})
