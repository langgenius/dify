import type {
  ExternalAgentVerificationFailureDetailsResponse,
  ExternalAgentVerificationResponse,
  ExternalAgentVerifyPayload,
} from '@dify/contracts/api/console/external-agents/types.gen'
import type { ExternalAgentVerificationAction } from '@/features/agent-v2/external-agent/connection-analytics'
import { isDefinedError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useRef, useState } from 'react'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import {
  getHttpErrorStatus,
  getRequestErrorMessage,
  isTransientHttpError,
} from '@/service/http-error'

export type ExternalConnectionSettings = {
  endpoint: string
  authentication: ExternalAgentVerifyPayload['auth_type']
  token: string
}

export type ExternalConnectionVerificationState =
  | { status: 'unverified' | 'verifying' | 'expired' }
  | { status: 'verified'; evidence: ExternalAgentVerificationResponse }
  | {
      status: 'failed'
      details?: ExternalAgentVerificationFailureDetailsResponse
      permissionDenied: boolean
    }

export function externalAgentErrorMessage(error: unknown, fallback: string): string {
  return getRequestErrorMessage(error) ?? fallback
}

export function isUnknownExternalSaveResult(error: unknown): boolean {
  return getHttpErrorStatus(error) === undefined || isTransientHttpError(error)
}

export function useExternalConnectionIdentity() {
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const profile = useQuery(userProfileQueryOptions())
  const actorId = profile.data?.profile.id
  return { workspaceId, actorId, identityScope: `${workspaceId}:${actorId ?? ''}` }
}

/** Keeps verification evidence scoped to its actor, workspace and immutable edit base. */
export function useExternalConnectionVerification(
  onVerification: (action: ExternalAgentVerificationAction) => void,
  edit?: {
    agentId: string
    revisionId: string
    hasCredential: boolean
  },
  initialEvidence?: ExternalAgentVerificationResponse,
) {
  const { workspaceId, actorId, identityScope } = useExternalConnectionIdentity()
  const canVerify = Boolean(workspaceId && actorId)
  const scope = `${identityScope}:${edit?.agentId ?? ''}:${edit?.revisionId ?? ''}`
  const [proof, setProof] = useState<
    | {
        scope: string
        evidence: ExternalAgentVerificationResponse
      }
    | undefined
  >(() =>
    initialEvidence && Date.parse(initialEvidence.expires_at) > Date.now()
      ? { scope, evidence: initialEvidence }
      : undefined,
  )
  const [expiredScope, setExpiredScope] = useState<string | undefined>(() =>
    initialEvidence && Date.parse(initialEvidence.expires_at) <= Date.now() ? scope : undefined,
  )
  const [failureScope, setFailureScope] = useState<string>()
  const epochRef = useRef(0)
  const verificationScopeRef = useRef(scope)
  const verification = useMutation(
    consoleQuery.externalAgents.verify.post.mutationOptions({
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const evidence = proof?.scope === scope ? proof.evidence : undefined
  const expired = expiredScope === scope
  const { reset: resetVerification } = verification

  useEffect(() => {
    if (verificationScopeRef.current === scope) return
    verificationScopeRef.current = scope
    epochRef.current += 1
    resetVerification()
  }, [scope, resetVerification])

  useEffect(() => {
    if (!evidence) return
    const timeout = setTimeout(
      () => {
        setProof(undefined)
        setExpiredScope(scope)
      },
      Math.max(0, Date.parse(evidence.expires_at) - Date.now()),
    )
    return () => clearTimeout(timeout)
  }, [evidence, scope])

  const invalidate = () => {
    epochRef.current += 1
    setProof(undefined)
    setExpiredScope(undefined)
    setFailureScope(undefined)
    resetVerification()
  }
  const verify = (
    settings: ExternalConnectionSettings,
    onVerified: (result: ExternalAgentVerificationResponse) => void,
    onConflict?: () => void,
  ) => {
    if (verification.isPending || !canVerify) return
    const requestEpoch = ++epochRef.current
    setProof(undefined)
    setExpiredScope(undefined)
    setFailureScope(undefined)
    const body: ExternalAgentVerifyPayload = {
      endpoint: settings.endpoint.trim(),
      auth_type: settings.authentication,
      credential_action:
        settings.authentication === 'none'
          ? 'remove'
          : !settings.token && edit?.hasCredential
            ? 'keep'
            : 'replace',
      ...(settings.authentication === 'bearer' && settings.token
        ? { credential: settings.token }
        : {}),
      ...(edit ? { agent_id: edit.agentId, expected_connection_revision_id: edit.revisionId } : {}),
    }
    verification.mutate(
      { body },
      {
        onSuccess: (result) => {
          if (requestEpoch !== epochRef.current) return
          if (Date.parse(result.expires_at) <= Date.now()) {
            setExpiredScope(scope)
            onVerification('verify_failed')
            return
          }
          setProof({ scope, evidence: result })
          onVerification('verify_succeeded')
          onVerified(result)
        },
        onError: (error) => {
          if (requestEpoch !== epochRef.current) return
          onVerification('verify_failed')
          const status = getHttpErrorStatus(error)
          if (status === 409 && onConflict) onConflict()
          else setFailureScope(scope)
        },
      },
    )
  }
  const state: ExternalConnectionVerificationState = verification.isPending
    ? { status: 'verifying' }
    : evidence
      ? { status: 'verified', evidence }
      : expired
        ? { status: 'expired' }
        : failureScope === scope && verification.error
          ? {
              status: 'failed',
              permissionDenied: [401, 403].includes(getHttpErrorStatus(verification.error) ?? 0),
              details:
                isDefinedError(verification.error) &&
                verification.error.code === 'verification_failed'
                  ? verification.error.data.details
                  : undefined,
            }
          : { status: 'unverified' }
  return {
    evidence,
    state,
    verify,
    invalidate,
    scope,
    identityScope,
    canVerify,
    pending: verification.isPending,
  }
}
