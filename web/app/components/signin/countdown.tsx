import type { ReactNode } from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCountdown } from '@/hooks/use-countdown'
import { useStorageValue } from '@/utils/storage'
import {
  COUNT_DOWN_TIME_MS,
  startVerificationCodeCountdown,
  verificationCodeResendAtStorage,
} from './storage'

type CountdownProps = {
  onResend?: () => void
  resendDisabled?: boolean
  restartOnResend?: boolean
}

const getRemainingMs = (resendAt: number) =>
  Math.min(Math.max(0, resendAt - Date.now()), COUNT_DOWN_TIME_MS)

function ActiveCountdown({ resendAt, fallback }: { resendAt: number; fallback: ReactNode }) {
  const [durationMs] = useState(() => getRemainingMs(resendAt))
  const time = useCountdown(durationMs, () => {
    verificationCodeResendAtStorage.reset()
  })

  return time > 0 ? <span>{Math.round(time / 1000)}s</span> : fallback
}

export default function Countdown({
  onResend,
  resendDisabled,
  restartOnResend = true,
}: CountdownProps) {
  const { t } = useTranslation(['login'])
  const resendAt = useStorageValue(verificationCodeResendAtStorage)

  const resend = () => {
    if (restartOnResend) startVerificationCodeCountdown()
    onResend?.()
  }

  const resendButton = (
    <button
      type="button"
      className="border-none bg-transparent p-0 text-start system-xs-medium text-text-accent-secondary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid disabled:cursor-not-allowed disabled:text-text-disabled"
      disabled={resendDisabled}
      onClick={resend}
    >
      {t(($) => $['checkCode.resend'], { ns: 'login' })}
    </button>
  )

  return (
    <p className="system-xs-regular text-text-tertiary">
      <span>{t(($) => $['checkCode.didNotReceiveCode'], { ns: 'login' })}</span>
      {resendAt !== null ? (
        <ActiveCountdown key={resendAt} resendAt={resendAt} fallback={resendButton} />
      ) : (
        resendButton
      )}
    </p>
  )
}
