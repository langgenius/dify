import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { useCountdown } from '@/hooks/use-countdown'

type IDefaultContentProps = {
  onCancel: () => void
  onConfirm: () => void
}

const DefaultContent = memo(({ onCancel, onConfirm }: IDefaultContentProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])

  return (
    <>
      <div className="pb-4">
        <AlertDialogTitle>
          {t(($) => $['segment.regenerationConfirmTitle'], { ns: 'datasetDocuments' })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['segment.regenerationConfirmMessage'], { ns: 'datasetDocuments' })}
        </AlertDialogDescription>
      </div>
      <div className="flex justify-end gap-x-2 pt-6">
        <Button onClick={onCancel}>{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
        <Button variant="primary" tone="destructive" onClick={onConfirm}>
          {t(($) => $['operation.regenerate'], { ns: 'common' })}
        </Button>
      </div>
    </>
  )
})

DefaultContent.displayName = 'DefaultContent'

const RegeneratingContent = memo(() => {
  const { t } = useTranslation(['common', 'datasetDocuments'])

  return (
    <>
      <div className="pb-4">
        <span className="title-2xl-semi-bold text-text-primary">
          {t(($) => $['segment.regeneratingTitle'], { ns: 'datasetDocuments' })}
        </span>
        <p className="system-md-regular text-text-secondary">
          {t(($) => $['segment.regeneratingMessage'], { ns: 'datasetDocuments' })}
        </p>
      </div>
      <div className="flex justify-end pt-6">
        <Button variant="primary" tone="destructive" disabled className="inline-flex items-center">
          <span
            aria-hidden="true"
            className="i-ri-loader-2-line size-4 animate-spin text-components-button-destructive-primary-text-disabled"
          />
          <span>{t(($) => $['operation.regenerate'], { ns: 'common' })}</span>
        </Button>
      </div>
    </>
  )
})

RegeneratingContent.displayName = 'RegeneratingContent'

type IRegenerationCompletedContentProps = {
  onClose: () => void
}

const RegenerationCompletedContent = memo(({ onClose }: IRegenerationCompletedContentProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const countdown = useCountdown(5000, onClose)

  return (
    <>
      <div className="pb-4">
        <span className="title-2xl-semi-bold text-text-primary">
          {t(($) => $['segment.regenerationSuccessTitle'], { ns: 'datasetDocuments' })}
        </span>
        <p className="system-md-regular text-text-secondary">
          {t(($) => $['segment.regenerationSuccessMessage'], { ns: 'datasetDocuments' })}
        </p>
      </div>
      <div className="flex justify-end pt-6">
        <Button variant="primary" onClick={onClose}>
          {`${t(($) => $['operation.close'], { ns: 'common' })}${countdown === 0 ? '' : `(${Math.round(countdown / 1000)})`}`}
        </Button>
      </div>
    </>
  )
})

RegenerationCompletedContent.displayName = 'RegenerationCompletedContent'

type IRegenerationModalProps = {
  isShow: boolean
  onConfirm: () => void
  onCancel: () => void
  onClose: () => void
}

function RegenerationUpdates({
  eventEmitter,
  onLoadingChange,
  onSuccessChange,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onLoadingChange: (loading: boolean) => void
  onSuccessChange: (succeeded: boolean) => void
}) {
  eventEmitter.useSubscription((event) => {
    if (event === 'update-segment') {
      onLoadingChange(true)
      onSuccessChange(false)
    }
    if (event === 'update-segment-success') onSuccessChange(true)
    if (event === 'update-segment-done') onLoadingChange(false)
  })

  return null
}

const RegenerationModal = ({ isShow, onConfirm, onCancel, onClose }: IRegenerationModalProps) => {
  const [loading, setLoading] = useState(false)
  const [updateSucceeded, setUpdateSucceeded] = useState(false)
  const { eventEmitter } = useEventEmitterContextContext()

  return (
    <AlertDialog open={isShow}>
      {eventEmitter && (
        <RegenerationUpdates
          eventEmitter={eventEmitter}
          onLoadingChange={setLoading}
          onSuccessChange={setUpdateSucceeded}
        />
      )}
      <AlertDialogContent className="overflow-hidden">
        <div className="p-6">
          {!loading && !updateSucceeded && (
            <DefaultContent onCancel={onCancel} onConfirm={onConfirm} />
          )}
          {loading && !updateSucceeded && <RegeneratingContent />}
          {!loading && updateSucceeded && <RegenerationCompletedContent onClose={onClose} />}
        </div>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export default RegenerationModal
