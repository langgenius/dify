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

function CountdownContent({ onResend, resendDisabled, restartOnResend }: CountdownProps) {
  use(browser())

  const { t } = useTranslation(['login'])
  const storedLeftTime = useCountdownLeftTimeValue()
  const setStoredLeftTime = useSetCountdownLeftTime()
  const [leftTime, setLeftTime] = useState(() => Number(storedLeftTime || COUNT_DOWN_TIME_MS))
  const time = useCountdown({
    leftTime,
    onEnd: () => {
      setLeftTime(0)
      setStoredLeftTime(null)
    },
  })

  const resend = function () {
    if (restartOnResend) {
      setLeftTime(COUNT_DOWN_TIME_MS)
      setStoredLeftTime(`${COUNT_DOWN_TIME_MS}`)
    }
    onResend?.()
  }

  useEffect(() => {
    setStoredLeftTime(`${time}`)
  }, [setStoredLeftTime, time])

  return (
    <p className="system-xs-regular text-text-tertiary">
      <span>{t(($) => $['checkCode.didNotReceiveCode'], { ns: 'login' })}</span>
      {time > 0 && <span>{Math.round(time / 1000)}s</span>}
      {time <= 0 && (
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
