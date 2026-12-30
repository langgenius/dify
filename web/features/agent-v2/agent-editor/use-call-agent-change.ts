import type {
  AgentAppComposerResponse,
  AgentCallCandidateRef,
  AgentSoulConfig,
  CallTargetIdentity,
  ComposerSavePayloadWritable,
} from '@dify/contracts/api/console/agent/types.gen'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useQueryClient } from '@tanstack/react-query'
import { omit } from 'es-toolkit/object'
import isEqual from 'fast-deep-equal'
import { v4 as uuid } from 'uuid'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { callAgentCardOptions } from './configuration/call-agents/queries'

export type CallChange =
  | { type: 'add'; target: CallTargetIdentity }
  | { type: 'remove'; previous: AgentCallCandidateRef }
  | { type: 'replace'; previous: AgentCallCandidateRef; target: CallTargetIdentity }
  | { type: 'temporary'; enabled: boolean }

type Composer = Pick<AgentAppComposerResponse, 'agent_soul' | 'config_revision'>

function containsTarget(soul: AgentSoulConfig, target: CallTargetIdentity) {
  return soul.call_agents?.some(
    ({ kind, agent_id }) => kind === target.kind && agent_id === target.id,
  )
}

function editCandidates(
  soul: AgentSoulConfig,
  change: Extract<CallChange, { previous: AgentCallCandidateRef }>,
) {
  const candidates = [...(soul.call_agents ?? [])]
  const index = candidates.findIndex(
    ({ kind, agent_id }) => kind === change.previous.kind && agent_id === change.previous.agent_id,
  )
  if (index < 0) return
  if (change.type === 'replace') {
    if (candidates.some(({ agent_id }) => agent_id === change.target.id)) return
    candidates[index] = { kind: change.target.kind, agent_id: change.target.id }
  } else {
    candidates.splice(index, 1)
  }
  return candidates
}

function onlyUploadsChanged(previous: AgentSoulConfig, latest: AgentSoulConfig) {
  return (
    !isEqual(previous, latest) &&
    isEqual(
      omit(previous, ['config_files', 'config_skills']),
      omit(latest, ['config_files', 'config_skills']),
    )
  )
}

// Both editors own their own save queue and revision baseline. Serialize this
// operation with prompt edits so a new mention cannot undo a removal.
export function useCallAgentChange() {
  const queryClient = useQueryClient()
  const pendingAddsRef = useRefWithInit(() => new Map<string, ComposerSavePayloadWritable>())

  return async function saveChange<T extends Composer>(
    change: CallChange,
    current: T,
    {
      parent,
      canEdit,
      update,
      save,
      refresh,
      onConflict,
    }: {
      parent: Parameters<typeof callAgentCardOptions>[0]
      canEdit: (state: T) => boolean
      update: (state: T, soul: AgentSoulConfig) => ComposerSavePayloadWritable
      save: (body: ComposerSavePayloadWritable) => Promise<T>
      refresh: () => Promise<T | undefined>
      onConflict?: (state: T) => void
    },
  ): Promise<T | undefined> {
    const key = change.type === 'add' ? `${change.target.kind}:${change.target.id}` : undefined
    const replay = key ? pendingAddsRef.current.get(key) : undefined
    const roster = typeof parent === 'string'

    const attempt = async (state: T, retry: boolean): Promise<T | undefined> => {
      if (!canEdit(state)) return
      const soul = state.agent_soul
      let body: ComposerSavePayloadWritable
      if (change.type === 'add') {
        if (!replay && containsTarget(soul, change.target)) return
        body = replay ?? {
          variant: roster ? 'agent_app' : 'workflow',
          save_strategy: 'add_call_agent',
          candidate_kind: change.target.kind,
          candidate_agent_id: change.target.id,
          expected_config_revision: state.config_revision ?? '0',
          idempotency_key: uuid(),
        }
        if (key) pendingAddsRef.current.set(key, body)
      } else if (change.type === 'temporary') {
        if ((soul.allow_temporary_agents ?? false) === change.enabled) return state
        body = update(state, {
          ...omit(soul, roster ? ['config_files', 'call_agents'] : ['config_files']),
          allow_temporary_agents: change.enabled,
        })
      } else {
        const candidates = editCandidates(soul, change)
        if (!candidates) return
        if (change.type === 'replace') {
          await queryClient.query(callAgentCardOptions(parent, change.target))
          if (!canEdit(state)) return
        }
        body = update(state, {
          ...omit(soul, roster ? ['config_files', 'allow_temporary_agents'] : ['config_files']),
          call_agents: candidates,
        })
      }

      try {
        const saved = await save(body)
        if (key) pendingAddsRef.current.delete(key)
        // An idempotent replay can return a draft where the target was removed.
        if (change.type === 'add' && !containsTarget(saved.agent_soul, change.target)) return
        return saved
      } catch (error) {
        const status = getHttpErrorStatus(error)
        const uncertain = status === undefined || isTransientHttpError(error)
        if (key && !uncertain) pendingAddsRef.current.delete(key)
        if (
          status === 409 ||
          (uncertain && (change.type === 'replace' || change.type === 'temporary'))
        ) {
          const latest = await refresh().catch(() => undefined)
          if (!latest || !canEdit(latest)) throw error
          if (status === 409) {
            // A rejected Add needs a new key when an upload advanced the revision.
            if (
              retry &&
              !replay &&
              latest.config_revision &&
              latest.config_revision !== state.config_revision &&
              onlyUploadsChanged(soul, latest.agent_soul)
            )
              return attempt(latest, false)
            onConflict?.(latest)
          } else if (
            (change.type === 'replace' &&
              isEqual(latest.agent_soul.call_agents, body.agent_soul?.call_agents)) ||
            (change.type === 'temporary' &&
              (latest.agent_soul.allow_temporary_agents ?? false) === change.enabled)
          )
            return latest
        }
        throw error
      }
    }
    return attempt(current, true)
  }
}
