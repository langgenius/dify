import type { Viewport } from 'reactflow'
import type { StateCreator } from 'zustand'
import type { Edge, EnvironmentVariable, Node } from '@/app/components/workflow/types'
import type { RAGPipelineVariables } from '@/models/pipeline'
import { debounce } from 'es-toolkit/compat'

type DebouncedFunc = {
  (fn: () => void): void
  cancel?: () => void
  flush?: () => void
}

export type WorkflowDraftSliceShape = {
  backupDraft?: {
    nodes: Node[]
    edges: Edge[]
    viewport: Viewport
    features?: Record<string, any>
    environmentVariables: EnvironmentVariable[]
    draftReplacementId?: string | null
    // Knowledge pipeline input fields; previewing a version replaces them too.
    ragPipelineVariables?: RAGPipelineVariables
  }
  setBackupDraft: (backupDraft?: WorkflowDraftSliceShape['backupDraft']) => void
  debouncedSyncWorkflowDraft: DebouncedFunc
  syncWorkflowDraftHash: string
  syncWorkflowDraftIsEmpty: boolean | undefined
  setSyncWorkflowDraftHash: (hash: string, graph?: { nodes: unknown[]; edges: unknown[] }) => void
  /** The import that the canvas graph comes from, as the server names it. */
  draftReplacementId: string | null
  setDraftReplacementId: (draftReplacementId: string | null) => void
  isSyncingWorkflowDraft: boolean
  setIsSyncingWorkflowDraft: (isSyncingWorkflowDraft: boolean) => void
  isWorkflowDataLoaded: boolean
  setIsWorkflowDataLoaded: (loaded: boolean) => void
  nodes: Node[]
  setNodes: (nodes: Node[]) => void
  registerPromptFlush: (flush: () => void) => () => void
  flushPendingPrompts: () => void
  flushPendingSync: () => void
}

export const createWorkflowDraftSlice: StateCreator<WorkflowDraftSliceShape> = (set) => {
  const promptFlushes = new Set<() => void>()
  // Create the debounced function and store it with access to cancel/flush methods
  const debouncedFn = debounce((syncWorkflowDraft: () => void) => syncWorkflowDraft(), 5000, {
    maxWait: 10000,
  })

  return {
    backupDraft: undefined,
    setBackupDraft: (backupDraft) => set(() => ({ backupDraft })),
    debouncedSyncWorkflowDraft: debouncedFn,
    syncWorkflowDraftHash: '',
    syncWorkflowDraftIsEmpty: undefined,
    setSyncWorkflowDraftHash: (syncWorkflowDraftHash, graph) =>
      set(() => ({
        syncWorkflowDraftHash,
        syncWorkflowDraftIsEmpty: graph
          ? graph.nodes.length === 0 && graph.edges.length === 0
          : undefined,
      })),
    draftReplacementId: null,
    setDraftReplacementId: (draftReplacementId) => set(() => ({ draftReplacementId })),
    isSyncingWorkflowDraft: false,
    setIsSyncingWorkflowDraft: (isSyncingWorkflowDraft) => set(() => ({ isSyncingWorkflowDraft })),
    isWorkflowDataLoaded: false,
    setIsWorkflowDataLoaded: (loaded) => set(() => ({ isWorkflowDataLoaded: loaded })),
    nodes: [],
    setNodes: (nodes) => set(() => ({ nodes })),
    registerPromptFlush: (flush) => {
      promptFlushes.add(flush)
      return () => {
        promptFlushes.delete(flush)
      }
    },
    flushPendingPrompts: () => {
      for (const flush of promptFlushes) flush()
    },
    flushPendingSync: () => {
      // Flush any pending debounced sync operations
      if (debouncedFn.flush) debouncedFn.flush()
    },
  }
}
