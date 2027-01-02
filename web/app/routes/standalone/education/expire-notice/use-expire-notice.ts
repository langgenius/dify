import type { EducationStatusResponse } from '@dify/contracts/api/console/account/types.gen'
import type { DismissedEducationExpireNotice, EducationExpireNoticePhase } from './storage'
import { useQuery } from '@tanstack/react-query'
import dayjs from 'dayjs'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { useStorageValue } from '@/utils/storage'
import { dismissedEducationExpireNoticeStorage } from './storage'

dayjs.extend(utc)
dayjs.extend(timezone)

const selectEducationExpireStatus = ({ allow_refresh, expire_at }: EducationStatusResponse) => ({
  allowRefresh: allow_refresh,
  expireAt: expire_at ?? null,
})

export type EducationExpireNotice = {
  accountId: string
  expireAt: number
  expired: boolean
  phase: EducationExpireNoticePhase
}

type ResolveEducationExpireNoticeParams = {
  accountId?: string
  allowRefresh: boolean
  dismissedNotice: DismissedEducationExpireNotice | null
  expireAt: number | null
  isLoading: boolean
  userTimezone?: string
}

const isSameNotice = (
  dismissedNotice: DismissedEducationExpireNotice | null,
  notice: EducationExpireNotice,
) =>
  dismissedNotice?.accountId === notice.accountId &&
  dismissedNotice.expireAt === notice.expireAt &&
  dismissedNotice.phase === notice.phase

export const resolveEducationExpireNotice = ({
  accountId,
  allowRefresh,
  dismissedNotice,
  expireAt,
  isLoading,
  userTimezone,
}: ResolveEducationExpireNoticeParams): EducationExpireNotice | null => {
  if (isLoading || !accountId || !userTimezone || !allowRefresh || expireAt === null) return null

  const today = dayjs().tz(userTimezone).startOf('day')
  const expireDay = dayjs.unix(expireAt).tz(userTimezone).startOf('day')
  const expired = today.isSame(expireDay) || today.isAfter(expireDay)
  const notice: EducationExpireNotice = {
    accountId,
    expireAt,
    expired,
    phase: expired ? 'expired' : 'expiring',
  }

  return isSameNotice(dismissedNotice, notice) ? null : notice
}

export function useEducationExpireNotice() {
  const { data: profile } = useQuery({
    ...userProfileQueryOptions(),
    select: ({ profile }) => ({
      accountId: profile.id,
      timezone: profile.timezone ?? undefined,
    }),
  })
  const { data: enableEducationPlan } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.education.enabled,
    }),
  )
  const { data: educationStatus, isLoading: isLoadingEducationStatus } = useQuery(
    consoleQuery.account.education.get.queryOptions({
      enabled: enableEducationPlan === true,
      select: selectEducationExpireStatus,
    }),
  )
  const dismissedNotice = useStorageValue(dismissedEducationExpireNoticeStorage)
  const notice = resolveEducationExpireNotice({
    accountId: profile?.accountId,
    allowRefresh: educationStatus?.allowRefresh ?? false,
    dismissedNotice,
    expireAt: educationStatus?.expireAt ?? null,
    isLoading: isLoadingEducationStatus,
    userTimezone: profile?.timezone,
  })

  const dismissNotice = () => {
    if (!notice) return

    dismissedEducationExpireNoticeStorage.set({
      accountId: notice.accountId,
      expireAt: notice.expireAt,
      phase: notice.phase,
    })
  }

  return [notice, dismissNotice] as const
}
