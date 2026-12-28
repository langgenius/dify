import { createLocalStorageItem } from '@dify/web-sdk/utils'
import { isPlainObject } from 'es-toolkit/predicate'

export type EducationExpireNoticePhase = 'expiring' | 'expired'

export type DismissedEducationExpireNotice = {
  accountId: string
  expireAt: number
  phase: EducationExpireNoticePhase
}

const isDismissedEducationExpireNotice = (
  stored: unknown,
): stored is DismissedEducationExpireNotice =>
  isPlainObject(stored) &&
  typeof stored.accountId === 'string' &&
  typeof stored.expireAt === 'number' &&
  (stored.phase === 'expiring' || stored.phase === 'expired')

export const dismissedEducationExpireNoticeStorage = createLocalStorageItem(
  'dismissed-education-expire-notice',
  { is: isDismissedEducationExpireNotice },
)
