'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { BasicInformationSkeleton } from './basic-information'
import { CapabilityReturnController } from './capability-return-controller'
import { DeleteKnowledgeSkeleton } from './delete-knowledge'
import { ExternalAccessSkeleton } from './external-access'
import { KnowledgeSettingsForm } from './form'
import { KnowledgeSettingsFormActions } from './form-actions'
import { settingsAccess } from './model'
import { RetrievalSettingsSkeleton } from './retrieval-settings'
import { KnowledgeSettingsStateBoundary } from './state/boundary'
import {
  knowledgeSettingsHasDataAtom,
  knowledgeSettingsHasErrorAtom,
  knowledgeSettingsIsPendingAtom,
  knowledgeSettingsSettingsAtom,
  knowledgeSettingsSpaceAtom,
  retryKnowledgeSettingsAtom,
} from './state/queries'
import { KnowledgeSettingsViewOnlyNotice } from './view-only-notice'

function KnowledgeSettingsSkeleton() {
  const { t } = useTranslation(['common'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const access = settingsAccess(space?.permission_keys ?? [])

  return (
    <>
      <span className="sr-only" role="status">
        {t(($) => $.loading)}
      </span>
      {space && access.viewOnly && <KnowledgeSettingsViewOnlyNotice />}
      <div className="flex flex-col gap-4 pb-7">
        <BasicInformationSkeleton />
        <ExternalAccessSkeleton />
        <RetrievalSettingsSkeleton />
        {access.canDelete && <DeleteKnowledgeSkeleton />}
        {access.canSave && <KnowledgeSettingsFormActions cancelDisabled submitDisabled />}
      </div>
    </>
  )
}

function KnowledgeSettingsContent() {
  const { t } = useTranslation(['knowledgeSettings'])
  const { t: tCommon } = useTranslation(['common'])
  const { t: tSettings } = useTranslation(['datasetSettings'])
  const isPending = useAtomValue(knowledgeSettingsIsPendingAtom)
  const hasError = useAtomValue(knowledgeSettingsHasErrorAtom)
  const hasData = useAtomValue(knowledgeSettingsHasDataAtom)
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const settings = useAtomValue(knowledgeSettingsSettingsAtom)
  const retry = useSetAtom(retryKnowledgeSettingsAtom)

  return (
    <div className="min-h-full w-full overflow-y-auto px-6 pt-3 pb-6">
      <CapabilityReturnController />
      <div className="flex flex-col gap-0.5">
        <h1 className="system-xl-semibold text-text-primary">{tSettings(($) => $.title)}</h1>
        <p className="system-xs-regular text-text-tertiary">
          {t(($) => $['settings.pageDescription'], { ns: 'knowledgeSettings' })}
        </p>
      </div>

      <div className="mt-3 w-full max-w-196">
        {isPending && <KnowledgeSettingsSkeleton />}
        {!isPending && hasError && (
          <div
            className="flex items-center gap-3 rounded-xl border border-components-panel-border bg-background-section p-4"
            role="alert"
          >
            <span aria-hidden className="i-ri-error-warning-line size-5 text-text-destructive" />
            <p className="min-w-0 flex-1 system-sm-regular text-text-secondary">
              {tCommon(($) => $['api.actionFailed'])}
            </p>
            <Button onClick={() => void retry()}>{tCommon(($) => $['operation.retry'])}</Button>
          </div>
        )}
        {hasData && space && settings && <KnowledgeSettingsForm />}
      </div>
    </div>
  )
}

export function KnowledgeSettingsPage({ knowledgeSpaceId }: { knowledgeSpaceId: string }) {
  return (
    <KnowledgeSettingsStateBoundary knowledgeSpaceId={knowledgeSpaceId}>
      <KnowledgeSettingsContent />
    </KnowledgeSettingsStateBoundary>
  )
}
