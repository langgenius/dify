'use client'

import type { DifyBuilderAttachmentPayload } from '@dify/contracts/api/console/dify-builder/types.gen'
import type { SessionControllerContext } from './controller-types'
import { useSetAtom, useStore } from 'jotai'
import { useCallback } from 'react'
import { v4 as uuid4 } from 'uuid'
import {
  requestErrorCode,
  requestErrorMessage,
  requestErrorStatus,
  UNEXPECTED_EOF_ERROR,
} from './errors'
import {
  difyBuilderActiveCommandAtom,
  difyBuilderActiveSessionIdAtom,
  difyBuilderLifecycleControlAtom,
  difyBuilderMaterialControlAtom,
  difyBuilderSessionErrorCodeAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
  difyBuilderTaskControlAtom,
} from './state'

export function useDifyBuilderMaterialControl({
  onAttachmentsAccepted,
  materialAbortRef,
  getTraceBuffer,
  mutations,
  applySessionView,
  waitForSession,
  refresh,
}: Pick<
  SessionControllerContext,
  | 'onAttachmentsAccepted'
  | 'materialAbortRef'
  | 'getTraceBuffer'
  | 'mutations'
  | 'applySessionView'
  | 'waitForSession'
> & {
  refresh?: () => Promise<boolean>
}) {
  const store = useStore()

  const setLastError = useSetAtom(difyBuilderSessionLastErrorAtom)

  const submitMaterial = useCallback(
    async ({
      sessionId,
      version,
      clientTurnId,
      text,
      attachments,
    }: {
      sessionId: string
      version: number
      clientTurnId: string
      text: string
      attachments: DifyBuilderAttachmentPayload[]
    }) => {
      const controller = new AbortController()
      materialAbortRef.current = controller
      const material = {
        phase: 'pending' as const,
        clientTurnId,
        baseVersion: version,
        text,
        attachments,
      }
      store.set(difyBuilderMaterialControlAtom, material)
      setLastError('')
      store.set(difyBuilderSessionErrorCodeAtom, null)
      getTraceBuffer().append({
        dir: 'out',
        kind: 'material_message',
        payload: {
          text,
          attachments,
          base_version: version,
          client_turn_id: clientTurnId,
        },
      })
      try {
        await waitForSession(sessionId, controller.signal)
        const receipt = await mutations.sendSessionMessage(
          sessionId,
          text,
          version,
          clientTurnId,
          controller.signal,
          attachments,
        )
        if (controller.signal.aborted || store.get(difyBuilderActiveSessionIdAtom) !== sessionId)
          return false
        getTraceBuffer().append({ dir: 'in', kind: 'command_ack', payload: receipt })
        if (receipt.session) applySessionView(receipt.session)
        const admitted = store
          .get(difyBuilderSessionViewAtom)
          ?.attachments?.some((receipt) => receipt.client_turn_id === clientTurnId)
        if (!admitted) throw new Error(UNEXPECTED_EOF_ERROR)
        store.set(difyBuilderMaterialControlAtom, null)
        onAttachmentsAccepted?.(attachments, text)
        return true
      } catch (error) {
        if (controller.signal.aborted) return false
        const status = requestErrorStatus(error)
        const code = await requestErrorCode(error)
        if (controller.signal.aborted) return false
        store.set(difyBuilderSessionErrorCodeAtom, code)
        setLastError(await requestErrorMessage(error))
        store.set(
          difyBuilderMaterialControlAtom,
          status && status >= 400 && status < 500 ? null : { ...material, phase: 'unknown' },
        )
        return false
      } finally {
        if (materialAbortRef.current === controller) materialAbortRef.current = null
      }
    },
    [
      applySessionView,
      waitForSession,
      onAttachmentsAccepted,
      setLastError,
      store,
      materialAbortRef,
      getTraceBuffer,
      mutations,
    ],
  )

  const sendMaterial = useCallback(
    async (text: string, attachments: DifyBuilderAttachmentPayload[]) => {
      const view = store.get(difyBuilderSessionViewAtom)
      const command = store.get(difyBuilderActiveCommandAtom)
      const sessionId = view?.session_id ?? store.get(difyBuilderActiveSessionIdAtom)
      const version = view?.version ?? command?.version
      if (
        !sessionId ||
        !version ||
        attachments.length > 5 ||
        (!text.trim() && !attachments.length) ||
        view?.conversation_cleared ||
        store.get(difyBuilderMaterialControlAtom) ||
        store.get(difyBuilderLifecycleControlAtom) ||
        store.get(difyBuilderTaskControlAtom)
      )
        return false
      return await submitMaterial({
        sessionId,
        version,
        clientTurnId: uuid4(),
        text,
        attachments,
      })
    },
    [store, submitMaterial],
  )

  const retryMaterial = useCallback(async () => {
    const material = store.get(difyBuilderMaterialControlAtom)
    if (!material || material.phase !== 'unknown') return false
    if (refresh) await refresh()
    const remaining = store.get(difyBuilderMaterialControlAtom)
    if (!remaining || remaining.phase !== 'unknown') return true
    const view = store.get(difyBuilderSessionViewAtom)
    const sessionId = view?.session_id ?? store.get(difyBuilderActiveSessionIdAtom)
    if (!sessionId || view?.conversation_cleared) {
      store.set(difyBuilderMaterialControlAtom, null)
      return false
    }
    return await submitMaterial({
      sessionId,
      version: remaining.baseVersion,
      clientTurnId: remaining.clientTurnId,
      text: remaining.text,
      attachments: remaining.attachments,
    })
  }, [refresh, store, submitMaterial])

  return { sendMaterial, retryMaterial }
}
