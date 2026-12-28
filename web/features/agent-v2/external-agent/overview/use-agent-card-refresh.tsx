import type {
  ExternalAgentConnectionPayload,
  ExternalAgentVerificationResponse,
} from '@dify/contracts/api/console/external-agents/types.gen'
import type { ExternalAgentOverview } from '../model'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { isDefinedError } from '@orpc/client'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { externalConnectionFailure } from '../../roster/components/external-connection-errors'
import {
  externalAgentErrorMessage,
  isUnknownExternalSaveResult,
} from '../../roster/components/external-connection-verification'
import { useExternalConnectionWarningLabels } from './connection-warning-labels'

type ExternalAgentCardConnection = Pick<
  ExternalAgentOverview,
  'authentication' | 'connectionRevisionId' | 'endpoint' | 'hasCredential'
>

export type AgentCardRefreshAttempt = {
  body: ExternalAgentConnectionPayload
  review: ExternalAgentVerificationResponse
}

export function useExternalAgentCardRefresh(agentId: string) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const warningLabels = useExternalConnectionWarningLabels()
  const describeError = useRequestErrorDescriber()
  const queryClient = useQueryClient()
  const [dialog] = useState(() => createDialogHandle<AgentCardRefreshAttempt>())
  const retryAttemptRef = useRef<AgentCardRefreshAttempt>(undefined)
  const verify = useMutation(
    consoleQuery.externalAgents.verify.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const saveConnection = useMutation(
    consoleQuery.externalAgents.byAgentId.connection.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const pending = verify.isPending || saveConnection.isPending
  const params = { agent_id: agentId }
  const failureTitle = t(($) => $['external.cardRefresh.failed'])

  function reportFailure(error: unknown) {
    const reason = describeError(error, externalAgentErrorMessage(error, failureTitle))
    toast.error(reason)
  }

  function save(attempt: AgentCardRefreshAttempt) {
    if (saveConnection.isPending) return
    saveConnection.mutate(
      { params, body: attempt.body },
      {
        onSuccess: ({ result }) => {
          retryAttemptRef.current = undefined
          dialog.close()
          if (result.changed === true) {
            const { business, technical } = attempt.review.warnings
            const reasons = [...business, ...technical].flatMap((warning) => {
              const label = warningLabels[warning]
              return label
                ? [
                    <span key={warning} className="block">
                      {label}
                    </span>,
                  ]
                : []
            })
            toast.success(
              t(($) => $['external.cardRefresh.updated']),
              {
                description: reasons.length ? reasons : undefined,
              },
            )
          } else {
            toast.info(t(($) => $['external.cardRefresh.upToDate']))
          }
        },
        onError: (error) => {
          if (isUnknownExternalSaveResult(error)) {
            // The dialog holds its own attempt. Only automatic saves can be retried from the button.
            retryAttemptRef.current = attempt.review.warnings.technical.length ? undefined : attempt
          } else {
            retryAttemptRef.current = undefined
            dialog.close()
          }
          reportFailure(error)
        },
      },
    )
  }

  function check(connection: ExternalAgentCardConnection) {
    if (pending) return
    if (retryAttemptRef.current) {
      save(retryAttemptRef.current)
      return
    }
    verify.mutate(
      {
        body: {
          agent_id: agentId,
          auth_type: connection.authentication,
          credential_action: connection.authentication === 'bearer' ? 'keep' : 'remove',
          endpoint: connection.endpoint,
          expected_connection_revision_id: connection.connectionRevisionId,
        },
      },
      {
        onSuccess: (review) => {
          const attempt = {
            review,
            body: {
              expected_revision_id: connection.connectionRevisionId,
              idempotency_key: uuid4(),
              verification_id: review.verification_id,
            },
          }
          if (review.warnings.technical.length > 0) dialog.openWithPayload(attempt)
          else save(attempt)
        },
        onError: (error) => {
          if (getHttpErrorStatus(error) === 409) {
            void invalidateQueryKeys(queryClient, [
              consoleQuery.externalAgents.byAgentId.get.queryKey({ input: { params } }),
            ])
          }
          if (isDefinedError(error) && error.code === 'verification_failed') {
            const failure = externalConnectionFailure(
              { status: 'failed', permissionDenied: false, details: error.data.details },
              {
                endpoint: connection.endpoint,
                authentication: connection.authentication,
                token: '',
              },
              connection.hasCredential,
              t,
            )
            const details = failure?.details
            toast.error(failure?.message ?? failureTitle, {
              description: details?.length
                ? details.map((detail) => (
                    <span key={detail} className="block">
                      {detail}
                    </span>
                  ))
                : undefined,
            })
          } else {
            reportFailure(error)
          }
        },
      },
    )
  }

  return { check, dialog, pending, save }
}
