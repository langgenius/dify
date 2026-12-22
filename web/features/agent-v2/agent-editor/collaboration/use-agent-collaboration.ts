'use client'

import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentCollaborationState } from './client'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { zAgentSoulConfig } from '@dify/contracts/api/console/agent/zod.gen'
import { useQueryClient } from '@tanstack/react-query'
import { useStore } from 'jotai'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { WebSocketClient } from '@/app/components/workflow/collaboration/core/websocket-manager'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import {
  agentComposerDraftAtom,
  agentComposerSavedDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { AgentCollaborationClient } from './client'
import { createAgentPendingDraftStore } from './pending-store'

export function useAgentCollaboration({
  agentId,
  enabled,
  bindComposer,
  baseConfig,
}: {
  agentId: string
  enabled: boolean
  bindComposer: boolean
  baseConfig?: AgentSoulConfig
}) {
  const store = useStore()
  const queryClient = useQueryClient()
  const clientRef = useRef<AgentCollaborationClient | null>(null)
  const bindingRef = useRef(bindComposer)
  const baseConfigRef = useRef(baseConfig)
  const applyingRef = useRef(false)
  const localSyncErrorRef = useRef<Error>(undefined)
  const [state, setState] = useState<AgentCollaborationState>({
    status: 'connecting',
    users: [],
    pending: false,
  })

  useLayoutEffect(() => {
    bindingRef.current = bindComposer
    baseConfigRef.current = baseConfig
    const config = clientRef.current?.state.config
    if (bindComposer && config && !localSyncErrorRef.current) {
      applyingRef.current = true
      const draft = agentSoulConfigToFormState(config)
      store.set(agentComposerDraftAtom, draft)
      if (!clientRef.current?.state.pending) store.set(agentComposerSavedDraftAtom, draft)
      applyingRef.current = false
    }
  }, [baseConfig, bindComposer, store])

  useEffect(() => {
    if (!enabled) return
    const transport = new WebSocketClient()
    let previousDraft: AgentSoulConfigFormState = store.get(agentComposerDraftAtom)
    let previousConfigKey: string | undefined
    let previousPublished: boolean | undefined
    let previousDraftUpdatedAt: number | null | undefined
    const client = new AgentCollaborationClient(
      agentId,
      transport.connect(agentId),
      (next) => {
        setState(localSyncErrorRef.current ? { ...next, status: 'error', pending: true } : next)
        if (
          next.config &&
          bindingRef.current &&
          !applyingRef.current &&
          !localSyncErrorRef.current
        ) {
          applyingRef.current = true
          const draft = agentSoulConfigToFormState(next.config)
          store.set(agentComposerDraftAtom, draft)
          if (!next.pending) store.set(agentComposerSavedDraftAtom, draft)
          previousDraft = draft
          applyingRef.current = false
        }
        const configKey = JSON.stringify(next.config)
        if (
          next.config &&
          (previousConfigKey !== configKey ||
            previousPublished !== next.published ||
            previousDraftUpdatedAt !== next.draft?.updated_at)
        ) {
          previousConfigKey = configKey
          previousPublished = next.published
          previousDraftUpdatedAt = next.draft?.updated_at
          const canonical = zAgentSoulConfig.parse(next.config)
          queryClient.setQueryData(
            consoleQuery.agent.byAgentId.composer.get.queryKey({
              input: { params: { agent_id: agentId } },
            }),
            (current) =>
              current
                ? {
                    ...current,
                    agent_soul: canonical,
                    draft: next.draft ?? current.draft,
                    active_config_is_published:
                      (next.published ?? current.active_config_is_published) &&
                      (next.published !== undefined ||
                        JSON.stringify(current.agent_soul) === configKey),
                  }
                : current,
          )
        }
      },
      () => {
        void invalidateQueryKeys(queryClient, [
          consoleQuery.agent.byAgentId.composer.get.queryKey({
            input: { params: { agent_id: agentId } },
          }),
          consoleQuery.agent.byAgentId.versions.get.key(),
        ])
      },
      createAgentPendingDraftStore(),
    )
    clientRef.current = client
    const unsubscribe = store.sub(agentComposerDraftAtom, () => {
      const nextDraft = store.get(agentComposerDraftAtom)
      const previous = previousDraft
      previousDraft = nextDraft
      if (
        applyingRef.current ||
        !bindingRef.current ||
        nextDraft === store.get(agentComposerSavedDraftAtom)
      )
        return
      const base = client.state.config ?? baseConfigRef.current
      applyingRef.current = true
      try {
        localSyncErrorRef.current = undefined
        client.setConfig(
          formStateToAgentSoulConfig({
            baseConfig: base,
            formState: previous,
            currentModel: previous.model,
          }),
          formStateToAgentSoulConfig({
            baseConfig: base,
            formState: nextDraft,
            currentModel: nextDraft.model,
          }),
        )
      } catch (error) {
        localSyncErrorRef.current =
          error instanceof Error ? error : new Error('Agent sync failed', { cause: error })
        setState({ ...client.state, status: 'error', pending: true })
      } finally {
        applyingRef.current = false
      }
    })
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (client.state.pending || localSyncErrorRef.current) {
        event.preventDefault()
      }
    }
    const syncTabActivity = () => client.setTabActive(!document.hidden && document.hasFocus())
    syncTabActivity()
    window.addEventListener('focus', syncTabActivity)
    window.addEventListener('blur', syncTabActivity)
    document.addEventListener('visibilitychange', syncTabActivity)
    window.addEventListener('beforeunload', beforeUnload)
    client.connect()
    return () => {
      unsubscribe()
      window.removeEventListener('focus', syncTabActivity)
      window.removeEventListener('blur', syncTabActivity)
      document.removeEventListener('visibilitychange', syncTabActivity)
      window.removeEventListener('beforeunload', beforeUnload)
      client.disconnect()
      clientRef.current = null
    }
  }, [agentId, enabled, queryClient, store])

  const flush = useCallback(async () => {
    // Lexical commits a pending input transaction in a microtask before its CRDT update is enqueued.
    await Promise.resolve()
    if (!enabled) return
    if (localSyncErrorRef.current) throw localSyncErrorRef.current
    if (!clientRef.current) throw new Error('not_ready')
    await clientRef.current.flush()
  }, [enabled])
  const applyPrompt = useCallback(
    (previous: string, next: string) => {
      try {
        const client = clientRef.current
        if (!client) throw new Error('not_ready')
        localSyncErrorRef.current = undefined
        client.setConfig(
          { prompt: { system_prompt: previous } },
          { prompt: { system_prompt: next } },
        )
      } catch (error) {
        localSyncErrorRef.current =
          error instanceof Error ? error : new Error('Agent sync failed', { cause: error })
        applyingRef.current = true
        store.set(agentComposerDraftAtom, (draft) => ({ ...draft, prompt: next }))
        applyingRef.current = false
        setState((current) => ({ ...current, status: 'error', pending: true }))
      }
    },
    [store],
  )
  const setPresence = useCallback(
    (section: string | null, cursor?: { anchor: number; focus: number } | null) => {
      clientRef.current?.setPresence(section, cursor)
    },
    [],
  )
  const reconnect = useCallback(() => {
    const socket = clientRef.current?.socket
    socket?.disconnect().connect()
  }, [])
  return {
    ...state,
    flush,
    applyPrompt,
    setPresence,
    reconnect,
    enabled,
  }
}
