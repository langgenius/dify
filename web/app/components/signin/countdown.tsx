import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCountdown } from '@/hooks/use-countdown'
import { COUNT_DOWN_TIME_MS, countdownLeftTimeStorage } from './storage'

type CountdownProps = {
  onResend?: () => void
  resendDisabled?: boolean
  restartOnResend?: boolean
}

type CountdownTimerProps = {
  durationMs: number
  onEnd: () => void
}

function CountdownTimer({ durationMs, onEnd }: CountdownTimerProps) {
  const time = useCountdown(durationMs, onEnd)

  useEffect(() => {
    if (time > 0) countdownLeftTimeStorage.set(time)
  }, [time])

  return <span>{Math.round(time / 1000)}s</span>
}

export default function Countdown({
  onResend,
  resendDisabled,
  restartOnResend = true,
}: CountdownProps) {
  const { t } = useTranslation(['login'])
  const [durationMs, setDurationMs] = useState<number | null>(() => {
    const leftTime = countdownLeftTimeStorage.get()
    return leftTime > 0 ? leftTime : null
  })

  const handleEnd = () => {
    setDurationMs(null)
    countdownLeftTimeStorage.set(0)
  }

  const resend = () => {
    if (restartOnResend) {
      setDurationMs(COUNT_DOWN_TIME_MS)
      countdownLeftTimeStorage.set(COUNT_DOWN_TIME_MS)
    }
    onResend?.()
  }

  return (
    <p className="system-xs-regular text-text-tertiary">
      <span>{t(($) => $['checkCode.didNotReceiveCode'], { ns: 'login' })}</span>
      {durationMs !== null ? (
        <CountdownTimer durationMs={durationMs} onEnd={handleEnd} />
      ) : (
        <button
          type="button"
          className="border-none bg-transparent p-0 text-start system-xs-medium text-text-accent-secondary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid disabled:cursor-not-allowed disabled:text-text-disabled"
          disabled={resendDisabled}
          onClick={resend}
        >
          {t(($) => $['checkCode.resend'], { ns: 'login' })}
        </button>
      )}
    </p>
  )
}
