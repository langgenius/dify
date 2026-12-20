'use client'
import { Suspense, use, useEffect, useState } from 'react'
import { browser } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useCountdown } from '@/hooks/use-countdown'
import { COUNT_DOWN_TIME_MS, useCountdownLeftTimeValue, useSetCountdownLeftTime } from './storage'

type CountdownProps = {
  onResend?: () => void
  resendDisabled?: boolean
  restartOnResend?: boolean
}

export default function Countdown({
  onResend,
  resendDisabled,
  restartOnResend = true,
}: CountdownProps) {
  return (
    <Suspense fallback={<CountdownFallback />}>
      <CountdownContent
        onResend={onResend}
        resendDisabled={resendDisabled}
        restartOnResend={restartOnResend}
      />
    </Suspense>
  )
}

function CountdownFallback() {
  const { t } = useTranslation(['login'])

  return (
    <p className="system-xs-regular text-text-tertiary">
      <span>{t(($) => $['checkCode.didNotReceiveCode'], { ns: 'login' })}</span>
    </p>
  )
}

const getInitialDuration = (storedLeftTime: string | null | undefined): number | null => {
  const parsed = Number(storedLeftTime || COUNT_DOWN_TIME_MS)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null
}

type CountdownTimerProps = {
  durationMs: number
  onEnd: () => void
}

function CountdownTimer({ durationMs, onEnd }: CountdownTimerProps) {
  const setStoredLeftTime = useSetCountdownLeftTime()
  const time = useCountdown(durationMs, onEnd)

  useEffect(() => {
    if (time > 0) setStoredLeftTime(`${time}`)
  }, [setStoredLeftTime, time])

  return <span>{Math.round(time / 1000)}s</span>
}

function CountdownContent({ onResend, resendDisabled, restartOnResend }: CountdownProps) {
  use(browser())

  const { t } = useTranslation(['login'])
  const storedLeftTime = useCountdownLeftTimeValue()
  const setStoredLeftTime = useSetCountdownLeftTime()
  const [durationMs, setDurationMs] = useState<number | null>(() =>
    getInitialDuration(storedLeftTime),
  )

  const handleEnd = () => {
    setDurationMs(null)
    setStoredLeftTime('0')
  }

  const resend = () => {
    if (restartOnResend) {
      setDurationMs(COUNT_DOWN_TIME_MS)
      setStoredLeftTime(`${COUNT_DOWN_TIME_MS}`)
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
