import type { CursorPosition, NodePanelPresenceMap, OnlineUser } from '../../types/collaboration'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import {
  createHooksStore,
  fullWorkflowAccessControl,
  HooksStoreContext,
} from '@/app/components/workflow/hooks-store/store'
import { createWorkflowStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { useCollaboration, useNodePanelPresence } from '../use-collaboration'

type HookReactFlowStore = NonNullable<Parameters<typeof useCollaboration>[2]>
type HookReactFlowInstance = Parameters<
  ReturnType<typeof useCollaboration>['startCursorTracking']
>[1]

const mockConnect = vi.hoisted(() => vi.fn())
const mockDisconnect = vi.hoisted(() => vi.fn())
const mockIsConnected = vi.hoisted(() => vi.fn(() => true))
const mockEmitCursorMove = vi.hoisted(() => vi.fn())
const mockGetLeaderId = vi.hoisted(() => vi.fn(() => 'leader-1'))

let onStateChangeCallback:
  | ((state: { isConnected?: boolean; disconnectReason?: string; error?: string }) => void)
  | null = null
let onCursorCallback: ((cursors: Record<string, CursorPosition>) => void) | null = null
let onUsersCallback: ((users: OnlineUser[]) => void) | null = null
let onPresenceCallback: ((presence: NodePanelPresenceMap) => void) | null = null
let onLeaderCallback: ((isLeader: boolean) => void) | null = null

const unsubscribeState = vi.hoisted(() => vi.fn())
const unsubscribeCursor = vi.hoisted(() => vi.fn())
const unsubscribeUsers = vi.hoisted(() => vi.fn())
const unsubscribePresence = vi.hoisted(() => vi.fn())
const unsubscribeLeader = vi.hoisted(() => vi.fn())
const presenceStoreListeners = vi.hoisted(() => new Set<() => void>())
let mockPresenceSnapshot: NodePanelPresenceMap = {}

const emitMockPresenceSnapshot = (next: NodePanelPresenceMap) => {
  mockPresenceSnapshot = next
  presenceStoreListeners.forEach((listener) => listener())
}

const renderCollaboration = <T>(hook: () => T, enabled: boolean, canEdit = true) => {
  const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
  const store = createWorkflowStore({})
  const hooksStore = createHooksStore({
    accessControl: { ...fullWorkflowAccessControl, canEdit },
  })
  return renderHook(hook, {
    wrapper: ({ children }) =>
      createElement(
        QueryWrapper,
        null,
        createElement(EditorResourceScope, {
          resource: {
            kind: 'app',
            appId: 'app-1',
            mode: 'workflow',
            collaborationEnabled: enabled,
          },
          children: createElement(
            HooksStoreContext,
            { value: hooksStore },
            createElement(WorkflowContext, { value: store }, children),
          ),
        }),
      ),
  })
}

const mockStartTracking = vi.hoisted(() => vi.fn())
const mockStopTracking = vi.hoisted(() => vi.fn())
vi.mock('../../core/collaboration-manager', () => ({
  collaborationManager: {
    connect: (...args: unknown[]) => mockConnect(...args),
    disconnect: (...args: unknown[]) => mockDisconnect(...args),
    isConnected: () => mockIsConnected(),
    emitCursorMove: (...args: unknown[]) => mockEmitCursorMove(...args),
    getLeaderId: () => mockGetLeaderId(),
    onStateChange: (
      callback: (state: {
        isConnected?: boolean
        disconnectReason?: string
        error?: string
      }) => void,
    ) => {
      onStateChangeCallback = callback
      return unsubscribeState
    },
    onCursorUpdate: (callback: (cursors: Record<string, CursorPosition>) => void) => {
      onCursorCallback = callback
      return unsubscribeCursor
    },
    onOnlineUsersUpdate: (callback: (users: OnlineUser[]) => void) => {
      onUsersCallback = callback
      return unsubscribeUsers
    },
    onNodePanelPresenceUpdate: (callback: (presence: NodePanelPresenceMap) => void) => {
      onPresenceCallback = callback
      return unsubscribePresence
    },
    subscribeNodePanelPresence: (listener: () => void) => {
      presenceStoreListeners.add(listener)
      return () => {
        presenceStoreListeners.delete(listener)
        unsubscribePresence()
      }
    },
    getNodePanelPresence: (nodeId: string) => mockPresenceSnapshot[nodeId],
    onLeaderChange: (callback: (isLeader: boolean) => void) => {
      onLeaderCallback = callback
      return unsubscribeLeader
    },
  },
}))

vi.mock('../../services/cursor-service', () => ({
  CursorService: class {
    startTracking = mockStartTracking
    stopTracking = mockStopTracking
  },
}))

describe('useCollaboration', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    onStateChangeCallback = null
    onCursorCallback = null
    onUsersCallback = null
    onPresenceCallback = null
    onLeaderCallback = null
    presenceStoreListeners.clear()
    mockPresenceSnapshot = {}
    mockConnect.mockResolvedValue('conn-1')
    mockIsConnected.mockReturnValue(true)
  })

  it('connects, reacts to manager updates, and disconnects on unmount', async () => {
    const reactFlowStore: HookReactFlowStore = {
      getState: vi.fn(),
    }
    const { result, unmount } = renderCollaboration(
      () => useCollaboration('app-1', true, reactFlowStore),
      true,
    )

    await waitFor(() => {
      expect(mockConnect).toHaveBeenCalledWith('app-1', reactFlowStore)
    })

    act(() => {
      onStateChangeCallback?.({ isConnected: true })
      onUsersCallback?.([{ user_id: 'u1', username: 'U1', avatar: '', sid: 'sid-1' }])
      onCursorCallback?.({ u1: { x: 10, y: 20, userId: 'u1', timestamp: 1 } })
      onPresenceCallback?.({
        nodeA: { sid1: { userId: 'u1', username: 'U1', clientId: 'sid1', timestamp: 1 } },
      })
      onLeaderCallback?.(true)
    })

    await waitFor(() => {
      expect(result.current.isConnected).toBe(true)
      expect(result.current.onlineUsers).toEqual([
        { user_id: 'u1', username: 'U1', avatar: '', sid: 'sid-1' },
      ])
      expect(result.current.cursors.u1?.x).toBe(10)
      expect(result.current.nodePanelPresence.nodeA).toEqual({
        sid1: { userId: 'u1', username: 'U1', clientId: 'sid1', timestamp: 1 },
      })
      expect(result.current.isLeader).toBe(true)
      expect(result.current.leaderId).toBe('leader-1')
    })

    const ref = { current: document.createElement('div') }
    const reactFlowInstance: HookReactFlowInstance = {
      getZoom: () => 1,
      getViewport: () => ({ x: 0, y: 0, zoom: 1 }),
    } as HookReactFlowInstance
    result.current.startCursorTracking(ref, reactFlowInstance)
    expect(mockStartTracking).toHaveBeenCalledTimes(1)
    const emitPosition = mockStartTracking.mock.calls[0]?.[1] as (position: CursorPosition) => void
    emitPosition({ x: 1, y: 2, userId: 'u1', timestamp: 2 })
    expect(mockEmitCursorMove).toHaveBeenCalledWith({ x: 1, y: 2, userId: 'u1', timestamp: 2 })

    result.current.stopCursorTracking()
    expect(mockStopTracking).toHaveBeenCalled()

    unmount()
    expect(unsubscribeState).toHaveBeenCalled()
    expect(unsubscribeCursor).toHaveBeenCalled()
    expect(unsubscribeUsers).toHaveBeenCalled()
    expect(unsubscribePresence).toHaveBeenCalled()
    expect(unsubscribeLeader).toHaveBeenCalled()
    expect(mockDisconnect).toHaveBeenCalledWith('conn-1')
  })

  it.each([
    [false, true],
    [true, false],
  ])(
    'does not connect or track cursors when a collaboration gate is disabled',
    async (featureEnabled, canEdit) => {
      const { result } = renderCollaboration(
        () => useCollaboration('app-1', canEdit),
        featureEnabled,
      )

      await waitFor(() => {
        expect(mockConnect).not.toHaveBeenCalled()
        expect(result.current.isEnabled).toBe(false)
      })

      result.current.startCursorTracking({ current: document.createElement('div') })
      expect(mockStartTracking).not.toHaveBeenCalled()
    },
  )
})

describe('useNodePanelPresence', () => {
  const nodeAViewers = {
    sid1: { userId: 'u1', username: 'U1', clientId: 'sid1', timestamp: 2 },
  }
  const nodeBViewers = {
    sid2: { userId: 'u2', username: 'U2', clientId: 'sid2', timestamp: 1 },
  }

  beforeEach(() => {
    vi.clearAllMocks()
    onCursorCallback = null
    presenceStoreListeners.clear()
    mockPresenceSnapshot = {}
  })

  it('reads the node viewers without connecting or tracking cursors', () => {
    const { result, unmount } = renderCollaboration(() => useNodePanelPresence('nodeA'), true)
    expect(result.current).toBeUndefined()

    act(() => emitMockPresenceSnapshot({ nodeA: nodeAViewers }))

    expect(result.current).toBe(nodeAViewers)
    expect(mockConnect).not.toHaveBeenCalled()
    expect(onCursorCallback).toBeNull()

    unmount()
    expect(presenceStoreListeners.size).toBe(0)
    expect(mockDisconnect).not.toHaveBeenCalled()
  })

  it('does not re-render when only another node changes', () => {
    let renders = 0
    renderCollaboration(() => {
      renders += 1
      return useNodePanelPresence('nodeA')
    }, true)
    act(() => emitMockPresenceSnapshot({ nodeA: nodeAViewers }))
    const rendersWithViewers = renders

    act(() => emitMockPresenceSnapshot({ nodeA: nodeAViewers, nodeB: nodeBViewers }))

    expect(renders).toBe(rendersWithViewers)
  })

  it.each([
    { name: 'collaboration is disabled', enabled: false, canEdit: true },
    { name: 'the user cannot edit', enabled: true, canEdit: false },
  ])('ignores presence when $name', ({ enabled, canEdit }) => {
    mockPresenceSnapshot = { nodeA: nodeAViewers }
    const { result } = renderCollaboration(() => useNodePanelPresence('nodeA'), enabled, canEdit)

    expect(result.current).toBeUndefined()
    expect(presenceStoreListeners.size).toBe(0)
  })
})
