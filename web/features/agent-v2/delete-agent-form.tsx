'use client'

import type { AgentAppPartial } from '@dify/contracts/api/console/agent/types.gen'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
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
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { getAgentACLCapabilities } from './acl'
import { referencingApps } from './agent-references'

export function DeleteAgentForm({
  agent,
  isPending,
  error,
  onSubmit,
}: {
  agent: Pick<
    AgentAppPartial,
    'id' | 'name' | 'permission_keys' | 'published_references' | 'agent_app_references'
  >
  isPending: boolean
  error?: string
  onSubmit: () => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  // Keep the name the user is asked to type stable while a list refresh lands mid-dialog.
  const [name] = useState(agent.name)
  const { canPreview } = getAgentACLCapabilities(agent.permission_keys)
  const [confirmation, setConfirmation] = useState('')
  const impact = useQuery(
    consoleQuery.agent.byAgentId.referencingWorkflows.get.queryOptions({
      input: canPreview ? { params: { agent_id: agent.id } } : skipToken,
      retry: false,
      refetchOnMount: 'always',
      meta: { errorToast: false },
    }),
  )
  // Delete is an independent grant. Without Preview, use only the roster snapshot.
  const references = referencingApps(
    agent.id,
    canPreview ? impact.data?.data : agent.published_references,
    canPreview ? impact.data?.agent_app_references : agent.agent_app_references,
  )
  const canDelete =
    confirmation === name && (!canPreview || (impact.isSuccess && !impact.isFetching)) && !isPending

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
        {canPreview && impact.isError ? (
          <Alert type="error">
            <AlertTitle>{t(($) => $['external.deleteDialog.impactLoadFailed'])}</AlertTitle>
            <AlertActions>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                loading={impact.isFetching}
                onClick={() => void impact.refetch()}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </AlertActions>
          </Alert>
        ) : canPreview && impact.isPending ? (
          <LoadingPlaceholder className="h-12" />
        ) : (
          (canPreview || references.length > 0) && (
            <div className="mb-3 system-sm-regular text-text-secondary">
              {t(($) => $['external.connection.affectedApps'], { count: references.length })}
              {references.some((app) => 'agent_id' in app) && (
                <p className="mt-1">{t(($) => $['roster.references.agentImpact'])}</p>
              )}
              {references.length > 0 && (
                <p className="mt-1 wrap-anywhere text-text-tertiary">
                  {references.map((app) => app.app_name).join(', ')}
                </p>
              )}
            </div>
          )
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
        <AlertDialogConfirmButton type="submit" loading={isPending} disabled={!canDelete}>
          {t(($) => $['operation.confirm'], { ns: 'common' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
