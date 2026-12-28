import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

export function KnowledgeSettingsFormActions({
  cancelDisabled,
  submitDisabled,
  submitting = false,
  onCancel,
}: {
  cancelDisabled: boolean
  submitDisabled: boolean
  submitting?: boolean
  onCancel?: () => void
}) {
  const { t } = useTranslation(['knowledgeSettings'])
  const { t: tCommon } = useTranslation(['common'])

  return (
    <div className="flex justify-end gap-2 border-t border-divider-subtle pt-4">
      <Button type="button" disabled={cancelDisabled} onClick={onCancel}>
        {tCommon(($) => $['operation.cancel'])}
      </Button>
      <Button type="submit" variant="primary" disabled={submitDisabled} loading={submitting}>
        {t(($) => $['settings.saveChanges'], { ns: 'knowledgeSettings' })}
      </Button>
    </div>
  )
}
