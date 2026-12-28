import { FileScanSetting } from '@dify-ext/file-scan/file-scan-setting'
import { useFileScanPolicyController } from '@dify-ext/file-scan/use-file-scan-policy'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Form } from '@langgenius/dify-ui/form'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { hasExtension } from '@/extensions/registry'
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
  const fileScanAvailable = hasExtension('file-scan')
  const { t: tFileScan } = useTranslation(['fileScan'])
  const { t: tCommon } = useTranslation(['common'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const canSave = useAtomValue(knowledgeSettingsCanSubmitAtom)
  const hasDraft = useAtomValue(knowledgeSettingsHasDraftAtom)
  const hasConflict = useAtomValue(knowledgeSettingsHasConflictAtom)
  const isSaving = useAtomValue(knowledgeSettingsHasPendingSaveAtom)
  const saveError = useAtomValue(knowledgeSettingsSaveErrorAtom)
  const save = useSetAtom(saveKnowledgeSettingsAtom)
  const reset = useSetAtom(resetKnowledgeSettingsDraftAtom)
  const fileScan = useFileScanPolicyController({
    active: fileScanAvailable && Boolean(space),
    product: 'knowledge-fs',
    readonly: !space?.permission_keys.includes('knowledge_space_edit'),
    resourceId: space?.control_space_id ?? '',
  })

  if (!space) return null
  const access = settingsAccess(space.permission_keys)

  const submit = async () => {
    // The scan policy has its own endpoint; it goes first so a rejected policy stops the save.
    const fileScanResult = await fileScan.save()
    if (fileScanResult.status === 'invalid') {
      toast.error(tFileScan(($) => $['policy.scannerRequired']))
      return
    }
    if (fileScanResult.status === 'failed') {
      toast.error(fileScanResult.errorMessage ?? tFileScan(($) => $['policy.saveFailed']))
      return
    }
    if (!canSave) {
      if (fileScanResult.status === 'saved') toast.success(tCommon(($) => $['api.actionSuccess']))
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
    fileScan.reset()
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
        {fileScan.active && (
          <>
            <div className="h-px bg-divider-subtle" />
            <FileScanSetting controller={fileScan} />
          </>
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
              (!hasDraft && !saveError && !fileScan.dirty) || isSaving || fileScan.isSaving
            }
            submitDisabled={!canSave && !fileScan.dirty && !isSaving && !fileScan.isSaving}
            submitting={isSaving || fileScan.isSaving}
            onCancel={() => void cancel()}
          />
        )}
      </Form>
    </>
  )
}
