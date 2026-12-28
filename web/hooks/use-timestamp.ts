import dayjs from 'dayjs'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'
import { useLocale } from '#i18n'
import { formatToLocalTime } from '@/utils/format'
import { getFallbackTimezone, useDisplayTimezone } from './use-display-timezone'

dayjs.extend(utc)
dayjs.extend(timezone)

type UseTimestampOptions = {
  timezone?: string
}

const getIntlLocale = (locale: string) => locale.replace('_', '-')

const useTimestamp = ({ timezone: timezoneOverride }: UseTimestampOptions = {}) => {
  const locale = useLocale()
  const displayTimezone = useDisplayTimezone({ enabled: timezoneOverride === undefined })
  const resolvedTimezone = timezoneOverride ?? displayTimezone ?? getFallbackTimezone()

  const formatTime = (value: number, format: string) => {
    return formatToLocalTime(dayjs.unix(value).tz(resolvedTimezone), locale, format)
  }

  const formatDate = (value: string, format: string) => {
    return formatToLocalTime(dayjs(value).tz(resolvedTimezone), locale, format)
  }

  const formatMonthDay = (value: number) => {
    return new Intl.DateTimeFormat(getIntlLocale(locale), {
      month: 'short',
      day: 'numeric',
      timeZone: resolvedTimezone,
    }).format(value * 1000)
  }

  return { formatTime, formatDate, formatMonthDay }
}

export default useTimestamp
