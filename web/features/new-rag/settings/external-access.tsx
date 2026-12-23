'use client'

import type { ReactNode } from 'react'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { SettingsFieldRow } from './settings-field-row'
import {
  knowledgeSettingsExternalDraftAtom,
  updateKnowledgeSettingsExternalDraftAtom,
} from './state/draft'
import { knowledgeSettingsSpaceAtom } from './state/queries'
import { knowledgeSettingsInteractionLockedAtom } from './state/workflow'

const API_ACCESS_DESCRIPTION_ID = 'knowledge-api-access-description'
const WORKFLOW_ACCESS_DESCRIPTION_ID = 'knowledge-workflow-access-description'
const PERSONAL_AGENT_DESCRIPTION_ID = 'knowledge-personal-agent-description'

function ExternalAccessRow({
  children,
  description,
  descriptionId,
  label,
}: {
  children: ReactNode
  description: string
  descriptionId: string
  label: string
}) {
  return (
    <SettingsFieldRow label={label}>
      <div className="flex min-h-7 items-center gap-2">
        {children}
        <p id={descriptionId} className="min-w-0 flex-1 system-xs-regular text-text-tertiary">
          {description}
        </p>
      </div>
    </SettingsFieldRow>
  )
}

function ExternalAccessLayout({
  apiSwitch,
  personalAgentSwitch,
  workflowSwitch,
}: {
  apiSwitch: ReactNode
  personalAgentSwitch: ReactNode
  workflowSwitch: ReactNode
}) {
  const { t } = useTranslation(['knowledgeSettings'])

  return (
    <div className="flex flex-col gap-4">
      <div className="h-px bg-divider-subtle" />
      <ExternalAccessRow
        label={t(($) => $['settings.apiAccessLabel'], { ns: 'knowledgeSettings' })}
        description={t(($) => $['settings.apiAccessDescription'], { ns: 'knowledgeSettings' })}
        descriptionId={API_ACCESS_DESCRIPTION_ID}
      >
        {apiSwitch}
      </ExternalAccessRow>
      <ExternalAccessRow
        label={t(($) => $['settings.workflowAccessLabel'], { ns: 'knowledgeSettings' })}
        description={t(($) => $['settings.workflowAccessDescription'], { ns: 'knowledgeSettings' })}
        descriptionId={WORKFLOW_ACCESS_DESCRIPTION_ID}
      >
        {workflowSwitch}
      </ExternalAccessRow>
      <ExternalAccessRow
        label={t(($) => $['settings.personalAgentLabel'], { ns: 'knowledgeSettings' })}
        description={t(($) => $['settings.personalAgentDescription'], { ns: 'knowledgeSettings' })}
        descriptionId={PERSONAL_AGENT_DESCRIPTION_ID}
      >
        {personalAgentSwitch}
      </ExternalAccessRow>
    </div>
  )
}

export function ExternalAccessSkeleton() {
  return (
    <ExternalAccessLayout
      apiSwitch={<SwitchSkeleton />}
      workflowSwitch={<SwitchSkeleton />}
      personalAgentSwitch={<SwitchSkeleton />}
    />
  )
}

export function ExternalAccessSection() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSettings'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const current = useAtomValue(knowledgeSettingsExternalDraftAtom)
  const updateDraft = useSetAtom(updateKnowledgeSettingsExternalDraftAtom)
  const interactionLocked = useAtomValue(knowledgeSettingsInteractionLockedAtom)

  if (!space || !current) return null
  const canManageAccess = space.permission_keys.includes('knowledge_space_access_config')
  const disabled = !canManageAccess || interactionLocked
  // A partially enabled API channel still exposes the space, so it reads as on and one toggle clears both.
  const apiEnabled = current.agentEnabled || current.serviceApiEnabled

  return (
    <ExternalAccessLayout
      apiSwitch={
        <Switch
          aria-label={t(($) => $.apiAgentAccess)}
          aria-describedby={API_ACCESS_DESCRIPTION_ID}
          checked={apiEnabled}
          disabled={disabled}
          onCheckedChange={(enabled) =>
            !disabled && updateDraft({ agentEnabled: enabled, serviceApiEnabled: enabled })
          }
        />
      }
      workflowSwitch={
        <Switch
          aria-label={t(($) => $.workflowAccess, { ns: 'knowledgeSettings' })}
          aria-describedby={WORKFLOW_ACCESS_DESCRIPTION_ID}
          checked={current.workflowEnabled}
          disabled={disabled}
          onCheckedChange={(workflowEnabled) => !disabled && updateDraft({ workflowEnabled })}
        />
      }
      personalAgentSwitch={
        <Switch
          aria-label={t(($) => $['settings.personalAgentLabel'], { ns: 'knowledgeSettings' })}
          aria-describedby={PERSONAL_AGENT_DESCRIPTION_ID}
          checked={current.personalAgentEnabled}
          disabled={disabled}
          onCheckedChange={(personalAgentEnabled) =>
            !disabled && updateDraft({ personalAgentEnabled })
          }
        />
      }
    />
  )
}
