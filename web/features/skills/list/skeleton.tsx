'use client'

import { useTranslation } from 'react-i18next'
import { ResourceCardSkeleton } from '@/app/components/base/resource-card'

export function SkillCardSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <>
      <span role="status" className="sr-only col-span-full">
        {t(($) => $.loading)}
      </span>
      <ResourceCardSkeleton count={3} subtitle />
    </>
  )
}
