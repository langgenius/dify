import { useDatasetSettingsSectionControllers } from '@dify/web-sdk/extensions'
import { toast } from '@dify/web-sdk/notifications'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Form } from '@langgenius/dify-ui/form'
import { useAtomValue, useSetAtom } from 'jotai'
import { Fragment } from 'react'
import { useTranslation } from 'react-i18next'
import { BasicInformationSection } from './basic-information'
import { DeleteKnowledgeAction } from './delete-knowledge'
import { ExternalAccessSection } from './external-access'
import { KnowledgeSettingsFormActions } from './form-actions'
import { settingsAccess } from './model'
import { RetrievalSettingsSection } from './retrieval-settings'
import { knowledgeSettingsHasConflictAtom, knowledgeSettingsHasDraftAtom } from './state/draft'
import { knowledgeSettingsSpaceAtom } from './state/queries'
import {
  knowledgeSettingsCanSubmitAtom,
  knowledgeSettingsHasPendingSaveAtom,
  knowledgeSettingsSaveErrorAtom,
  resetKnowledgeSettingsDraftAtom,
  saveKnowledgeSettingsAtom,
} from './state/workflow'
import { KnowledgeSettingsViewOnlyNotice } from './view-only-notice'

export function KnowledgeSettingsForm() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSettings', 'knowledgeErrors'])
  const { t: tCommon } = useTranslation(['common'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const canSave = useAtomValue(knowledgeSettingsCanSubmitAtom)
  const hasDraft = useAtomValue(knowledgeSettingsHasDraftAtom)
  const hasConflict = useAtomValue(knowledgeSettingsHasConflictAtom)
  const isSaving = useAtomValue(knowledgeSettingsHasPendingSaveAtom)
  const saveError = useAtomValue(knowledgeSettingsSaveErrorAtom)
  const save = useSetAtom(saveKnowledgeSettingsAtom)
  const reset = useSetAtom(resetKnowledgeSettingsDraftAtom)
  const extensionSections = useDatasetSettingsSectionControllers({
    active: Boolean(space),
    datasetId: space?.control_space_id ?? '',
    isExternalProvider: false,
    product: 'knowledge-fs',
    readonly: !space?.permission_keys.includes('knowledge_space_edit'),
  })

  if (!space) return null
  const access = settingsAccess(space.permission_keys)
  const hasDirtyExtensionSection = extensionSections.some(({ controller }) => controller.dirty)
  const isExtensionSectionSaving = extensionSections.some(({ controller }) => controller.isSaving)

  const submit = async () => {
    // Extension sections have their own endpoints; run them first so a rejected save stops the host save.
    let savedExtensionSection = false
    for (const { controller } of extensionSections) {
      const wasDirty = controller.dirty
      if (!(await controller.save())) return
      if (wasDirty) savedExtensionSection = true
    }
    if (!canSave) {
      if (savedExtensionSection) toast.success(tCommon(($) => $['api.actionSuccess']))
      return
    }
    const result = await save()
    if (result.status === 'saved') toast.success(tCommon(($) => $['api.actionSuccess']))
    const errorKey = result.errorKey
    if (errorKey)
      toast.error(
        errorKey === 'settings.saveFailed'
          ? (result.errorMessage ?? t(($) => $[errorKey]))
          : errorKey === 'permissionRestricted'
            ? t(($) => $[errorKey])
            : t(($) => $[errorKey], { ns: 'knowledgeErrors' }),
      )
  }
  const cancel = async () => {
    for (const { controller } of extensionSections) controller.reset()
    const result = await reset()
    const errorKey = result.errorKey
    if (errorKey)
      toast.error(
        errorKey === 'settings.saveFailed'
          ? (result.errorMessage ?? t(($) => $[errorKey]))
          : errorKey === 'permissionRestricted'
            ? t(($) => $[errorKey])
            : t(($) => $[errorKey], { ns: 'knowledgeErrors' }),
      )
  }

  return (
    <>
      {access.viewOnly && <KnowledgeSettingsViewOnlyNotice role="status" />}

      <Form
        className="flex flex-col gap-4 pb-7"
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        {(hasConflict || saveError === 'settings.revisionConflict') && !isSaving && (
          <Alert type="warning">
            <AlertTitle>
              {t(($) => $['settings.serverConflict'], { ns: 'knowledgeSettings' })}
            </AlertTitle>
            <AlertActions>
              <Button type="button" size="sm" onClick={() => void cancel()}>
                {t(($) => $['settings.reloadLatest'], { ns: 'knowledgeSettings' })}
              </Button>
            </AlertActions>
          </Alert>
        )}
        <BasicInformationSection />
        <ExternalAccessSection />
        {extensionSections.map(({ controller, ext }) =>
          controller.active ? (
            <Fragment key={ext.id}>
              <div className="h-px bg-divider-subtle" />
              <ext.Component controller={controller} />
            </Fragment>
          ) : null,
        )}
        <RetrievalSettingsSection />
        <DeleteKnowledgeAction />
        {saveError && !isSaving && (
          <p className="system-sm-regular text-text-destructive" role="alert">
            {saveError === 'permissionRestricted' || saveError === 'settings.saveFailed'
              ? t(($) => $[saveError])
              : t(($) => $[saveError], { ns: 'knowledgeErrors' })}
          </p>
        )}
        {access.canSave && (
          <KnowledgeSettingsFormActions
            cancelDisabled={
              (!hasDraft && !saveError && !hasDirtyExtensionSection) ||
              isSaving ||
              isExtensionSectionSaving
            }
            submitDisabled={
              !canSave && !hasDirtyExtensionSection && !isSaving && !isExtensionSectionSaving
            }
            submitting={isSaving || isExtensionSectionSaving}
            onCancel={() => void cancel()}
          />
        )}
      </Form>
    </>
  )
}
