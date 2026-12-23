'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { ResourceCardSkeleton } from '@/app/components/base/resource-card'
import { SKILL_GRID_CLASS_NAME } from './layout'

export function SkillGridSkeleton({ className }: { className?: string }) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading)}
      className={cn(SKILL_GRID_CLASS_NAME, className)}
    >
      <ResourceCardSkeleton count={3} subtitle />
    </div>
  )
}
