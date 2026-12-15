import type { WorkflowSliceShape } from '@/app/components/workflow/store/workflow/workflow-slice'
import type { EnvironmentVariablePatch } from '@/service/workflow'
import { act } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createStore } from 'zustand'
import { createWorkflowDraftSlice } from '@/app/components/workflow/store/workflow/workflow-draft-slice'
import { BlockEnum } from '@/app/components/workflow/types'
import { markAppDeletionFailed, markAppDeletionStarted } from '@/service/app-deletion'
import { renderHookWithConsoleQuery } from '@/test/console/query-data'
import { useNodesSyncDraft } from '../use-nodes-sync-draft'

const mockGetNodes = vi.fn()
const mockPostWithKeepalive = vi.fn()
let draftStore = createStore(createWorkflowDraftSlice)
const mockSetDraftUpdatedAt = vi.fn()
const mockGetNodesReadOnly = vi.fn()
const mockCollaborationIsConnected = vi.fn()
const mockCollaborationGetIsLeader = vi.fn()
const mockCollaborationRequestWorkflowSync = vi.fn()
const mockCollaborationCanPersistLocalGraph = vi.fn()
const mockCollaborationCanFlushGraphOnPageClose = vi.fn()
const mockCollaborationCanUseLocalDraftFallback = vi.fn()
const mockSetShowConfirm = vi.fn<(confirmation: WorkflowSliceShape['showConfirm']) => void>()
let isCollaborationEnabled = false

let reactFlowState: {
  getNodes: typeof mockGetNodes
  edges: Array<Record<string, unknown>>
  transform: [number, number, number]
}

let workflowStoreState: {
  appId: string
  isWorkflowDataLoaded: boolean
  conversationVariables: Array<Record<string, unknown>>
  setDraftUpdatedAt: typeof mockSetDraftUpdatedAt
  showConfirm: WorkflowSliceShape['showConfirm']
  setShowConfirm: typeof mockSetShowConfirm
}

let featuresState: {
  features: {
    opening: { enabled: boolean; opening_statement: string; suggested_questions: string[] }
    suggested: Record<string, unknown>
    text2speech: Record<string, unknown>
    speech2text: Record<string, unknown>
    citation: Record<string, unknown>
    moderation: Record<string, unknown>
    file: Record<string, unknown>
  }
}

vi.mock('reactflow', () => ({
  useStoreApi: () => ({ getState: () => reactFlowState }),
}))

vi.mock('@/app/components/workflow/store', () => ({
  useWorkflowStore: () => ({
    getState: () => ({ ...draftStore.getState(), ...workflowStoreState }),
  }),
}))

vi.mock('@/app/components/base/features/hooks', () => ({
  useFeaturesStore: () => ({
    getState: () => featuresState,
  }),
}))

vi.mock('@/app/components/workflow/hooks/use-workflow', () => ({
  useNodesReadOnly: () => ({ getNodesReadOnly: mockGetNodesReadOnly }),
}))

vi.mock('@/app/components/workflow/collaboration/core/collaboration-manager', () => ({
  collaborationManager: {
    isConnected: (...args: unknown[]) => mockCollaborationIsConnected(...args),
    getIsLeader: (...args: unknown[]) => mockCollaborationGetIsLeader(...args),
    requestWorkflowSync: (...args: unknown[]) => mockCollaborationRequestWorkflowSync(...args),
    canPersistLocalGraph: (...args: unknown[]) => mockCollaborationCanPersistLocalGraph(...args),
    canFlushGraphOnPageClose: (...args: unknown[]) =>
      mockCollaborationCanFlushGraphOnPageClose(...args),
    canUseLocalDraftFallback: (...args: unknown[]) =>
      mockCollaborationCanUseLocalDraftFallback(...args),
  },
}))

const mockFetchWorkflowDraft = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/console')>()),
  consoleClient: { apps: { byAppId: { workflows: { draft: { get: mockFetchWorkflowDraft } } } } },
}))

const mockSyncWorkflowDraft = vi.fn()
vi.mock('@/service/workflow', () => ({
  syncWorkflowDraft: (p: unknown) => mockSyncWorkflowDraft(p),
}))

vi.mock('@/service/fetch', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/fetch')>()
  return {
    ...actual,
    postWithKeepalive: (...args: unknown[]) => mockPostWithKeepalive(...args),
  }
})
vi.mock('@/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/config')>()
  return { ...actual, API_PREFIX: '/api' }
})

const mockHandleRefreshWorkflowDraft = vi.fn()
vi.mock('../use-workflow-refresh-draft', () => ({
  useWorkflowRefreshDraft: () => ({ handleRefreshWorkflowDraft: mockHandleRefreshWorkflowDraft }),
}))

const renderUseNodesSyncDraft = () =>
  renderHookWithConsoleQuery(() => useNodesSyncDraft(), {
    systemFeatures: { enable_collaboration_mode: isCollaborationEnabled },
  })

const startNode = { id: 'n1', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start } }
const draftRequest = (params: unknown) => ({ url: '/apps/app-1/workflows/draft', params })

const createPendingDraftRefresh = () => {
  type Draft = { hash: string; graph: { nodes: unknown[]; edges: unknown[] } }
  let resolve!: (draft: Draft) => void
  const promise = new Promise<Draft>((done) => {
    resolve = done
  })
  return { promise, resolve }
}

const enableCollaborativeFollower = () => {
  isCollaborationEnabled = true
  mockCollaborationIsConnected.mockReturnValue(true)
  mockCollaborationGetIsLeader.mockReturnValue(false)
}

const startDraftSave = async (
  result: { current: ReturnType<typeof useNodesSyncDraft> },
  ...args: Parameters<ReturnType<typeof useNodesSyncDraft>['doSyncWorkflowDraft']>
) => {
  let syncPromise!: ReturnType<ReturnType<typeof useNodesSyncDraft>['doSyncWorkflowDraft']>
  await act(async () => {
    syncPromise = result.current.doSyncWorkflowDraft(...args)
  })
  return { syncPromise }
}

describe('useNodesSyncDraft', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockSetShowConfirm.mockImplementation((confirmation) => {
      workflowStoreState.showConfirm = confirmation
    })
    reactFlowState = {
      getNodes: mockGetNodes,
      edges: [],
      transform: [0, 0, 1],
    }
    draftStore = createStore(createWorkflowDraftSlice)
    draftStore.setState({ syncWorkflowDraftHash: 'hash-123' })
    workflowStoreState = {
      appId: 'app-1',
      isWorkflowDataLoaded: true,
      conversationVariables: [],
      setDraftUpdatedAt: mockSetDraftUpdatedAt,
      showConfirm: undefined,
      setShowConfirm: mockSetShowConfirm,
    }
    featuresState = {
      features: {
        opening: { enabled: false, opening_statement: '', suggested_questions: [] },
        suggested: {},
        text2speech: {},
        speech2text: {},
        citation: {},
        moderation: {},
        file: {},
      },
    }
    mockGetNodesReadOnly.mockReturnValue(false)
    mockGetNodes.mockReturnValue([startNode])
    mockFetchWorkflowDraft.mockResolvedValue({
      hash: 'hash-123',
      graph: { nodes: mockGetNodes(), edges: [] },
    })
    mockSyncWorkflowDraft.mockResolvedValue({ hash: 'new', updated_at: 1 })
    mockCollaborationIsConnected.mockReturnValue(false)
    mockCollaborationGetIsLeader.mockReturnValue(true)
    mockCollaborationCanPersistLocalGraph.mockReturnValue(true)
    mockCollaborationCanFlushGraphOnPageClose.mockReturnValue(true)
    mockCollaborationCanUseLocalDraftFallback.mockReturnValue(false)
    mockCollaborationRequestWorkflowSync.mockResolvedValue({
      hash: 'remote-hash',
      updatedAt: 2,
    })
    isCollaborationEnabled = false
  })

  it.each([
    { scenario: 'no nodes', nodes: [] },
    {
      scenario: 'only the local start placeholder',
      nodes: [
        {
          id: 'start-placeholder',
          position: { x: 0, y: 0 },
          data: { type: BlockEnum.StartPlaceholder },
        },
      ],
    },
  ])('saves an already empty draft with $scenario without confirmation', async ({ nodes }) => {
    const callbacks = { onSuccess: vi.fn(), onSettled: vi.fn() }
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    mockGetNodes.mockReturnValue(nodes)
    const { result } = renderUseNodesSyncDraft()
    const { syncPromise } = await startDraftSave(result, false, callbacks)

    expect(workflowStoreState.showConfirm).toBeUndefined()

    await act(async () => {
      await expect(syncPromise).resolves.toEqual({ hash: 'new', updatedAt: 1 })
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        params: expect.objectContaining({
          graph: expect.objectContaining({ nodes: [], edges: [] }),
          force: true,
        }),
      }),
    )
    expect(callbacks.onSuccess).toHaveBeenCalledOnce()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('does not confirm again when another hook saves the successfully cleared draft', async () => {
    draftStore.setState({ syncWorkflowDraftIsEmpty: false })
    mockGetNodes.mockReturnValue([])
    const first = renderUseNodesSyncDraft().result
    const second = renderUseNodesSyncDraft().result
    const { syncPromise: firstSave } = await startDraftSave(first)

    expect(workflowStoreState.showConfirm).toBeDefined()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await firstSave
    })

    const { syncPromise: secondSave } = await startDraftSave(second)

    expect(workflowStoreState.showConfirm).toBeUndefined()

    await act(async () => {
      await expect(secondSave).resolves.toEqual({ hash: 'new', updatedAt: 1 })
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledTimes(2)
  })

  it('requires confirmation again when clearing the draft failed to save', async () => {
    mockSyncWorkflowDraft.mockRejectedValueOnce(new Error('Draft save failed'))
    draftStore.setState({ syncWorkflowDraftIsEmpty: false })
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()
    const { syncPromise: firstSave } = await startDraftSave(result)

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await expect(firstSave).resolves.toBeNull()
    })

    const { syncPromise: retry } = await startDraftSave(result)

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()

    await act(async () => {
      workflowStoreState.showConfirm?.onCancel?.()
      await expect(retry).resolves.toBeNull()
    })
  })

  it('confirms clearing a previously empty draft after another hook saved nodes', async () => {
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    const first = renderUseNodesSyncDraft().result
    const second = renderUseNodesSyncDraft().result

    await act(async () => {
      await first.current.doSyncWorkflowDraft()
    })
    mockGetNodes.mockReturnValue([])

    const { syncPromise } = await startDraftSave(second)

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await syncPromise
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledTimes(2)
  })

  it('confirms a queued clear when an earlier save populates an initially empty draft', async () => {
    let finishEarlierSave!: (response: { hash: string; updated_at: number }) => void
    mockSyncWorkflowDraft.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishEarlierSave = resolve
        }),
    )
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    const { result } = renderUseNodesSyncDraft()
    const { syncPromise: earlierSave } = await startDraftSave(result)
    mockGetNodes.mockReturnValue([])
    const { syncPromise: emptySave } = await startDraftSave(result)

    expect(workflowStoreState.showConfirm).toBeUndefined()

    await act(async () => {
      await expect(result.current.doSyncWorkflowDraft()).resolves.toBeNull()
    })

    await act(async () => {
      finishEarlierSave({ hash: 'populated-draft', updated_at: 1 })
      await earlierSave
    })

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await emptySave
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledTimes(2)
  })

  it('skips repeated saves from the same hook while confirmation is open', async () => {
    draftStore.setState({ syncWorkflowDraftIsEmpty: false })
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()
    const callbacks = { onSettled: vi.fn() }
    const { syncPromise: firstSave } = await startDraftSave(result)
    const { syncPromise: repeatedSave } = await startDraftSave(result, false, callbacks)

    expect(callbacks.onSettled).toHaveBeenCalledOnce()

    await act(async () => {
      workflowStoreState.showConfirm?.onCancel?.()
      await expect(firstSave).resolves.toBeNull()
      await expect(repeatedSave).resolves.toBeNull()
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
  })

  it('saves without confirmation after another collaborator has already cleared the draft', async () => {
    enableCollaborativeFollower()
    draftStore.setState({ syncWorkflowDraftIsEmpty: false })
    const { result } = renderUseNodesSyncDraft()
    // The peer's committed clear arrives through CRDT without updating this client's save metadata.
    mockFetchWorkflowDraft.mockResolvedValue({
      hash: 'peer-empty-hash',
      graph: { nodes: [], edges: [] },
    })
    mockGetNodes.mockReturnValue([])
    const { syncPromise } = await startDraftSave(result)

    expect(workflowStoreState.showConfirm).toBeUndefined()

    await act(async () => {
      await expect(syncPromise).resolves.toEqual({ hash: 'new', updatedAt: 1 })
    })

    expect(mockFetchWorkflowDraft).toHaveBeenCalledExactlyOnceWith(
      { params: { app_id: 'app-1' } },
      { context: { silent: true } },
    )
    expect(mockSyncWorkflowDraft).toHaveBeenCalledExactlyOnceWith(
      draftRequest(
        expect.objectContaining({
          hash: 'peer-empty-hash',
          graph: expect.objectContaining({ nodes: [], edges: [] }),
          force: true,
        }),
      ),
    )
    expect(mockCollaborationRequestWorkflowSync).not.toHaveBeenCalled()
  })

  it('confirms a newly populated server draft even when the last local save was empty', async () => {
    enableCollaborativeFollower()
    mockFetchWorkflowDraft.mockResolvedValue({
      hash: 'peer-populated-hash',
      graph: { nodes: [startNode], edges: [] },
    })
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()
    const { syncPromise } = await startDraftSave(result)

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await syncPromise
    })

    // Refreshing persisted metadata must leave the initiating client's empty canvas intact.
    expect(mockSyncWorkflowDraft).toHaveBeenCalledExactlyOnceWith(
      draftRequest(
        expect.objectContaining({
          hash: 'peer-populated-hash',
          graph: expect.objectContaining({ nodes: [], edges: [] }),
          force: true,
        }),
      ),
    )
  })

  it('does not clear a collaborative draft when its persisted state cannot be refreshed', async () => {
    enableCollaborativeFollower()
    mockFetchWorkflowDraft.mockRejectedValue(new Error('Draft refresh failed'))
    const callbacks = { onError: vi.fn(), onSettled: vi.fn() }
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await expect(result.current.doSyncWorkflowDraft(false, callbacks)).resolves.toBeNull()
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).toHaveBeenCalledOnce()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('keeps a newer successful save when another hook finishes an older metadata refresh', async () => {
    enableCollaborativeFollower()
    const olderRefresh = createPendingDraftRefresh()
    const newerRefresh = createPendingDraftRefresh()
    mockFetchWorkflowDraft
      .mockReturnValueOnce(olderRefresh.promise)
      .mockReturnValueOnce(newerRefresh.promise)
    draftStore.setState({ syncWorkflowDraftIsEmpty: true })
    mockGetNodes.mockReturnValue([])
    const first = renderUseNodesSyncDraft().result
    const second = renderUseNodesSyncDraft().result
    const { syncPromise: firstSave } = await startDraftSave(first)
    const { syncPromise: secondSave } = await startDraftSave(second)

    await act(async () => {
      newerRefresh.resolve({ hash: 'peer-empty-hash', graph: { nodes: [], edges: [] } })
      await secondSave
    })
    await act(async () => {
      olderRefresh.resolve({
        hash: 'hash-123',
        graph: { nodes: [startNode], edges: [] },
      })
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()

    await act(async () => {
      await firstSave
    })

    expect(mockSyncWorkflowDraft).toHaveBeenLastCalledWith(
      draftRequest(
        expect.objectContaining({ hash: 'new', graph: expect.objectContaining({ nodes: [] }) }),
      ),
    )
  })

  it.each(['a node is restored', 'the hook unmounts', 'the graph becomes untrusted'] as const)(
    'skips a collaborative clear when %s during persisted-state refresh',
    async (change) => {
      enableCollaborativeFollower()
      const refresh = createPendingDraftRefresh()
      mockFetchWorkflowDraft.mockReturnValue(refresh.promise)
      const callbacks = { onError: vi.fn(), onSettled: vi.fn() }
      draftStore.setState({ syncWorkflowDraftIsEmpty: true })
      mockGetNodes.mockReturnValue([])
      const { result, unmount } = renderUseNodesSyncDraft()
      const { syncPromise } = await startDraftSave(result, false, callbacks)

      if (change === 'a node is restored') mockGetNodes.mockReturnValue([startNode])
      else if (change === 'the hook unmounts') unmount()
      else mockCollaborationCanPersistLocalGraph.mockReturnValue(false)

      await act(async () => {
        refresh.resolve({ hash: 'peer-empty-hash', graph: { nodes: [], edges: [] } })
        await expect(syncPromise).resolves.toBeNull()
      })

      expect(workflowStoreState.showConfirm).toBeUndefined()
      expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
      expect(callbacks.onError).not.toHaveBeenCalled()
      expect(callbacks.onSettled).toHaveBeenCalledOnce()
    },
  )

  it('should wait for confirmation before saving an empty graph with force', async () => {
    mockGetNodes.mockReturnValue([])
    const callbacks = {
      onSuccess: vi.fn(),
      onError: vi.fn(),
      onSettled: vi.fn(),
    }
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(workflowStoreState.showConfirm).toEqual(
      expect.objectContaining({
        title: 'workflow.common.clearCanvasConfirmTitle',
        desc: 'workflow.common.clearCanvasConfirmDescription',
      }),
    )
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onSettled).not.toHaveBeenCalled()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await expect(syncPromise).resolves.toEqual({ hash: 'new', updatedAt: 1 })
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({
          graph: expect.objectContaining({ nodes: [], edges: [] }),
          force: true,
        }),
      }),
    )
    expect(callbacks.onSuccess).toHaveBeenCalledOnce()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('should settle a canceled empty save without posting or reporting an error', async () => {
    mockGetNodes.mockReturnValue([])
    const callbacks = {
      onSuccess: vi.fn(),
      onError: vi.fn(),
      onSettled: vi.fn(),
    }
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(workflowStoreState.showConfirm?.onCancel).toBeDefined()
    await act(async () => {
      workflowStoreState.showConfirm?.onCancel?.()
      await expect(syncPromise).resolves.toBeNull()
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onSuccess).not.toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('should save a nonempty graph without confirmation or force', async () => {
    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft()
    })

    expect(mockSetShowConfirm).not.toHaveBeenCalled()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.not.objectContaining({ force: expect.anything() }),
      }),
    )
  })

  it('should confirm a graph that is empty after filtering placeholders and temporary entities', async () => {
    mockGetNodes.mockReturnValue([
      {
        id: 'start-placeholder',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.StartPlaceholder },
      },
      {
        id: 'temp-node',
        position: { x: 1, y: 1 },
        data: { type: BlockEnum.Answer, _isTempNode: true },
      },
    ])
    reactFlowState.edges = [
      {
        id: 'temp-edge',
        source: 'start-placeholder',
        target: 'temp-node',
        data: { _isTemp: true },
      },
    ]
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft()
    })

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await syncPromise
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({
          graph: expect.objectContaining({ nodes: [], edges: [] }),
          force: true,
        }),
      }),
    )
  })

  it('should skip an empty page-close save without opening confirmation', () => {
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).not.toHaveBeenCalled()
    expect(mockSetShowConfirm).not.toHaveBeenCalled()
  })

  it('should keep one confirmation when another hook instance tries to save the empty graph', async () => {
    mockGetNodes.mockReturnValue([])
    const first = renderUseNodesSyncDraft()
    const second = renderUseNodesSyncDraft()
    const secondCallbacks = { onError: vi.fn(), onSettled: vi.fn() }
    let firstSave!: ReturnType<typeof first.result.current.doSyncWorkflowDraft>

    await act(async () => {
      firstSave = first.result.current.doSyncWorkflowDraft()
    })
    const confirmation = workflowStoreState.showConfirm

    await act(async () => {
      await expect(
        second.result.current.doSyncWorkflowDraft(false, secondCallbacks),
      ).resolves.toBeNull()
    })

    expect(mockSetShowConfirm).toHaveBeenCalledOnce()
    expect(workflowStoreState.showConfirm).toBe(confirmation)
    expect(secondCallbacks.onError).not.toHaveBeenCalled()
    expect(secondCallbacks.onSettled).toHaveBeenCalledOnce()

    await act(async () => {
      confirmation?.onConfirm()
      await firstSave
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()
  })

  it('should not save the old empty graph when a node is added before confirmation', async () => {
    mockGetNodes.mockReturnValue([])
    const callbacks = { onError: vi.fn(), onSettled: vi.fn() }
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft(false, callbacks)
    })

    mockGetNodes.mockReturnValue([
      { id: 'new-node', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start } },
    ])

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await expect(syncPromise).resolves.toBeNull()
    })

    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('should recheck a queued empty graph after an earlier save finishes', async () => {
    let finishEarlierSave!: (response: { hash: string; updated_at: number }) => void
    let notifySaveStarted!: () => void
    const saveStarted = new Promise<void>((resolve) => {
      notifySaveStarted = resolve
    })
    mockSyncWorkflowDraft.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishEarlierSave = resolve
          notifySaveStarted()
        }),
    )
    const callbacks = { onError: vi.fn(), onSettled: vi.fn() }
    const { result } = renderUseNodesSyncDraft()
    let earlierSave!: ReturnType<typeof result.current.doSyncWorkflowDraft>
    let emptySave!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    act(() => {
      earlierSave = result.current.doSyncWorkflowDraft()
    })
    await saveStarted
    mockGetNodes.mockReturnValue([])

    act(() => {
      emptySave = result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(workflowStoreState.showConfirm).toBeUndefined()

    mockGetNodes.mockReturnValue([
      { id: 'restored-node', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start } },
    ])

    await act(async () => {
      finishEarlierSave({ hash: 'earlier-save', updated_at: 1 })
      await earlierSave
      await expect(emptySave).resolves.toBeNull()
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledOnce()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('should not apply empty-canvas consent to another app', async () => {
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft()
    })

    workflowStoreState.appId = 'app-2'
    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await expect(syncPromise).resolves.toBeNull()
    })

    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
  })

  it('should cancel a pending empty save when its owning hook unmounts', async () => {
    mockGetNodes.mockReturnValue([])
    const callbacks = { onError: vi.fn(), onSettled: vi.fn() }
    const { result, unmount } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft(false, callbacks)
    })
    expect(workflowStoreState.showConfirm).toBeDefined()

    unmount()
    await expect(syncPromise).resolves.toBeNull()

    expect(workflowStoreState.showConfirm).toBeUndefined()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalledOnce()
  })

  it('should confirm and save an empty collaborative follower graph in the initiating tab', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    mockGetNodes.mockReturnValue([])
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft()
    })

    expect(workflowStoreState.showConfirm).toBeDefined()
    expect(mockCollaborationRequestWorkflowSync).not.toHaveBeenCalled()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()

    await act(async () => {
      workflowStoreState.showConfirm?.onConfirm()
      await syncPromise
    })

    expect(mockCollaborationRequestWorkflowSync).not.toHaveBeenCalled()
    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({ force: true, _is_collaborative: true }),
      }),
    )
  })

  it('should call handleRefreshWorkflowDraft(true) — not updating canvas — on draft_workflow_not_sync', async () => {
    const error = {
      json: vi.fn().mockResolvedValue({ code: 'draft_workflow_not_sync' }),
      bodyUsed: false,
    }
    mockSyncWorkflowDraft.mockRejectedValue(error)

    const { result } = renderUseNodesSyncDraft()
    await act(async () => {
      await result.current.doSyncWorkflowDraft(false)
    })
    await new Promise((r) => setTimeout(r, 0))

    expect(mockHandleRefreshWorkflowDraft).toHaveBeenCalledWith(true)
  })

  it('should NOT refresh when notRefreshWhenSyncError=true', async () => {
    const error = {
      json: vi.fn().mockResolvedValue({ code: 'draft_workflow_not_sync' }),
      bodyUsed: false,
    }
    mockSyncWorkflowDraft.mockRejectedValue(error)

    const { result } = renderUseNodesSyncDraft()
    await act(async () => {
      await result.current.doSyncWorkflowDraft(true)
    })
    await new Promise((r) => setTimeout(r, 0))

    expect(mockHandleRefreshWorkflowDraft).not.toHaveBeenCalled()
  })

  it('should NOT refresh for a different error code', async () => {
    const error = { json: vi.fn().mockResolvedValue({ code: 'other_error' }), bodyUsed: false }
    mockSyncWorkflowDraft.mockRejectedValue(error)

    const { result } = renderUseNodesSyncDraft()
    await act(async () => {
      await result.current.doSyncWorkflowDraft(false)
    })
    await new Promise((r) => setTimeout(r, 0))

    expect(mockHandleRefreshWorkflowDraft).not.toHaveBeenCalled()
  })

  it('should ignore non-JSON sync errors without throwing an unhandled rejection', async () => {
    const error = {
      json: vi.fn().mockRejectedValue(new SyntaxError('Unexpected token U')),
      bodyUsed: false,
    }
    const callbacks = {
      onError: vi.fn(),
      onSettled: vi.fn(),
    }
    mockSyncWorkflowDraft.mockRejectedValue(error)

    const { result } = renderUseNodesSyncDraft()
    await act(async () => {
      await expect(result.current.doSyncWorkflowDraft(false, callbacks)).resolves.toBeNull()
    })

    expect(error.json).toHaveBeenCalled()
    expect(mockHandleRefreshWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should treat unavailable workflow data as a skipped sync instead of an error', async () => {
    workflowStoreState = {
      ...workflowStoreState,
      isWorkflowDataLoaded: false,
    }
    const callbacks = {
      onError: vi.fn(),
      onSettled: vi.fn(),
    }

    const { result } = renderUseNodesSyncDraft()
    await act(async () => {
      await expect(result.current.doSyncWorkflowDraft(false, callbacks)).resolves.toBeNull()
    })

    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should capture the graph before a queued sync runs after the canvas is torn down', async () => {
    const draftNode = {
      id: 'n1',
      position: { x: 0, y: 0 },
      data: { type: BlockEnum.Start, label: 'Start' },
    }
    const draftEdge = {
      id: 'edge-1',
      source: 'n1',
      target: 'n2',
      data: { stable: 'keep' },
    }
    mockGetNodes.mockReturnValue([draftNode])
    reactFlowState = {
      ...reactFlowState,
      edges: [draftEdge],
      transform: [10, 20, 1.5],
    }

    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    act(() => {
      syncPromise = result.current.doSyncWorkflowDraft(false)

      // Simulate ReactFlow clearing its store immediately after the page starts unmounting.
      mockGetNodes.mockReturnValue([])
      reactFlowState = {
        ...reactFlowState,
        edges: [],
        transform: [0, 0, 1],
      }
    })

    await act(async () => {
      await syncPromise
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({
          graph: {
            nodes: [draftNode],
            edges: [draftEdge],
            viewport: { x: 10, y: 20, zoom: 1.5 },
          },
        }),
      }),
    )
  })

  it('should not include source_workflow_id in draft sync payloads', async () => {
    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false)
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.not.objectContaining({
          source_workflow_id: expect.anything(),
        }),
      }),
    )
  })

  it('should strip temp entities and private data, use the latest hash, and invoke success callbacks', async () => {
    reactFlowState = {
      ...reactFlowState,
      edges: [
        {
          id: 'edge-1',
          source: 'n1',
          target: 'n2',
          data: { _isTemp: false, _private: 'drop', stable: 'keep' },
        },
        {
          id: 'placeholder-edge',
          source: 'start-placeholder',
          target: 'n1',
          data: { stable: 'drop' },
        },
        { id: 'temp-edge', source: 'n2', target: 'n3', data: { _isTemp: true } },
      ],
      transform: [10, 20, 1.5],
    }
    mockGetNodes.mockReturnValue([
      {
        id: 'n1',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.Start, _tempField: 'drop', label: 'Start' },
      },
      {
        id: 'start-placeholder',
        position: { x: 1, y: 1 },
        data: { type: BlockEnum.StartPlaceholder },
      },
      {
        id: 'temp-node',
        position: { x: 2, y: 2 },
        data: { type: BlockEnum.Answer, _isTempNode: true },
      },
    ])
    draftStore.setState({ syncWorkflowDraftHash: 'latest-hash' })
    workflowStoreState = {
      ...workflowStoreState,
      conversationVariables: [{ id: 'conversation-1', value: 'conversation' }],
    }
    featuresState = {
      features: {
        opening: { enabled: true, opening_statement: 'Hello', suggested_questions: ['Q1'] },
        suggested: { enabled: true },
        text2speech: { enabled: true },
        speech2text: { enabled: true },
        citation: { enabled: true },
        moderation: { enabled: false },
        file: { enabled: true },
      },
    }

    const callbacks = {
      onSuccess: vi.fn(),
      onError: vi.fn(),
      onSettled: vi.fn(),
    }

    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith({
      url: '/apps/app-1/workflows/draft',
      params: {
        graph: {
          nodes: [
            { id: 'n1', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start, label: 'Start' } },
          ],
          edges: [{ id: 'edge-1', source: 'n1', target: 'n2', data: { stable: 'keep' } }],
          viewport: { x: 10, y: 20, zoom: 1.5 },
        },
        features: {
          opening_statement: 'Hello',
          suggested_questions: ['Q1'],
          suggested_questions_after_answer: { enabled: true },
          text_to_speech: { enabled: true },
          speech_to_text: { enabled: true },
          retriever_resource: { enabled: true },
          sensitive_word_avoidance: { enabled: false },
          file_upload: { enabled: true },
        },
        conversation_variables: [{ id: 'conversation-1', value: 'conversation' }],
        hash: 'latest-hash',
      },
    })
    expect(draftStore.getState()).toMatchObject({
      syncWorkflowDraftHash: 'new',
      syncWorkflowDraftIsEmpty: false,
    })
    expect(mockSetDraftUpdatedAt).toHaveBeenCalledWith(1)
    expect(callbacks.onSuccess).toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should include an environment variable patch in a full draft sync', async () => {
    const environmentVariablePatch: EnvironmentVariablePatch = {
      environmentVariables: [
        {
          id: 'env-1',
          name: 'for_summarize',
          description: '',
          value_type: 'llm',
          value: {
            provider: 'langgenius/openai/openai',
            name: 'gpt-4.1',
            mode: 'chat',
          },
        },
      ],
      deletedEnvironmentVariableIds: ['env-2'],
    }
    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false, undefined, { environmentVariablePatch })
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({
          environment_variable_patch: {
            environment_variables: environmentVariablePatch.environmentVariables,
            deleted_environment_variable_ids:
              environmentVariablePatch.deletedEnvironmentVariableIds,
          },
        }),
      }),
    )
  })

  it('should keep pending inline Agent v2 nodes in draft without incomplete bindings', async () => {
    reactFlowState = {
      ...reactFlowState,
      edges: [
        {
          id: 'edge-1',
          source: 'n1',
          target: 'pending-agent',
          data: { sourceType: BlockEnum.Start, targetType: BlockEnum.Agent },
        },
        { id: 'temp-edge', source: 'temp-node', target: 'pending-agent', data: {} },
      ],
    }
    mockGetNodes.mockReturnValue([
      { id: 'n1', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start } },
      {
        id: 'pending-agent',
        position: { x: 1, y: 1 },
        data: {
          type: BlockEnum.Agent,
          title: 'Agent',
          desc: '',
          agent_node_kind: 'dify_agent',
          version: '2',
          agent_binding: {
            binding_type: 'inline_agent',
          },
          _isTempNode: true,
          _openInlineAgentPanel: true,
          selected: true,
        },
      },
      {
        id: 'temp-node',
        position: { x: 2, y: 2 },
        data: { type: BlockEnum.Answer, _isTempNode: true },
      },
    ])

    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false)
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        params: expect.objectContaining({
          graph: expect.objectContaining({
            nodes: [
              { id: 'n1', position: { x: 0, y: 0 }, data: { type: BlockEnum.Start } },
              {
                id: 'pending-agent',
                position: { x: 1, y: 1 },
                data: {
                  type: BlockEnum.Agent,
                  title: 'Agent',
                  desc: '',
                  agent_node_kind: 'dify_agent',
                  version: '2',
                  agent_binding: {
                    binding_type: 'inline_agent',
                  },
                  selected: true,
                },
              },
            ],
            edges: [
              {
                id: 'edge-1',
                source: 'n1',
                target: 'pending-agent',
                data: { sourceType: BlockEnum.Start, targetType: BlockEnum.Agent },
              },
            ],
          }),
        }),
      }),
    )
  })

  it('should post workflow draft with keepalive when the page closes', () => {
    reactFlowState = {
      ...reactFlowState,
      transform: [1, 2, 3],
    }
    workflowStoreState = {
      ...workflowStoreState,
      conversationVariables: [{ id: 'conversation-1' }],
    }

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).toHaveBeenCalledWith(
      '/api/apps/app-1/workflows/draft',
      expect.objectContaining({
        graph: expect.objectContaining({
          viewport: { x: 1, y: 2, zoom: 3 },
        }),
        hash: 'hash-123',
      }),
    )
  })

  it('should skip draft persistence without reporting an error while the app is being deleted', async () => {
    const callbacks = {
      onError: vi.fn(),
      onSettled: vi.fn(),
    }
    markAppDeletionStarted('app-1')

    try {
      const { result } = renderUseNodesSyncDraft()

      await act(async () => {
        await result.current.doSyncWorkflowDraft(false, callbacks)
        result.current.syncWorkflowDraftWhenPageClose()
      })

      expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
      expect(mockPostWithKeepalive).not.toHaveBeenCalled()
      expect(callbacks.onError).not.toHaveBeenCalled()
      expect(callbacks.onSettled).toHaveBeenCalledOnce()
    } finally {
      markAppDeletionFailed('app-1')
    }
  })

  it('should not report an in-flight draft failure after app deletion starts', async () => {
    let rejectSync!: (reason?: unknown) => void
    let resolveStarted!: () => void
    const started = new Promise<void>((resolve) => {
      resolveStarted = resolve
    })
    mockSyncWorkflowDraft.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectSync = reject
          resolveStarted()
        }),
    )
    const callbacks = {
      onError: vi.fn(),
      onSettled: vi.fn(),
    }
    const { result } = renderUseNodesSyncDraft()
    let syncPromise!: ReturnType<typeof result.current.doSyncWorkflowDraft>

    await act(async () => {
      syncPromise = result.current.doSyncWorkflowDraft(false, callbacks)
    })
    await started
    markAppDeletionStarted('app-1')

    try {
      await act(async () => {
        rejectSync(new Error('App not found'))
        await syncPromise
      })

      expect(callbacks.onError).not.toHaveBeenCalled()
      expect(callbacks.onSettled).toHaveBeenCalledOnce()
    } finally {
      markAppDeletionFailed('app-1')
    }
  })

  it('should not post the local start placeholder when the page closes', () => {
    reactFlowState = {
      ...reactFlowState,
      edges: [{ id: 'placeholder-edge', source: 'start-placeholder', target: 'n1', data: {} }],
    }
    mockGetNodes.mockReturnValue([
      {
        id: 'start-placeholder',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.StartPlaceholder },
      },
      { id: 'n1', position: { x: 1, y: 1 }, data: { type: BlockEnum.Start } },
    ])

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).toHaveBeenCalledWith(
      '/api/apps/app-1/workflows/draft',
      expect.objectContaining({
        graph: expect.objectContaining({
          nodes: [{ id: 'n1', position: { x: 1, y: 1 }, data: { type: BlockEnum.Start } }],
          edges: [],
        }),
      }),
    )
  })

  it('should wait for the leader save result when current user is collaboration follower', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    const callbacks = {
      onSuccess: vi.fn(),
      onError: vi.fn(),
      onSettled: vi.fn(),
    }

    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(mockCollaborationRequestWorkflowSync).toHaveBeenCalled()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(draftStore.getState()).toMatchObject({
      syncWorkflowDraftHash: 'remote-hash',
      syncWorkflowDraftIsEmpty: false,
    })
    expect(mockSetDraftUpdatedAt).toHaveBeenCalledWith(2)
    expect(callbacks.onSuccess).toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should report a failed leader save to the follower caller', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    mockCollaborationRequestWorkflowSync.mockRejectedValue(new Error('sync timeout'))
    const callbacks = {
      onSuccess: vi.fn(),
      onError: vi.fn(),
      onSettled: vi.fn(),
    }

    const { result } = renderUseNodesSyncDraft()

    let syncResult: unknown
    await act(async () => {
      syncResult = await result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(syncResult).toBeNull()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onSuccess).not.toHaveBeenCalled()
    expect(callbacks.onError).toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should force a directed sync request to save locally even before leader status arrives', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)

    const { result } = renderUseNodesSyncDraft()

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false, undefined, { forceLocal: true })
    })

    expect(mockCollaborationRequestWorkflowSync).not.toHaveBeenCalled()
    expect(mockSyncWorkflowDraft).toHaveBeenCalled()
  })

  it('should not queue a directed local save behind the requester waiting for its ack', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    let resolveRemoteSync: ((result: { hash: string; updatedAt: number }) => void) | undefined
    mockCollaborationRequestWorkflowSync.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveRemoteSync = resolve
      }),
    )
    const { result } = renderUseNodesSyncDraft()

    let requesterSync: Promise<unknown> | undefined
    await act(async () => {
      requesterSync = result.current.doSyncWorkflowDraft()
      await Promise.resolve()
    })

    await act(async () => {
      await result.current.doSyncWorkflowDraft(false, undefined, { forceLocal: true })
    })

    expect(mockSyncWorkflowDraft).toHaveBeenCalledTimes(1)

    resolveRemoteSync?.({ hash: 'remote-hash', updatedAt: 2 })
    await act(async () => {
      await requesterSync
    })
  })

  it('should not persist an untrusted collaborative graph', async () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(true)
    mockCollaborationCanPersistLocalGraph.mockReturnValue(false)
    const callbacks = {
      onError: vi.fn(),
      onSettled: vi.fn(),
    }

    const { result } = renderUseNodesSyncDraft()

    let syncResult: unknown
    await act(async () => {
      syncResult = await result.current.doSyncWorkflowDraft(false, callbacks)
    })

    expect(syncResult).toBeNull()
    expect(mockSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(callbacks.onError).not.toHaveBeenCalled()
    expect(callbacks.onSettled).toHaveBeenCalled()
  })

  it('should skip keepalive sync on page close when current user is collaboration follower', () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    mockCollaborationCanFlushGraphOnPageClose.mockReturnValue(false)

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).not.toHaveBeenCalled()
  })

  it('should allow the trusted sole leader to flush with keepalive while hidden', () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(true)
    mockCollaborationGetIsLeader.mockReturnValue(true)
    mockCollaborationCanFlushGraphOnPageClose.mockReturnValue(true)

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).toHaveBeenCalledTimes(1)
  })

  it('should still flush with keepalive on page close when collaboration is enabled but never connected', () => {
    // Without a connection there is no leader election, so the collaborative flush guard can never
    // be satisfied. Skipping the save here would silently drop the edits made before leaving.
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(false)
    mockCollaborationGetIsLeader.mockReturnValue(false)
    mockCollaborationCanFlushGraphOnPageClose.mockReturnValue(false)
    mockCollaborationCanUseLocalDraftFallback.mockReturnValue(true)

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).toHaveBeenCalledTimes(1)
  })

  it('should not flush an untrusted graph after an established collaboration disconnects', () => {
    isCollaborationEnabled = true
    mockCollaborationIsConnected.mockReturnValue(false)
    mockCollaborationCanFlushGraphOnPageClose.mockReturnValue(false)
    mockCollaborationCanUseLocalDraftFallback.mockReturnValue(false)

    const { result } = renderUseNodesSyncDraft()

    act(() => {
      result.current.syncWorkflowDraftWhenPageClose()
    })

    expect(mockPostWithKeepalive).not.toHaveBeenCalled()
  })
})
