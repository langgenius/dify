'use client'

import type {
  DifyBuilderAttachmentPayload,
  DifyBuilderConversationLifecyclePayload,
  DifyBuilderFixIntentPayload,
  DifyBuilderReceiptSnapshot,
  DifyBuilderTaskControlPayload,
} from '@dify/contracts/api/console/dify-builder/types.gen'
import type { UseMutationOptions } from '@tanstack/react-query'
import type { ChecklistErrorPayload, SessionModel } from '../types'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useMemo, useRef } from 'react'
import { consoleClient, consoleQuery } from '@/service/console'

function useAbortableMutation<TInput extends object, TOutput, TError, TContext>(
  options: UseMutationOptions<TOutput, TError, TInput, TContext>,
  call: (input: TInput, options: { signal: AbortSignal }) => Promise<TOutput>,
) {
  const signalsRef = useRef<WeakMap<object, AbortSignal> | null>(null)
  const getSignals = useCallback(() => {
    signalsRef.current ??= new WeakMap()
    return signalsRef.current
  }, [])
  const mutation = useMutation({
    ...options,
    mutationFn: (input: TInput) => {
      const signals = getSignals()
      const signal = signals.get(input)
      signals.delete(input)
      return call(input, { signal: signal ?? new AbortController().signal })
    },
  })
  const { mutateAsync } = mutation
  return useCallback(
    (input: TInput, signal: AbortSignal) => {
      getSignals().set(input, signal)
      return mutateAsync(input)
    },
    [getSignals, mutateAsync],
  )
}

export function useDifyBuilderSessionMutations() {
  const mutateCreateSession = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.post(input, options),
  )
  const mutateRunAction = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.actions.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.bySessionId.actions.post(input, options),
  )
  const mutateSendMessage = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.messages.post.mutationOptions(),
    (input, options) =>
      consoleClient.difyBuilder.sessions.bySessionId.messages.post(input, options),
  )
  const mutateClearConversation = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.clear.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.bySessionId.clear.post(input, options),
  )
  const mutateAbandonTask = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.abandon.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.bySessionId.abandon.post(input, options),
  )
  const mutatePrepareFix = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.fixIntents.post.mutationOptions(),
    (input, options) =>
      consoleClient.difyBuilder.sessions.bySessionId.fixIntents.post(input, options),
  )
  const mutateStopTask = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.stop.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.bySessionId.stop.post(input, options),
  )
  const mutateResumeTask = useAbortableMutation(
    consoleQuery.difyBuilder.sessions.bySessionId.resume.post.mutationOptions(),
    (input, options) => consoleClient.difyBuilder.sessions.bySessionId.resume.post(input, options),
  )

  return useMemo(
    () => ({
      createBuildSession: (
        appId: string,
        goalText: string,
        modelConfig: SessionModel | undefined,
        signal: AbortSignal,
        attachments?: DifyBuilderAttachmentPayload[],
      ) =>
        mutateCreateSession(
          {
            body: {
              app_id: appId,
              scenario: 'build',
              goal_text: goalText,
              ...(attachments?.length ? { attachments } : {}),
              ...(modelConfig ? { model_config: modelConfig } : {}),
            },
          },
          signal,
        ),
      createEditSession: (
        appId: string,
        goalText: string,
        modelConfig: SessionModel | undefined,
        signal: AbortSignal,
        attachments?: DifyBuilderAttachmentPayload[],
      ) =>
        mutateCreateSession(
          {
            body: {
              app_id: appId,
              scenario: 'edit',
              ...(attachments?.length ? { attachments } : {}),
              goal_text: goalText,
              ...(modelConfig ? { model_config: modelConfig } : {}),
            },
          },
          signal,
        ),
      createFixSession: (
        appId: string,
        failedRunId: string,
        modelConfig: SessionModel | undefined,
        signal: AbortSignal,
      ) =>
        mutateCreateSession(
          {
            body: {
              app_id: appId,
              scenario: 'fix',
              failed_run_id: failedRunId,
              ...(modelConfig ? { model_config: modelConfig } : {}),
            },
          },
          signal,
        ),
      createChecklistFixSession: (
        appId: string,
        checklistErrors: ChecklistErrorPayload[],
        modelConfig: SessionModel | undefined,
        signal: AbortSignal,
      ) =>
        mutateCreateSession(
          {
            body: {
              app_id: appId,
              scenario: 'fix',
              checklist_errors: checklistErrors,
              ...(modelConfig ? { model_config: modelConfig } : {}),
            },
          },
          signal,
        ),
      runSessionAction: (
        sessionId: string,
        actionId: string,
        payload: Record<string, unknown>,
        baseVersion: number,
        baseAppRevision: string,
        signal: AbortSignal,
        receiptSnapshot?: DifyBuilderReceiptSnapshot,
        clientActionId?: string,
      ) =>
        mutateRunAction(
          {
            params: { session_id: sessionId },
            body: {
              action_id: actionId,
              ...(clientActionId ? { client_action_id: clientActionId } : {}),
              payload,
              base_version: baseVersion,
              base_app_revision: baseAppRevision,
              ...(receiptSnapshot ? { receipt_snapshot: receiptSnapshot } : {}),
            },
          },
          signal,
        ),
      sendSessionMessage: (
        sessionId: string,
        text: string,
        baseVersion: number,
        clientTurnId: string,
        signal: AbortSignal,
        attachments?: DifyBuilderAttachmentPayload[],
      ) =>
        mutateSendMessage(
          {
            params: { session_id: sessionId },
            body: {
              text,
              base_version: baseVersion,
              client_turn_id: clientTurnId,
              ...(attachments?.length ? { attachments } : {}),
            },
          },
          signal,
        ),
      controlSessionConversation: (
        sessionId: string,
        operation: 'clear' | 'abandon',
        body: DifyBuilderConversationLifecyclePayload,
        signal: AbortSignal,
      ) =>
        operation === 'clear'
          ? mutateClearConversation(
              { params: { session_id: sessionId }, body: { ...body, confirmed: true } },
              signal,
            )
          : mutateAbandonTask({ params: { session_id: sessionId }, body }, signal),
      prepareSessionFix: (
        sessionId: string,
        body: DifyBuilderFixIntentPayload,
        signal: AbortSignal,
      ) => mutatePrepareFix({ params: { session_id: sessionId }, body }, signal),
      controlSessionTask: (
        sessionId: string,
        operation: 'stop' | 'resume',
        body: DifyBuilderTaskControlPayload,
        signal: AbortSignal,
      ) =>
        operation === 'stop'
          ? mutateStopTask({ params: { session_id: sessionId }, body }, signal)
          : mutateResumeTask({ params: { session_id: sessionId }, body }, signal),
    }),
    [
      mutateAbandonTask,
      mutateClearConversation,
      mutateCreateSession,
      mutatePrepareFix,
      mutateResumeTask,
      mutateRunAction,
      mutateSendMessage,
      mutateStopTask,
    ],
  )
}

export type DifyBuilderSessionMutations = ReturnType<typeof useDifyBuilderSessionMutations>
