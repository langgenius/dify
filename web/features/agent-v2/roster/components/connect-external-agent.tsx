import type {
  DialogActions,
  DialogContentProps,
  DialogProps,
  DialogTriggerProps,
} from '@langgenius/dify-ui/dialog'
import type { CreateRecovery } from './connect-external-agent-session'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { useExternalAgentConnectionAnalytics } from '@/features/agent-v2/external-agent/connection-analytics'
import { getExternalAgentOverviewPath } from '@/features/agent-v2/external-agent/routes'
import { consoleQuery } from '@/service/console'
import {
  isUnknownExternalSaveResult,
  useExternalConnectionIdentity,
} from './external-connection-verification'

const ConnectExternalAgentSession = lazy(() => import('./connect-external-agent-session'))

export function ConnectExternalAgentTrigger({
  handle,
  id,
  disabled,
}: Required<Pick<DialogTriggerProps, 'handle'>> & Pick<DialogTriggerProps, 'id' | 'disabled'>) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <DialogTrigger
      handle={handle}
      id={id}
      render={<Button variant="primary" disabled={disabled} />}
    >
      <span aria-hidden className="i-ri-add-line size-4" />
      {t(($) => $['external.connect'])}
    </DialogTrigger>
  )
}

type ConnectExternalAgentProps = Required<Pick<DialogProps, 'handle'>>

export function ConnectExternalAgent({ handle }: ConnectExternalAgentProps) {
  const navigate = useNavigate()
  return (
    <ConnectExternalAgentDialog
      handle={handle}
      onConnected={(agentId) => void navigate(getExternalAgentOverviewPath(agentId))}
    />
  )
}

type ConnectExternalAgentDialogProps = ConnectExternalAgentProps & {
  finalFocus?: DialogContentProps['finalFocus']
  onConnected: (agentId: string) => void
}

export function ConnectExternalAgentDialog(props: ConnectExternalAgentDialogProps) {
  const { identityScope } = useExternalConnectionIdentity()
  return <ConnectExternalAgentModal key={identityScope} {...props} />
}

function ConnectExternalAgentModal({
  handle,
  finalFocus,
  onConnected,
}: ConnectExternalAgentDialogProps) {
  const analytics = useExternalAgentConnectionAnalytics('create')
  const dialogActionsRef = useRef<DialogActions>(null)
  const endpointRef = useRef<HTMLInputElement>(null)
  const sessionRef = useRef<{ pending: boolean }>(null)
  const [recovery, setRecovery] = useState<CreateRecovery>()
  const capabilities = useQuery(consoleQuery.externalAgents.capabilities.get.queryOptions())
  const executionEnabled = capabilities.data?.enabled === true
  const create = useMutation(
    consoleQuery.externalAgents.post.mutationOptions({ meta: { errorToast: false }, retry: false }),
  )

  function save(attempt: CreateRecovery, onRejected: (failure: unknown) => void) {
    if (create.isPending) return
    create.mutate(
      { body: attempt.body },
      {
        onSuccess: (operation) => {
          analytics.trackSaved(operation.resource_id)
          dialogActionsRef.current?.close()
          setRecovery(undefined)
          onConnected(operation.resource_id)
        },
        onError: (failure) => {
          if (isUnknownExternalSaveResult(failure)) {
            setRecovery(attempt)
          } else {
            setRecovery(undefined)
            onRejected(failure)
          }
        },
      },
    )
  }

  return (
    <Dialog
      handle={handle}
      disablePointerDismissal
      actionsRef={dialogActionsRef}
      onOpenChange={(open, details) => {
        if (
          !open &&
          (create.isPending || sessionRef.current?.pending) &&
          details.reason !== 'imperative-action'
        ) {
          details.cancel()
          return
        }
        analytics.trackOpenChange(open, Boolean(recovery))
      }}
      onOpenChangeComplete={(open) => {
        if (!open) create.reset()
      }}
    >
      <Suspense fallback={null}>
        <DialogContent className="w-150" initialFocus={endpointRef} finalFocus={finalFocus}>
          <ConnectExternalAgentSession
            endpointRef={endpointRef}
            sessionRef={sessionRef}
            executionEnabled={executionEnabled}
            saving={create.isPending}
            recovery={recovery}
            onSave={save}
            onVerification={analytics.trackVerification}
            onDiscard={() => {
              create.reset()
              setRecovery(undefined)
            }}
          />
        </DialogContent>
      </Suspense>
    </Dialog>
  )
}
