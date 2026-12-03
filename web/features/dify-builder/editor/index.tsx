'use client'

import type { ReactNode } from 'react'
import type { SessionRunEvents } from '../session/types'
import type { DifyBuilderCanvasSnapshot } from './initial-draft'
import type { Edge, Node } from '@/app/components/workflow/types'
import type { WorkflowDraftRefreshResult } from '@/features/dify-builder/editor/use-canvas-refresh'
import { useQueryClient } from '@tanstack/react-query'
import { useStore as useAtomStore, useAtomValue } from 'jotai'
import { ScopeProvider } from 'jotai-scope'
import { useHydrateAtoms } from 'jotai/utils'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { DifyBuilderAttachmentScope } from '../composer/attachment-scope'
import { useDifyBuilderAttachmentDraft } from '../composer/use-attachment-draft'
import { pendingBuilderPromptAtom } from '../creation/pending-prompt'
import { DifyBuilderSessionPersistence } from '../session/persistence'
import { difyBuilderSessionScopedAtoms } from '../session/state'
import { getSessionStorageKey } from '../session/storage'
import { useDifyBuilderSessionController } from '../session/use-session-controller'
import { difyBuilderRuntimeAtom, difyBuilderScopedAtoms } from '../state'
import { DifyBuilderCanvasLockCleanup } from './canvas-lock-cleanup'
import { DifyBuilderCreationStart } from './creation-start'
import { useDifyBuilderCanvasEvents } from './use-canvas-events'
import { useDifyBuilderCanvasRefresh } from './use-canvas-refresh'
import { useWorkflowDifyBuilderEnabled } from './use-enabled'
import { useDifyBuilderRunEvents } from './use-run-events'

type DifyBuilderProviderProps = {
  appId?: string
  canEdit: boolean
  creationReady?: boolean
  children: ReactNode
  getCanvasSnapshot: () => DifyBuilderCanvasSnapshot
  onRefreshCanvas: (shouldApply: () => boolean) => Promise<WorkflowDraftRefreshResult>
  onSyncDraft: (saveDraft: boolean, signal: AbortSignal) => Promise<void>
  tenantId?: string
  userId?: string
}

const DifyBuilderProviderContent = ({
  appId,
  canEdit,
  creationReady = false,
  children,
  getCanvasSnapshot,
  onRefreshCanvas,
  onSyncDraft,
  tenantId,
  userId,
}: DifyBuilderProviderProps) => {
  const enabled = useWorkflowDifyBuilderEnabled()
  const pendingCreation = useAtomValue(pendingBuilderPromptAtom)
  const setShowPanel = useStore((state) => state.setShowDifyBuilderPanel)
  const fileUploadConfig = useStore((state) => state.fileUploadConfig)
  const setPublishedAt = useStore((state) => state.setPublishedAt)
  const setLastPublishedHasUserInput = useStore((state) => state.setLastPublishedHasUserInput)
  const queryClient = useQueryClient()
  const publicationRequestIdRef = useRef(0)

  useEffect(
    () => () => {
      publicationRequestIdRef.current += 1
    },
    [appId],
  )

  const onPublishWorkflow = useCallback(() => {
    if (!appId) return
    const requestId = ++publicationRequestIdRef.current
    const publishedQuery = appWorkflowQueryOptions(appId)
    void queryClient
      .cancelQueries({ queryKey: publishedQuery.queryKey, exact: true })
      .then(() => {
        if (requestId !== publicationRequestIdRef.current) return null
        return queryClient.query({ ...publishedQuery, staleTime: 0 })
      })
      .then((publishedWorkflow) => {
        if (requestId !== publicationRequestIdRef.current || !publishedWorkflow) return
        setPublishedAt(publishedWorkflow.created_at)
        const graph = publishedWorkflow.graph
        const nodes = Array.isArray(graph?.nodes) ? (graph.nodes as Node[]) : []
        const edges = Array.isArray(graph?.edges) ? (graph.edges as Edge[]) : []
        const startNodeIds = nodes
          .filter((node) => node?.data?.type === BlockEnum.Start)
          .map((node) => node.id)
        setLastPublishedHasUserInput(edges.some((edge) => startNodeIds.includes(edge.source)))
      })
      .catch((error) => {
        console.warn('[dify-builder] refresh published workflow failed', error)
      })
  }, [appId, queryClient, setLastPublishedHasUserInput, setPublishedAt])

  const onResetPublication = useCallback(() => {
    publicationRequestIdRef.current += 1
  }, [])

  const runEvents = useDifyBuilderRunEvents(appId)
  const attachmentDraft = useDifyBuilderAttachmentDraft()
  const store = useAtomStore()
  const onCanvasRefreshed = useCallback(() => {
    store.get(difyBuilderRuntimeAtom)?.session.onCanvasRefreshed()
  }, [store])
  const canvasRefresh = useDifyBuilderCanvasRefresh(onRefreshCanvas, onCanvasRefreshed)
  const canvasEvents = useDifyBuilderCanvasEvents(onPublishWorkflow, onResetPublication)
  const sessionEvents = useMemo<SessionRunEvents>(
    () => ({
      ...runEvents,
      ...attachmentDraft,
      onCommandStarted: canvasRefresh.cancel,
      onSessionStateChanged: (state) => {
        canvasEvents.onSessionStateChanged(state)
        void canvasRefresh.refresh()
      },
      onCanvasEvent: (event) => {
        runEvents.onCanvasEvent(event)
        canvasEvents.onCanvasEvent(event)
        if (event.event === 'graph_changed') void canvasRefresh.refresh()
      },
      finishCommand: () => {
        runEvents.finishCommand()
        canvasRefresh.finishCommand()
      },
      reset: () => {
        runEvents.reset()
        canvasEvents.reset()
        canvasRefresh.reset()
      },
    }),
    [attachmentDraft, canvasEvents, canvasRefresh, runEvents],
  )
  const session = useDifyBuilderSessionController(onSyncDraft, sessionEvents, enabled)
  const runtime = useMemo(
    () => ({
      appId,
      canEdit,
      enabled,
      getCanvasSnapshot,
      session,
      retryCanvasRefresh: canvasRefresh.retry,
      setShowPanel,
      fileUploadConfig,
    }),
    [
      appId,
      canEdit,
      enabled,
      getCanvasSnapshot,
      session,
      setShowPanel,
      fileUploadConfig,
      canvasRefresh.retry,
    ],
  )

  useHydrateAtoms([[difyBuilderRuntimeAtom, runtime]] as const)
  useLayoutEffect(() => {
    store.set(difyBuilderRuntimeAtom, runtime)
  }, [runtime, store])

  return (
    <>
      <DifyBuilderCanvasLockCleanup enabled={enabled} />
      {children}
      {/* Install canvas and panel handlers before restoring a session. */}
      <DifyBuilderSessionPersistence
        appId={appId}
        enabled={enabled}
        restore={session.restore}
        tenantId={tenantId}
        userId={userId}
      />
      {enabled && canEdit && pendingCreation && pendingCreation.appId === appId && (
        <DifyBuilderCreationStart appId={appId} ready={creationReady} />
      )}
    </>
  )
}

export const DifyBuilderProvider = (props: DifyBuilderProviderProps) => {
  const scopeKey = getSessionStorageKey(props.tenantId, props.userId, props.appId) ?? 'unscoped'
  return (
    <ScopeProvider
      key={scopeKey}
      atoms={[...difyBuilderSessionScopedAtoms, ...difyBuilderScopedAtoms]}
      name="DifyBuilder"
    >
      <DifyBuilderAttachmentScope>
        <DifyBuilderProviderContent {...props} />
      </DifyBuilderAttachmentScope>
    </ScopeProvider>
  )
}
