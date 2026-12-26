import type {
  AgentAppPartial,
  AgentAppPublishedReferenceResponse,
  AgentAppReferenceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { RefObject } from 'react'
import type { AffectedApp } from './affected-apps'
import {
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { AffectedApps } from './affected-apps'
import { referencingApps } from './agent-references'
import { useAgentACLCapabilities } from './permissions'

function toAffectedApp(
  reference: AgentAppPublishedReferenceResponse | AgentAppReferenceResponse,
): AffectedApp {
  return {
    id: reference.app_id,
    name: reference.app_name,
    icon: {
      icon_type: reference.app_icon_type ?? null,
      icon: reference.app_icon ?? null,
      icon_url: reference.app_icon,
      icon_background: reference.app_icon_background ?? null,
    },
    agentId: 'agent_id' in reference ? reference.agent_id : null,
  }
}

export function DeleteAgentForm({
  agent,
  inputRef,
  isPending,
  error,
  onSubmit,
}: {
  agent: Pick<
    AgentAppPartial,
    'id' | 'name' | 'permission_keys' | 'published_references' | 'agent_app_references'
  >
  inputRef: RefObject<HTMLInputElement | null>
  isPending: boolean
  error?: string
  onSubmit: () => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  // Keep the name the user is asked to type stable while a list refresh lands mid-dialog.
  const [name] = useState(agent.name)
  const { canPreview } = useAgentACLCapabilities(agent.permission_keys)
  const [confirmation, setConfirmation] = useState('')
  const impact = useQuery(
    consoleQuery.agent.byAgentId.referencingWorkflows.get.queryOptions({
      input: canPreview ? { params: { agent_id: agent.id } } : skipToken,
      retry: false,
      refetchOnMount: 'always',
      meta: { errorToast: false },
    }),
  )
  // The roster snapshot shows at once. Delete is an independent grant, so without Preview it is all there is.
  const latest = canPreview ? impact.data : undefined
  const references = referencingApps(
    agent.id,
    latest ? latest.data : agent.published_references,
    latest ? latest.agent_app_references : agent.agent_app_references,
  )
  const hasReferences = Boolean(latest ?? agent.published_references ?? agent.agent_app_references)
  const isConfirmed = confirmation === name
  const isChecking = canPreview && impact.isFetching
  const canDelete = isConfirmed && (!canPreview || impact.isSuccess) && !isChecking && !isPending

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (canDelete) onSubmit()
      }}
    >
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['roster.deleteDialog.title'], { ns: 'agentRoster', name })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['roster.deleteDialog.description'], { ns: 'agentRoster', name })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogBody>
        {(canPreview || references.length > 0) && (
          <AffectedApps
            className="mb-4"
            apps={hasReferences ? references.map(toAffectedApp) : undefined}
            title={(count) => t(($) => $['roster.deleteDialog.affectedApps'], { count })}
            isError={canPreview && impact.isError}
            isRetrying={impact.isFetching}
            onRetry={() => void impact.refetch()}
          />
        )}
        <Field name="confirm-agent-name">
          <FieldLabel>
            <Trans
              i18nKey={($) => $['roster.deleteDialog.inputLabel']}
              ns="agentRoster"
              values={{ name }}
              components={{
                name: <span className="system-sm-semibold text-text-primary" translate="no" />,
              }}
            />
          </FieldLabel>
          <InputGroup>
            <InputGroupInput
              ref={inputRef}
              autoComplete="off"
              spellCheck={false}
              value={confirmation}
              onValueChange={setConfirmation}
              readOnly={isPending}
              placeholder={t(($) => $['roster.deleteDialog.inputPlaceholder'], {
                ns: 'agentRoster',
              })}
            />
            <InputGroupAddon align="inline-end">
              <Button
                type="button"
                variant="tertiary"
                size="sm"
                disabled={isPending}
                onClick={() => setConfirmation(name)}
              >
                {t(($) => $['operation.fill'], { ns: 'common' })}
              </Button>
            </InputGroupAddon>
          </InputGroup>
        </Field>
        {error && (
          <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
            {error}
          </p>
        )}
      </AlertDialogBody>
      <AlertDialogFooter>
        <AlertDialogCancelButton type="button" disabled={isPending}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton
          type="submit"
          loading={isPending || (isConfirmed && isChecking)}
          disabled={!canDelete}
        >
          {t(($) => $['operation.delete'], { ns: 'common' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
