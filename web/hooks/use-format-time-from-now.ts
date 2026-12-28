import dayjs from 'dayjs'
import relativeTime from 'dayjs/plugin/relativeTime'
import { useCallback, useSyncExternalStore } from 'react'
import { useLocale } from '#i18n'
import { localeMap } from '@/i18n/language'
import 'dayjs/locale/ar'
import 'dayjs/locale/az'
import 'dayjs/locale/de'
import 'dayjs/locale/es'
import 'dayjs/locale/fa'
import 'dayjs/locale/fr'
import 'dayjs/locale/hi'
import 'dayjs/locale/id'
import 'dayjs/locale/it'
import 'dayjs/locale/nl'
import 'dayjs/locale/ja'
import 'dayjs/locale/ko'
import 'dayjs/locale/lo'
import 'dayjs/locale/pl'
import 'dayjs/locale/pt-br'
import 'dayjs/locale/ro'
import 'dayjs/locale/ru'
import 'dayjs/locale/sl'
import 'dayjs/locale/th'
import 'dayjs/locale/tr'
import 'dayjs/locale/uk'
import 'dayjs/locale/vi'
import 'dayjs/locale/zh-cn'
import 'dayjs/locale/zh-tw'

dayjs.extend(relativeTime)

const REFRESH_INTERVAL = 30_000

const subscribeToClock = (onTick: () => void) => {
  const interval = setInterval(onTick, REFRESH_INTERVAL)
  return () => clearInterval(interval)
}
// Rounded, so that renders within one interval share a snapshot.
const getClock = () => Math.floor(Date.now() / REFRESH_INTERVAL) * REFRESH_INTERVAL

/** Formats a time relative to now. The returned function changes as time passes, so labels refresh. */
export const useFormatTimeFromNow = () => {
  const locale = useLocale()
  const clock = useSyncExternalStore(subscribeToClock, getClock)
  const formatTimeFromNow = useCallback(
    (time: number) => {
      const dayjsLocale = localeMap[locale] ?? 'en'
      // Rounding puts the clock slightly in the past, where a time from this interval is not the future.
      const now = time > clock && time < clock + REFRESH_INTERVAL ? time : clock
      return dayjs(time).locale(dayjsLocale).from(now)
    },
    [clock, locale],
  )

  return { formatTimeFromNow }
}
