'use client'

import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'
import { consoleQuery } from '@/service/console'
import { KnowledgeSpaceIcon } from '../components/knowledge-space-icon'
import { KNOWLEDGE_DESCRIPTION_MAX_LENGTH, KNOWLEDGE_NAME_MAX_LENGTH } from '../constants'
import { KnowledgeSettingsMembers } from './members'
import { SettingsFieldRow } from './settings-field-row'
import {
  knowledgeSettingsBasicDraftAtom,
  knowledgeSettingsValidationAtom,
  updateKnowledgeSettingsBasicDraftAtom,
} from './state/draft'
import { knowledgeSettingsSpaceAtom } from './state/queries'
import { knowledgeSettingsInteractionLockedAtom } from './state/workflow'

function BasicInformationLayout({
  description,
  nameAndIcon,
  permissions,
}: {
  description: ReactNode
  nameAndIcon: ReactNode
  permissions: ReactNode
}) {
  const { t } = useTranslation(['knowledgeSettings'])
  const { t: tSettings } = useTranslation(['datasetSettings'])

  return (
    <section className="flex flex-col gap-4 overflow-hidden pt-2">
      <h2 className="flex h-8 items-center system-sm-semibold text-text-secondary">
        {t(($) => $['settings.basicInfo'], { ns: 'knowledgeSettings' })}
      </h2>
      <SettingsFieldRow label={tSettings(($) => $['form.nameAndIcon'])}>
        <div className="flex items-start gap-2">{nameAndIcon}</div>
      </SettingsFieldRow>
      <SettingsFieldRow label={tSettings(($) => $['form.desc'])}>{description}</SettingsFieldRow>
      <SettingsFieldRow label={tSettings(($) => $['form.permissions'])}>
        {permissions}
      </SettingsFieldRow>
    </section>
  )
}

export function BasicInformationSkeleton() {
  return (
    <BasicInformationLayout
      nameAndIcon={
        <>
          <Skeleton className="size-8 rounded-lg" />
          <Skeleton className="h-8 min-w-0 flex-1 rounded-lg" />
        </>
      }
      description={<Skeleton className="h-20 rounded-lg" />}
      permissions={<Skeleton className="h-8 rounded-lg" />}
    />
  )
}

export function BasicInformationSection() {
  const { t } = useTranslation(['knowledgeSettings'])
  const { t: tCommon } = useTranslation(['common'])
  const { t: tSettings } = useTranslation(['datasetSettings'])
  const { t: tWorkflow } = useTranslation(['workflow'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const current = useAtomValue(knowledgeSettingsBasicDraftAtom)
  const updateDraft = useSetAtom(updateKnowledgeSettingsBasicDraftAtom)
  const interactionLocked = useAtomValue(knowledgeSettingsInteractionLockedAtom)
  const { nameInvalid, descriptionInvalid, membersInvalid } = useAtomValue(
    knowledgeSettingsValidationAtom,
  )
  const membersQuery = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const [nameTouched, setNameTouched] = useState(false)

  if (!space || !current) return null
  if (membersQuery.isPending)
    return (
      <>
        <span className="sr-only" role="status">
          {tCommon(($) => $.loading)}
        </span>
        <BasicInformationSkeleton />
      </>
    )
  if (membersQuery.isError && !membersQuery.data) {
    return (
      <div
        className="flex items-center gap-3 rounded-xl border border-components-panel-border bg-background-section p-4"
        role="alert"
      >
        <span aria-hidden className="i-ri-error-warning-line size-5 text-text-destructive" />
        <p className="min-w-0 flex-1 system-sm-regular text-text-secondary">
          {tCommon(($) => $['api.actionFailed'])}
        </p>
        <Button type="button" onClick={() => void membersQuery.refetch()}>
          {tCommon(($) => $['operation.retry'])}
        </Button>
      </div>
    )
  }

  const canEdit = space.permission_keys.includes('knowledge_space_edit')
  const canManageAccess = space.permission_keys.includes('knowledge_space_access_config')
  const fieldsDisabled = !canEdit || interactionLocked
  const updateEditableDraft = (patch: Parameters<typeof updateDraft>[0]) => {
    if (!fieldsDisabled) updateDraft(patch)
  }

  return (
    <BasicInformationLayout
      nameAndIcon={
        <>
          <IconPicker
            value={{ type: 'emoji', background: current.iconBackground, icon: current.icon }}
            onValueChange={(selection) => {
              if (selection.type !== 'emoji' || fieldsDisabled) return
              updateDraft({
                icon: selection.icon,
                iconBackground: selection.background,
              })
            }}
          >
            <IconPickerTrigger
              aria-label={tSettings(($) => $['form.nameAndIcon'])}
              disabled={fieldsDisabled}
              className="shrink-0 rounded-lg outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed"
            >
              <KnowledgeSpaceIcon
                background={current.iconBackground}
                icon={current.icon}
                size="small"
              />
            </IconPickerTrigger>
            <IconPickerContent enableImageUpload={false} />
          </IconPicker>
          <div className="min-w-0 flex-1">
            <Field
              name="knowledge-name"
              invalid={nameTouched && nameInvalid}
              disabled={fieldsDisabled}
              className="gap-0"
            >
              <Input
                aria-label={tSettings(($) => $['form.name'])}
                autoComplete="off"
                value={current.name}
                maxLength={KNOWLEDGE_NAME_MAX_LENGTH}
                onBlur={() => setNameTouched(true)}
                onChange={(event) =>
                  updateEditableDraft({
                    name: event.target.value.slice(0, KNOWLEDGE_NAME_MAX_LENGTH),
                  })
                }
              />
              {nameTouched && nameInvalid && (
                <FieldError match className="mt-1">
                  {t(($) => $['settings.nameRequired'], { ns: 'knowledgeSettings' })}
                </FieldError>
              )}
            </Field>
            {current.name.length >= KNOWLEDGE_NAME_MAX_LENGTH * 0.9 && (
              <p className="mt-1 text-end system-xs-medium text-text-warning-secondary">
                {current.name.length} / {KNOWLEDGE_NAME_MAX_LENGTH}
              </p>
            )}
          </div>
        </>
      }
      description={
        <Field
          name="knowledge-description"
          invalid={descriptionInvalid}
          disabled={fieldsDisabled}
          className="gap-0"
        >
          <Textarea
            aria-label={tSettings(($) => $['form.desc'])}
            autoComplete="off"
            value={current.description}
            placeholder={t(($) => $['settings.descriptionPlaceholder'], {
              ns: 'knowledgeSettings',
            })}
            className="min-h-20 resize-none"
            onValueChange={(description) => updateEditableDraft({ description })}
          />
          {descriptionInvalid && (
            <FieldError match className="mt-1">
              {tWorkflow(($) => $['chatVariable.modal.descriptionTooLong'], {
                maxLength: KNOWLEDGE_DESCRIPTION_MAX_LENGTH,
              })}
            </FieldError>
          )}
        </Field>
      }
      permissions={
        <KnowledgeSettingsMembers
          disabled={!canManageAccess || interactionLocked}
          hasError={membersInvalid}
          members={membersQuery.data?.accounts ?? []}
          ownerAccountId={space.owner_account_id}
          selectedMemberIds={current.selectedMemberIds}
          visibility={current.visibility}
          visibilityDisabled={!canEdit || !canManageAccess || interactionLocked}
          onSelectedMemberIdsChange={(selectedMemberIds) =>
            !interactionLocked && canManageAccess && updateDraft({ selectedMemberIds })
          }
          onVisibilityChange={(visibility) => {
            if (!interactionLocked && canEdit && canManageAccess) updateDraft({ visibility })
          }}
        />
      }
    />
  )
}
