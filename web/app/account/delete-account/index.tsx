'use client'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@langgenius/dify-ui/dialog'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { COUNT_DOWN_TIME_MS, useSetCountdownLeftTime } from '@/app/components/signin/storage'
import CheckEmail from './_components/check-email'
import { FeedBackContent } from './_components/feed-back'
import VerifyEmail from './_components/verify-email'

type DeleteAccountProps = {
  open?: boolean
  onCancel: () => void
  onConfirm: () => void
}

function DeleteAccountContent({
  onCancel,
  onConfirm,
}: Pick<DeleteAccountProps, 'onCancel' | 'onConfirm'>) {
  const { t } = useTranslation(['accountSettings'])
  const setCountdownLeftTime = useSetCountdownLeftTime()

  const [showVerifyEmail, setShowVerifyEmail] = useState(false)
  const [showFeedbackDialog, setShowFeedbackDialog] = useState(false)

  const handleEmailCheckSuccess = useCallback(async () => {
    try {
      setShowVerifyEmail(true)
      setCountdownLeftTime(`${COUNT_DOWN_TIME_MS}`)
    } catch (error) {
      console.error(error)
    }
  }, [setCountdownLeftTime])

  if (showFeedbackDialog) return <FeedBackContent onCancel={onCancel} onConfirm={onConfirm} />

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['account.delete'], { ns: 'accountSettings' })}</DialogTitle>
      </DialogHeader>
      {!showVerifyEmail && (
        <CheckEmail onCancel={onCancel} onConfirm={() => void handleEmailCheckSuccess()} />
      )}
      {showVerifyEmail && (
        <VerifyEmail
          onCancel={onCancel}
          onConfirm={() => {
            setShowFeedbackDialog(true)
          }}
        />
      )}
    </>
  )
}

export default function DeleteAccount({ open = true, onCancel, onConfirm }: DeleteAccountProps) {
  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onCancel()
      }}
    >
      <DialogContent
        backdropProps={{ className: 'bg-background-overlay-backdrop backdrop-blur-[6px]' }}
      >
        <DeleteAccountContent onCancel={onCancel} onConfirm={onConfirm} />
      </DialogContent>
    </Dialog>
  )
}
