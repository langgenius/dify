import { useQueryState } from 'nuqs'
import { lazy, Suspense, useState } from 'react'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { useEducationExpireNotice } from './use-expire-notice'

const ExpireNoticeModal = lazy(() => import('./modal'))

export function EducationExpireNotice() {
  const [pricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const [notice, dismissNotice] = useEducationExpireNotice()
  const isOpen = Boolean(notice) && pricing !== 'open'
  const [retainedNotice, setRetainedNotice] = useState(() => (isOpen ? notice : undefined))

  if (
    isOpen &&
    notice &&
    (notice.expireAt !== retainedNotice?.expireAt || notice.expired !== retainedNotice?.expired)
  )
    setRetainedNotice(notice)

  if (!retainedNotice) return null

  return (
    <Suspense fallback={null}>
      <ExpireNoticeModal
        open={isOpen}
        expireAt={retainedNotice.expireAt}
        expired={retainedNotice.expired}
        onClose={dismissNotice}
      />
    </Suspense>
  )
}
