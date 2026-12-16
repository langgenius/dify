import type { DifyBuilderAttachmentPayload } from '@dify/contracts/api/console/dify-builder/types.gen'
import type { UploadConfig } from '@dify/contracts/api/console/files/types.gen'
import type { DifyBuilderCanvasSnapshot } from './editor/initial-draft'
import type { InteractionResponseCopy } from './interactions/optimistic-response'
import type {
  ChecklistErrorPayload,
  DifyBuilderActiveInteraction,
  DifyBuilderLocalInteractionResponse,
  DifyBuilderSessionController,
  SessionModel,
  SessionView,
} from './types'
import { atom } from 'jotai'
import { atomWithMutation, queryClientAtom } from 'jotai-tanstack-query'
import { v4 as uuid4 } from 'uuid'
import { shouldStartBuildSession } from './editor/initial-draft'
import {
  createOptimisticInteractionResponse,
  receiptSnapshotFor,
} from './interactions/optimistic-response'
import { isModelStatusErrorCode } from './session/errors'
import {
  difyBuilderActiveCommandAtom,
  difyBuilderActiveSessionIdAtom,
  difyBuilderConversationAtom,
  difyBuilderLifecycleControlAtom,
  difyBuilderLocalUserMessageAtom,
  difyBuilderMaterialControlAtom,
  difyBuilderRetryableMessageAtom,
  difyBuilderSessionBusyAtom,
  difyBuilderSessionErrorCodeAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
  difyBuilderTaskControlAtom,
  isUnknownFixControl,
} from './session/state'

export type DifyBuilderRuntime = {
  fileUploadConfig?: UploadConfig
  appId?: string
  canEdit: boolean
  enabled: boolean
  getCanvasSnapshot: () => DifyBuilderCanvasSnapshot
  session: DifyBuilderSessionController
  retryCanvasRefresh: () => void
  setShowPanel: (show: boolean) => void
}

const isActiveStatus = (status?: string) => status === 'processing'
const canContinueConversation = (status?: string) =>
  status === 'complete' || status === 'waiting_input' || status === 'waiting_confirmation'

export const difyBuilderRuntimeAtom = atom<DifyBuilderRuntime | null>(null)
export const difyBuilderAppIdAtom = atom((get) => get(difyBuilderRuntimeAtom)?.appId)
const difyBuilderFixMutationKeyAtom = atom((get) => [
  'dify-builder',
  'start-fix',
  get(difyBuilderAppIdAtom),
])
const difyBuilderStartFixMutationAtom = atomWithMutation((get) => ({
  mutationKey: get(difyBuilderFixMutationKeyAtom),
  mutationFn: (startFix: () => Promise<boolean>) => startFix(),
  retry: false,
}))
export const difyBuilderSelectedModelAtom = atom<SessionModel | null>(null)
export const difyBuilderDraftAtom = atom('')
export const difyBuilderLocalInteractionResponseAtom =
  atom<DifyBuilderLocalInteractionResponse | null>(null)
export const difyBuilderLocalErrorAtom = atom('')
export const difyBuilderRunRestoreErrorAtom = atom('')
const difyBuilderChecklistOverrideErrorsAtom = atom<ChecklistErrorPayload[]>([])
const difyBuilderChecklistReaderAtom = atom<{ read: () => ChecklistErrorPayload[] } | null>(null)
export const difyBuilderChecklistErrorsAtom = atom(
  (get) =>
    get(difyBuilderChecklistReaderAtom)?.read() ?? get(difyBuilderChecklistOverrideErrorsAtom),
  (_get, set, errors: ChecklistErrorPayload[]) => {
    set(difyBuilderChecklistOverrideErrorsAtom, errors)
  },
)
export const difyBuilderCanvasRefreshGenerationAtom = atom(0)
export const difyBuilderCanvasRefreshingAtom = atom(false)
export const difyBuilderCanvasRefreshFailedAtom = atom(false)
export const difyBuilderCanvasPendingRefreshAtom = atom<{
  sessionId: string
} | null>(null)
export const difyBuilderCanvasAppliedViewAtom = atom<{
  sessionId: string
  version: number
} | null>(null)
const difyBuilderChecklistEvaluatedGenerationAtom = atom(-1)

export const difyBuilderScopedAtoms = [
  difyBuilderRuntimeAtom,
  difyBuilderSelectedModelAtom,
  difyBuilderDraftAtom,
  difyBuilderLocalInteractionResponseAtom,
  difyBuilderLocalErrorAtom,
  difyBuilderRunRestoreErrorAtom,
  difyBuilderChecklistOverrideErrorsAtom,
  difyBuilderChecklistReaderAtom,
  difyBuilderCanvasRefreshGenerationAtom,
  difyBuilderCanvasRefreshingAtom,
  difyBuilderCanvasRefreshFailedAtom,
  difyBuilderCanvasPendingRefreshAtom,
  difyBuilderCanvasAppliedViewAtom,
  difyBuilderChecklistEvaluatedGenerationAtom,
] as const

export const difyBuilderAvailableAtom = atom((get) => get(difyBuilderRuntimeAtom)?.enabled === true)
export const difyBuilderHasSessionAtom = atom(
  (get) =>
    get(difyBuilderSessionViewAtom) !== null ||
    get(difyBuilderActiveCommandAtom) !== null ||
    get(difyBuilderLocalUserMessageAtom) !== null,
)
const difyBuilderOpeningRecoveryDeferredAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  // The initial stream can observe the new session before the opening command acquires its lock.
  return (
    !!view?.interrupted &&
    view.version === 1 &&
    !view.last_command_id &&
    get(difyBuilderSessionBusyAtom)
  )
})
export const difyBuilderInteractionRefAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  return view?.pending_fix_context ? null : (view?.active_interaction ?? null)
})
const difyBuilderInteractionAtom = atom<DifyBuilderActiveInteraction | null>((get) => {
  const interaction = get(difyBuilderInteractionRefAtom)
  if (!interaction) return null
  const card = get(difyBuilderConversationAtom).find((item) => item.seq === interaction.card_seq)
  return card ? { ...interaction, card } : null
})
export const difyBuilderActiveInteractionAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  const interaction = get(difyBuilderInteractionAtom)
  return interaction?.valid_at_version === view?.version ? interaction : null
})
const isFixDecision = (view: SessionView | null, id: unknown) =>
  Boolean(
    view?.pending_fix_context &&
    (id === 'dismiss_fix' || id === 'stop_and_switch_fix') &&
    view.actions?.some(
      (action) =>
        action.id === id &&
        typeof action.payload?.fix_intent_id === 'string' &&
        typeof action.payload.expected_task_id === 'string',
    ),
  )
export const difyBuilderPendingFixAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  return isFixDecision(view, 'dismiss_fix') || isFixDecision(view, 'stop_and_switch_fix')
})
export const difyBuilderDecisionAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  const decision = view?.decision ?? null
  if (!decision || get(difyBuilderOpeningRecoveryDeferredAtom)) return null
  if (view?.pending_fix_context)
    return {
      ...decision,
      options: decision.options?.filter((option) => isFixDecision(view, option.id)),
    }
  return decision
})
export const difyBuilderInterruptedAtom = atom(
  (get) =>
    !!get(difyBuilderSessionViewAtom)?.interrupted && !get(difyBuilderOpeningRecoveryDeferredAtom),
)
export const difyBuilderViewVersionAtom = atom(
  (get) => get(difyBuilderSessionViewAtom)?.version ?? 0,
)
export const difyBuilderSessionIdAtom = atom(
  (get) =>
    get(difyBuilderSessionViewAtom)?.session_id ??
    get(difyBuilderActiveCommandAtom)?.session_id ??
    null,
)
const difyBuilderRunStatusAtom = atom(
  (get) =>
    get(difyBuilderActiveCommandAtom)?.run_status ?? get(difyBuilderSessionViewAtom)?.run_status,
)
export const DIFY_BUILDER_CANVAS_REFRESH_PHASES = new Set([
  'modify',
  'test',
  'review',
  'publish',
  'complete',
])
export const difyBuilderCanvasReadyAtom = atom((get) => {
  if (get(difyBuilderCanvasRefreshingAtom) || get(difyBuilderCanvasRefreshFailedAtom)) return false
  const view = get(difyBuilderSessionViewAtom)
  if (view && get(difyBuilderCanvasPendingRefreshAtom)?.sessionId === view.session_id) return false
  if (!view?.phase || !DIFY_BUILDER_CANVAS_REFRESH_PHASES.has(view.phase)) return true
  const applied = get(difyBuilderCanvasAppliedViewAtom)
  return applied?.sessionId === view.session_id && applied.version === view.version
})
export const difyBuilderSessionModelAtom = atom(
  (get) => get(difyBuilderSessionViewAtom)?.model ?? null,
)
export const difyBuilderRunActiveAtom = atom((get) => isActiveStatus(get(difyBuilderRunStatusAtom)))
export const difyBuilderInteractionBusyAtom = atom(
  (get) =>
    get(difyBuilderMaterialControlAtom)?.phase === 'pending' ||
    get(difyBuilderMaterialControlAtom)?.phase === 'unknown' ||
    get(difyBuilderStartFixMutationAtom).isPending ||
    get(difyBuilderLifecycleControlAtom) !== null ||
    get(difyBuilderSessionBusyAtom) ||
    get(difyBuilderTaskControlAtom) !== null ||
    (get(difyBuilderRunActiveAtom) && !get(difyBuilderInterruptedAtom)) ||
    get(difyBuilderCanvasRefreshingAtom),
)
export const difyBuilderTaskControlOperationAtom = atom((get) => {
  const control = get(difyBuilderTaskControlAtom)
  if (control) return control.operation
  if (get(difyBuilderRunActiveAtom) && !get(difyBuilderInterruptedAtom)) return 'stop'
  const view = get(difyBuilderSessionViewAtom)
  return view?.run_status === 'paused' && view.task_status !== 'abandoned' ? 'resume' : null
})
export const difyBuilderCanControlTaskAtom = atom((get) => {
  if (get(difyBuilderLifecycleControlAtom)) return false
  const runtime = get(difyBuilderRuntimeAtom)
  const control = get(difyBuilderTaskControlAtom)
  if (!runtime?.enabled || !runtime.canEdit) return false
  if (control) return control.phase === 'unknown'
  const view = get(difyBuilderSessionViewAtom)
  const command = get(difyBuilderActiveCommandAtom)
  if (get(difyBuilderTaskControlOperationAtom) === 'stop')
    return Boolean(get(difyBuilderSessionIdAtom) && (view?.version || command?.version))
  return (
    view?.run_status === 'paused' &&
    !view.canvas_read_only &&
    !get(difyBuilderSessionBusyAtom) &&
    get(difyBuilderCanvasReadyAtom)
  )
})
export const difyBuilderControlTaskAtom = atom(null, (get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  if (!runtime || !get(difyBuilderCanControlTaskAtom)) return Promise.resolve(false)
  return get(difyBuilderTaskControlOperationAtom) === 'stop'
    ? runtime.session.stopTask()
    : runtime.session.resumeTask()
})
export const difyBuilderRetryCanvasRefreshAtom = atom(null, (get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  if (!runtime || !get(difyBuilderCanvasRefreshFailedAtom) || get(difyBuilderInteractionBusyAtom))
    return false
  runtime.retryCanvasRefresh()
  return true
})
export const difyBuilderCanComposeAtom = atom((get) => {
  if (get(difyBuilderInteractionBusyAtom) || !get(difyBuilderCanvasReadyAtom)) return false
  const view = get(difyBuilderSessionViewAtom)
  if (view?.decision || view?.active_interaction) return false
  if (view?.recovery || view?.app_revision?.conflicted) return false
  return !view || view.task_status === 'abandoned' || canContinueConversation(view.run_status)
})
export const difyBuilderCanSendDraftAtom = atom(
  (get) => get(difyBuilderCanComposeAtom) && Boolean(get(difyBuilderDraftAtom).trim()),
)
export const difyBuilderCanAddMaterialAtom = atom((get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const view = get(difyBuilderSessionViewAtom)
  const material = get(difyBuilderMaterialControlAtom)
  if (
    !runtime?.enabled ||
    !runtime.canEdit ||
    view?.conversation_cleared ||
    view?.run_status === 'paused' ||
    view?.task_status === 'abandoned' ||
    view?.recovery ||
    view?.pending_fix_context ||
    get(difyBuilderLifecycleControlAtom) ||
    get(difyBuilderTaskControlAtom) ||
    material
  )
    return false
  return get(difyBuilderCanComposeAtom)
})
export const difyBuilderCheckMaterialAtom = atom(null, (get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  return runtime?.enabled &&
    get(difyBuilderMaterialControlAtom)?.phase === 'unknown' &&
    !get(difyBuilderSessionBusyAtom)
    ? (runtime.session.retryMaterial ?? runtime.session.refresh)()
    : Promise.resolve(false)
})
export const difyBuilderModelReadonlyAtom = atom((get) => {
  const view = get(difyBuilderSessionViewAtom)
  return (
    get(difyBuilderInteractionBusyAtom) ||
    !get(difyBuilderCanvasReadyAtom) ||
    isActiveStatus(view?.run_status) ||
    view?.run_status === 'paused' ||
    !!view?.recovery ||
    !!view?.app_revision?.conflicted
  )
})
export const difyBuilderRecheckReadyAtom = atom(
  (get) =>
    get(difyBuilderCanvasReadyAtom) &&
    get(difyBuilderChecklistEvaluatedGenerationAtom) ===
      get(difyBuilderCanvasRefreshGenerationAtom),
)
export const difyBuilderErrorAtom = atom(
  (get) =>
    get(difyBuilderLocalErrorAtom) ||
    (isModelStatusErrorCode(get(difyBuilderSessionErrorCodeAtom))
      ? ''
      : get(difyBuilderSessionLastErrorAtom)) ||
    get(difyBuilderRunRestoreErrorAtom),
)
export const difyBuilderCanStartFixAtom = atom((get) => {
  const runtime = get(difyBuilderRuntimeAtom)

  return !!(
    get(difyBuilderAvailableAtom) &&
    runtime?.canEdit &&
    !get(difyBuilderLifecycleControlAtom) &&
    !get(difyBuilderTaskControlAtom) &&
    !get(difyBuilderMaterialControlAtom) &&
    !get(difyBuilderStartFixMutationAtom).isPending &&
    (get(difyBuilderSessionIdAtom) ||
      (!get(difyBuilderInteractionBusyAtom) && get(difyBuilderCanvasReadyAtom)))
  )
})

const prepareDifyBuilderSessionAtom = atom(null, (get, set) => {
  const runtime = get(difyBuilderRuntimeAtom)
  if (
    !runtime?.enabled ||
    !runtime.appId ||
    get(difyBuilderInteractionBusyAtom) ||
    !get(difyBuilderCanvasReadyAtom)
  )
    return false

  set(difyBuilderLocalErrorAtom, '')
  return true
})

const startDifyBuilderPromptAtom = atom(
  null,
  async (
    get,
    set,
    {
      model,
      text,
      attachments,
    }: { model: SessionModel; text: string; attachments?: DifyBuilderAttachmentPayload[] },
  ) => {
    const prompt = text.trim()
    const runtime = get(difyBuilderRuntimeAtom)
    const view = get(difyBuilderSessionViewAtom)
    if (
      !runtime?.enabled ||
      !runtime.appId ||
      !runtime.canEdit ||
      (!prompt && !attachments?.length) ||
      get(difyBuilderSessionBusyAtom)
    )
      return false

    runtime.setShowPanel(true)
    if (view) {
      if (view.task_status !== 'abandoned' && !canContinueConversation(view.run_status))
        return false
      if (!set(prepareDifyBuilderSessionAtom)) return false
      return runtime.session.sendMessage(prompt)
    }
    if (!set(prepareDifyBuilderSessionAtom)) return false

    const startsBuild = shouldStartBuildSession(runtime.getCanvasSnapshot())
    const localId = uuid4()
    set(difyBuilderLocalUserMessageAtom, {
      afterSequence: -1,
      localId,
      sessionId: null,
      text: prompt,
    })
    const start = startsBuild ? runtime.session.startBuild : runtime.session.startEdit
    const started = await (attachments?.length
      ? start(runtime.appId, prompt, model, attachments)
      : start(runtime.appId, prompt, model))
    if (!started) {
      set(difyBuilderLocalUserMessageAtom, (current) =>
        current?.localId === localId ? null : current,
      )
    } else if (get(difyBuilderSessionViewAtom)?.model) {
      set(difyBuilderSelectedModelAtom, null)
    }
    return started
  },
)

export const difyBuilderSendDraftAtom = atom(
  null,
  async (
    get,
    set,
    model: SessionModel | null,
    options?: { attachments: DifyBuilderAttachmentPayload[]; text?: string },
  ) => {
    const draft = get(difyBuilderDraftAtom)
    const prompt = (options?.text ?? draft).trim()
    const attachments = options?.attachments ?? []
    if (
      !model ||
      (!prompt && !attachments.length) ||
      attachments.length > 5 ||
      attachments.some((file) => !file.upload_file_id) ||
      (attachments.length ? !get(difyBuilderCanAddMaterialAtom) : !get(difyBuilderCanComposeAtom))
    )
      return false

    const view = get(difyBuilderSessionViewAtom)
    const isNewSession = !view
    const sessionId = get(difyBuilderSessionIdAtom)
    if (options?.text === undefined) set(difyBuilderDraftAtom, '')
    const runtime = get(difyBuilderRuntimeAtom)
    const started =
      attachments.length && sessionId && runtime
        ? await runtime.session.sendMessage(prompt, undefined, attachments)
        : await set(startDifyBuilderPromptAtom, {
            model,
            text: prompt,
            ...(attachments.length ? { attachments } : {}),
          })
    if (
      !started &&
      options?.text === undefined &&
      !get(difyBuilderSessionViewAtom)?.conversation_cleared &&
      !get(difyBuilderDraftAtom)
    ) {
      const currentSessionId = get(difyBuilderSessionIdAtom) ?? get(difyBuilderActiveSessionIdAtom)
      const shouldRestoreNew = isNewSession && !currentSessionId
      const shouldRestoreAttachments =
        Boolean(attachments.length) && (!sessionId || currentSessionId === sessionId)
      const retryable = get(difyBuilderRetryableMessageAtom)
      const shouldRestoreUnsavedMessage =
        !isNewSession &&
        !attachments.length &&
        Boolean(sessionId) &&
        currentSessionId === sessionId &&
        retryable?.sessionId !== sessionId
      if (shouldRestoreNew || shouldRestoreAttachments || shouldRestoreUnsavedMessage)
        set(difyBuilderDraftAtom, draft)
    }
    return started
  },
)

export const difyBuilderCanRetryFailedMessageAtom = atom((get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const view = get(difyBuilderSessionViewAtom)
  const retryable = get(difyBuilderRetryableMessageAtom)
  return Boolean(
    runtime?.enabled &&
    runtime.canEdit &&
    view &&
    retryable?.sessionId === view.session_id &&
    !get(difyBuilderInteractionBusyAtom) &&
    get(difyBuilderCanvasReadyAtom) &&
    !view.decision &&
    !view.active_interaction &&
    !view.recovery &&
    !view.app_revision?.conflicted &&
    (view.task_status === 'abandoned' || canContinueConversation(view.run_status)),
  )
})

export const difyBuilderRetryFailedMessageAtom = atom(null, async (get, set) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const retryable = get(difyBuilderRetryableMessageAtom)
  if (!runtime || !retryable || !get(difyBuilderCanRetryFailedMessageAtom)) return false
  if (!set(prepareDifyBuilderSessionAtom)) return false
  return runtime.session.sendMessage(retryable.text, retryable.turnId)
})

const startDifyBuilderFixAtom = atom(
  null,
  async (get, set, target: { failedRunId: string } | { errors: ChecklistErrorPayload[] }) => {
    const runtime = get(difyBuilderRuntimeAtom)
    if (!runtime?.appId || !get(difyBuilderCanStartFixAtom)) return false
    // The cache updates synchronously, before the mutation observer notifies the UI.
    if (get(queryClientAtom).isMutating({ mutationKey: get(difyBuilderFixMutationKeyAtom) }))
      return false

    if ('errors' in target) {
      set(difyBuilderChecklistErrorsAtom, target.errors)
      set(difyBuilderChecklistEvaluatedGenerationAtom, get(difyBuilderCanvasRefreshGenerationAtom))
    }
    runtime.setShowPanel(true)
    const appId = runtime.appId
    if (get(difyBuilderSessionIdAtom)) {
      const model = get(difyBuilderSelectedModelAtom) ?? undefined
      return get(difyBuilderStartFixMutationAtom).mutateAsync(() =>
        'failedRunId' in target
          ? runtime.session.startFix(appId, target.failedRunId, model)
          : runtime.session.startChecklistFix(appId, target.errors, model),
      )
    }
    const mutation = get(difyBuilderStartFixMutationAtom)
    // Check preparation guards before this mutation marks Builder interactions busy.
    const prepared = set(prepareDifyBuilderSessionAtom)
    return mutation.mutateAsync(async () => {
      if (!prepared) return false

      const draft = get(difyBuilderDraftAtom)
      set(difyBuilderDraftAtom, '')
      const model = get(difyBuilderSelectedModelAtom) ?? undefined
      const started = await ('failedRunId' in target
        ? runtime.session.startFix(appId, target.failedRunId, model)
        : runtime.session.startChecklistFix(appId, target.errors, model))
      if (!started && !get(difyBuilderDraftAtom)) set(difyBuilderDraftAtom, draft)
      else if (started && get(difyBuilderSessionViewAtom)?.model)
        set(difyBuilderSelectedModelAtom, null)
      return started
    })
  },
)

export const difyBuilderStartRunFixAtom = atom(null, (_get, set, failedRunId: string) =>
  failedRunId ? set(startDifyBuilderFixAtom, { failedRunId }) : Promise.resolve(false),
)

export const difyBuilderStartChecklistFixAtom = atom(
  null,
  (_get, set, errors: ChecklistErrorPayload[]) =>
    errors.length > 0 ? set(startDifyBuilderFixAtom, { errors }) : Promise.resolve(false),
)

export const difyBuilderSelectModelAtom = atom(null, async (get, set, model: SessionModel) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const view = get(difyBuilderSessionViewAtom)
  if (
    !runtime?.enabled ||
    !runtime.canEdit ||
    get(difyBuilderSessionBusyAtom) ||
    !get(difyBuilderCanvasReadyAtom) ||
    isActiveStatus(view?.run_status) ||
    view?.run_status === 'paused' ||
    !!view?.recovery ||
    !!view?.app_revision?.conflicted
  )
    return false

  set(difyBuilderSelectedModelAtom, model)
  if (isModelStatusErrorCode(get(difyBuilderSessionErrorCodeAtom))) {
    set(difyBuilderSessionErrorCodeAtom, null)
    set(difyBuilderSessionLastErrorAtom, '')
  }
  if (!view || view.run_status === 'failed') return true

  const updated = await runtime.session.updateModel(model)
  // Once updateModel settles, sessionView.model is the single source of truth; clear the optimistic choice.
  if (get(difyBuilderSelectedModelAtom) === model) set(difyBuilderSelectedModelAtom, null)
  return updated
})

export const difyBuilderSubmitActionAtom = atom(
  null,
  async (
    get,
    set,
    actionId: string,
    payload: Record<string, unknown>,
    copy: InteractionResponseCopy,
  ) => {
    const runtime = get(difyBuilderRuntimeAtom)
    const selectedActionId =
      actionId === 'confirm' && typeof payload.option_id === 'string' ? payload.option_id : actionId
    const fixDecision = isFixDecision(get(difyBuilderSessionViewAtom), selectedActionId)
    if (
      !runtime?.enabled ||
      !runtime.canEdit ||
      (!fixDecision && get(difyBuilderSessionBusyAtom)) ||
      get(difyBuilderLifecycleControlAtom) !== null ||
      get(difyBuilderTaskControlAtom) !== null ||
      (!fixDecision && (get(difyBuilderInteractionBusyAtom) || !get(difyBuilderCanvasReadyAtom)))
    )
      return false

    set(difyBuilderLocalErrorAtom, '')
    let actionPayload = payload
    if (selectedActionId === 'recheck') {
      if (!get(difyBuilderRecheckReadyAtom)) return false
      const errors = get(difyBuilderChecklistErrorsAtom)
      actionPayload = {
        ...payload,
        passed: errors.length === 0,
        remaining: errors,
      }
    }

    const view = get(difyBuilderSessionViewAtom)
    const optimisticPayload =
      view && !fixDecision
        ? createOptimisticInteractionResponse({
            actionId,
            activeInteraction: get(difyBuilderActiveInteractionAtom),
            copy,
            decision: view.decision ?? null,
            payload: actionPayload,
          })
        : null
    const localId = optimisticPayload ? uuid4() : null
    if (view && optimisticPayload && localId) {
      set(difyBuilderLocalInteractionResponseAtom, {
        afterSequence: view.conversation_last_seq,
        baseVersion: view.version,
        item: {
          at_version: view.version + 1,
          kind: 'interaction_response',
          payload: optimisticPayload,
          seq: view.conversation_last_seq + 1,
        },
        localId,
        sessionId: view.session_id,
      })
    }

    try {
      if (optimisticPayload)
        return await runtime.session.runAction(
          actionId,
          actionPayload,
          receiptSnapshotFor(optimisticPayload, copy),
        )
      return await runtime.session.runAction(actionId, actionPayload)
    } finally {
      if (localId) {
        set(difyBuilderLocalInteractionResponseAtom, (current) =>
          current?.localId === localId ? null : current,
        )
      }
    }
  },
)

export const difyBuilderLoadOlderConversationAtom = atom(null, (get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  if (!runtime?.enabled) return Promise.resolve(false)
  return runtime.session.loadOlderConversation()
})

export const difyBuilderRegisterChecklistReaderAtom = atom(
  null,
  (_get, set, reader: { read: () => ChecklistErrorPayload[] } | null) => {
    set(difyBuilderChecklistReaderAtom, reader)
  },
)

export const difyBuilderMarkChecklistEvaluatedAtom = atom(null, (get, set, generation: number) => {
  if (get(difyBuilderChecklistEvaluatedGenerationAtom) !== generation)
    set(difyBuilderChecklistEvaluatedGenerationAtom, generation)
})

const difyBuilderResetAtom = atom(null, (get, set) => {
  get(difyBuilderRuntimeAtom)?.session.reset()
  set(difyBuilderSelectedModelAtom, null)
  set(difyBuilderDraftAtom, '')
  set(difyBuilderLocalInteractionResponseAtom, null)
  set(difyBuilderLocalUserMessageAtom, null)
  set(difyBuilderRetryableMessageAtom, null)
  set(difyBuilderLocalErrorAtom, '')
  set(difyBuilderChecklistErrorsAtom, [])
  set(difyBuilderCanvasRefreshGenerationAtom, 0)
  set(difyBuilderChecklistEvaluatedGenerationAtom, -1)
})

export const difyBuilderCanClearConversationAtom = atom((get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const view = get(difyBuilderSessionViewAtom)
  return Boolean(
    runtime?.enabled &&
    runtime.canEdit &&
    get(difyBuilderHasSessionAtom) &&
    ((isUnknownFixControl(get(difyBuilderLifecycleControlAtom)) &&
      !get(difyBuilderTaskControlAtom) &&
      !get(difyBuilderMaterialControlAtom)) ||
      (!get(difyBuilderInteractionBusyAtom) &&
        (view?.task_status !== 'active' ||
          view.run_status === 'paused' ||
          view.interrupted ||
          view.recovery))),
  )
})
export const difyBuilderClearConversationAtom = atom(null, async (get, set) => {
  const runtime = get(difyBuilderRuntimeAtom)
  if (!runtime || !get(difyBuilderCanClearConversationAtom)) return false
  if (!(await runtime.session.clearConversation())) return false
  set(difyBuilderResetAtom)
  return true
})

export const difyBuilderCheckLifecycleControlAtom = atom(null, (get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  return runtime?.enabled &&
    get(difyBuilderLifecycleControlAtom)?.phase === 'unknown' &&
    !get(difyBuilderSessionBusyAtom)
    ? (runtime.session.retryLifecycleControl ?? runtime.session.refresh)()
    : Promise.resolve(false)
})

export const difyBuilderCanAbandonTaskAtom = atom((get) => {
  const runtime = get(difyBuilderRuntimeAtom)
  const view = get(difyBuilderSessionViewAtom)
  return Boolean(
    runtime?.enabled &&
    runtime.canEdit &&
    view?.task_id &&
    view.task_status !== 'completed' &&
    view.task_status !== 'abandoned' &&
    !get(difyBuilderLifecycleControlAtom) &&
    !get(difyBuilderTaskControlAtom),
  )
})
export const difyBuilderAbandonTaskAtom = atom(null, (get) =>
  get(difyBuilderCanAbandonTaskAtom)
    ? get(difyBuilderRuntimeAtom)!.session.abandonTask()
    : Promise.resolve(false),
)
