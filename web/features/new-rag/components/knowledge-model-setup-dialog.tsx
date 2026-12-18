'use client'

import type { KnowledgeFsSettingsResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'

function readinessTitle(
  readiness: KnowledgeFsSettingsResponse | undefined,
  t: ReturnType<typeof useTranslation<'knowledgeSpace'>>['t'],
  tCommon: ReturnType<typeof useTranslation<'common'>>['t'],
) {
  if (readiness?.configuration_state === 'pending-validation')
    return t(($) => $['overview.attention.modelReadiness.pendingTitle'])
  if (readiness?.configuration_state === 'validation-failed')
    return tCommon(($) => $['api.actionFailed'])
  return t(($) => $['overview.attention.modelReadiness.title'])
}

export function KnowledgeModelSetupDialog({
  onConfigure,
  onOpenChange,
  open,
  readiness,
}: Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  onConfigure: () => void
  readiness?: KnowledgeFsSettingsResponse
}) {
  const { t } = useTranslation(['knowledgeSpace'])
  const { t: tCommon } = useTranslation(['common', 'modelProvider'])
  const { t: tSettings } = useTranslation(['datasetSettings'])

  const fieldLabel = (field: KnowledgeFsSettingsResponse['issues'][number]['field']) => {
    if (field === 'embedding') return tSettings(($) => $['form.embeddingModel'])
    if (field === 'reasoning')
      return tCommon(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })
    if (field === 'rerank')
      return tCommon(($) => $['modelProvider.rerankModel.key'], { ns: 'modelProvider' })
    return t(($) => $['overview.attention.modelReadiness.bindingMissing'])
  }
  const pendingValidation = readiness?.configuration_state === 'pending-validation'
  const description = pendingValidation
    ? t(($) => $['overview.attention.modelReadiness.pendingDescription'])
    : readiness?.active_profile_available
      ? t(($) => $['overview.attention.modelReadiness.description'])
      : t(($) => $['overview.attention.modelReadiness.profilesMissing'])
  const issues = readiness
    ? readiness.issues
    : ([{ field: 'reasoning' }, { field: 'embedding' }, { field: 'rerank' }] as const)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{readinessTitle(readiness, t, tCommon)}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>
        {issues.length > 0 && (
          <DialogBody>
            <ul className="space-y-1 body-sm-regular text-text-secondary">
              {issues.map((issue) => (
                <li key={issue.field} className="flex items-start gap-2">
                  <span aria-hidden className="mt-0.5 i-ri-error-warning-line size-4 shrink-0" />
                  {fieldLabel(issue.field)}
                </li>
              ))}
            </ul>
          </DialogBody>
        )}
        <DialogFooter>
          <DialogClose render={<Button />}>{tCommon(($) => $['operation.cancel'])}</DialogClose>
          <Button variant="primary" onClick={onConfigure}>
            {tCommon(($) => $['modelProvider.selector.configure'], { ns: 'modelProvider' })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
