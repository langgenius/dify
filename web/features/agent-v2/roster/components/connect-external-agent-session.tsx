import type {
  ExternalAgentCreatePayload,
  ExternalAgentVerificationResponse,
} from '@dify/contracts/api/console/external-agents/types.gen'
import type { RefObject } from 'react'
import type { ExternalAgentConnectionDetails } from './external-agent-details-form'
import type { ExternalConnectionSettings } from './external-connection-verification'
import type { ExternalAgentVerificationAction } from '@/features/agent-v2/external-agent/connection-analytics'
import {
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { stringValue } from '@/features/agent-v2/external-agent/model'
import { getHttpErrorStatus, getRequestErrorMessage } from '@/service/http-error'
import { ExternalAgentDetailsForm } from './external-agent-details-form'
import { ExternalConnectionForm } from './external-connection-form'
import {
  externalAgentErrorMessage,
  useExternalConnectionVerification,
} from './external-connection-verification'

const emptySettings: ExternalConnectionSettings = {
  endpoint: '',
  authentication: 'none',
  token: '',
}
const emptyDetails: ExternalAgentConnectionDetails = { name: '', role: '', description: '' }

export type CreateRecovery = {
  body: ExternalAgentCreatePayload & { metadata: ExternalAgentConnectionDetails }
  settings: ExternalConnectionSettings
  review: ExternalAgentVerificationResponse
}

export default function ConnectExternalAgentSession({
  endpointRef,
  sessionRef,
  executionEnabled,
  saving,
  recovery,
  onSave,
  onVerification,
  onDiscard,
}: {
  endpointRef: RefObject<HTMLInputElement | null>
  sessionRef: RefObject<{ pending: boolean } | null>
  executionEnabled: boolean
  saving: boolean
  recovery: CreateRecovery | undefined
  onSave: (attempt: CreateRecovery, onRejected: (failure: unknown) => void) => void
  onVerification: (action: ExternalAgentVerificationAction) => void
  onDiscard: () => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const [step, setStep] = useState<'connection' | 'details'>(recovery ? 'details' : 'connection')
  const [settings, setSettings] = useState(recovery?.settings ?? emptySettings)
  const [details, setDetails] = useState(recovery?.body.metadata ?? emptyDetails)
  const [review, setReview] = useState(recovery?.review)
  const [error, setError] = useState<string>()
  const verification = useExternalConnectionVerification(
    onVerification,
    undefined,
    recovery?.review,
  )
  const saveUnknown = Boolean(recovery)
  const pending = verification.pending || saving
  useImperativeHandle(sessionRef, () => ({ pending: verification.pending }), [verification.pending])

  function save(fields: ExternalAgentConnectionDetails) {
    if (saving) return
    let attempt = recovery
    if (!attempt) {
      const evidence = verification.evidence
      if (!executionEnabled || !evidence || Date.parse(evidence.expires_at) <= Date.now()) {
        setError(t(($) => $['external.connection.proofExpired']))
        verification.invalidate()
        return
      }
      attempt = {
        body: {
          verification_id: evidence.verification_id,
          metadata: { name: fields.name, role: fields.role, description: fields.description },
          idempotency_key: uuid4(),
        },
        review: evidence,
        settings,
      }
    }
    setError(undefined)
    onSave(attempt, (failure) => {
      setError(
        externalAgentErrorMessage(
          failure,
          t(($) => $['external.api.saveFailed']),
        ),
      )
      // This endpoint uses the same 400 code for expired evidence and invalid metadata.
      if (
        getHttpErrorStatus(failure) === 400 &&
        getRequestErrorMessage(failure) ===
          'Connection verification is absent, expired or already used.'
      )
        verification.invalidate()
    })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['external.connect'])}</DialogTitle>
        <DialogDescription>{t(($) => $['external.connection.description'])}</DialogDescription>
        <DialogHeaderCloseButton
          disabled={pending}
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        />
      </DialogHeader>
      {step === 'details' && review ? (
        <ExternalAgentDetailsForm
          verification={review}
          initialDetails={details}
          pending={saving}
          locked={saving || saveUnknown}
          canSave={saveUnknown || Boolean(executionEnabled && verification.evidence && !saving)}
          error={
            (saveUnknown ? t(($) => $['external.api.saveUnknown']) : error) ??
            (verification.state.status === 'expired'
              ? t(($) => $['external.connection.proofExpired'])
              : undefined)
          }
          onBack={(fields) => {
            setDetails(fields)
            setStep('connection')
          }}
          onDiscard={
            saveUnknown
              ? () => {
                  verification.invalidate()
                  setReview(undefined)
                  setError(undefined)
                  setStep('connection')
                  onDiscard()
                }
              : undefined
          }
          onSave={save}
        />
      ) : (
        <ExternalConnectionForm
          endpointRef={endpointRef}
          initialSettings={settings}
          verification={verification.state}
          executionEnabled={executionEnabled}
          verificationReady={verification.canVerify}
          onVerify={(values) => {
            setSettings({ ...values, token: '' })
            setError(undefined)
            verification.verify(values, (result) => {
              setReview(result)
              setDetails({
                name: stringValue(result.card.name),
                role: '',
                description: stringValue(result.card.description),
              })
              setStep('details')
            })
          }}
          onContinue={() => setStep('details')}
          onInvalidate={verification.invalidate}
        />
      )}
    </>
  )
}
