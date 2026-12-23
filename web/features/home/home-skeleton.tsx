'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import { LearnDifySkeleton } from '@/app/components/explore/learn-dify'
import { BannerSkeleton } from './banner/banner'
import { ContinueWorkSkeleton } from './continue-work/continue-work'
import { HomeTemplatesHeaderSkeleton } from './home-content/templates-header'
import { HomeIntro } from './home-intro'
import { HOME_RECENT_APPS_LIMIT } from './queries'
import { TemplateCardSkeleton } from './template-card'

export function HomeSkeleton({
  recentAppCount = HOME_RECENT_APPS_LIMIT,
  showBanner,
  showLearnDify,
}: {
  recentAppCount?: number
  showBanner: boolean
  showLearnDify: boolean
}) {
  const { t } = useTranslation(['common'])

  return (
    <>
      <HomeIntro />
      {/* The content replaces these links and would drop the focus. */}
      <div inert className="contents">
        {showBanner && <BannerSkeleton />}
        <ContinueWorkSkeleton count={recentAppCount} />
        {showLearnDify && <LearnDifySkeleton className="pb-0" />}
        <HomeTemplatesHeaderSkeleton />
      </div>
      <div
        role="status"
        aria-label={t(($) => $.loading, { ns: 'common' })}
        className="relative flex flex-1 shrink-0 grow flex-col pb-6"
      >
        <ul
          aria-hidden="true"
          className={cn('mx-8 shrink-0 content-start gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME)}
        >
          {Array.from({ length: 8 }, (_, index) => (
            <TemplateCardSkeleton key={index} />
          ))}
        </ul>
      </div>
    </>
  )
}
