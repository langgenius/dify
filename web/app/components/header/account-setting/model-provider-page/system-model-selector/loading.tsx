import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

const fieldLabelKeys = [
  'modelProvider.systemReasoningModel.key',
  'modelProvider.embeddingModel.key',
  'modelProvider.rerankModel.key',
  'modelProvider.speechToTextModel.key',
  'modelProvider.ttsModel.key',
] as const

export function SystemModelFieldsSkeleton() {
  const { t } = useTranslation(['common', 'modelProvider'])
  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-4"
    >
      {fieldLabelKeys.map((labelKey) => (
        <div key={labelKey} className="flex flex-col gap-1">
          <div className="flex min-h-6 items-center text-[13px] font-medium text-text-secondary">
            {t(($) => $[labelKey], { ns: 'modelProvider' })}
          </div>
          <Skeleton className="h-8 rounded-lg" />
        </div>
      ))}
    </div>
  )
}

export function SystemModelLoading() {
  const { t } = useTranslation(['common'])

  return (
    <>
      <DialogBody>
        <SystemModelFieldsSkeleton />
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button className="min-w-18" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button className="min-w-18" variant="primary" disabled>
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </DialogFooter>
    </>
  )
}
