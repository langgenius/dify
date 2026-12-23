'use client'

import type { ComponentProps, ReactNode } from 'react'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { noop } from 'es-toolkit/function'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import Category from '@/app/components/explore/category'
import { useMarketplace } from '@/features/marketplace/client'

function TemplatesHeaderLayout({ children, titleId }: { children: ReactNode; titleId?: string }) {
  const { t } = useTranslation(['explore'])
  const marketplace = useMarketplace()

  return (
    <div className="sticky top-0 z-10 bg-background-body">
      <div className="flex items-center gap-2 px-8 pt-6">
        <h2 id={titleId} className="min-w-0 flex-1 truncate system-xl-medium text-text-primary">
          {t(($) => $['apps.title'], { ns: 'explore' })}
        </h2>
        {marketplace && (
          <a
            href={marketplace.page('/templates')}
            target="_blank"
            rel="noopener noreferrer"
            className="-my-1 -me-1 flex min-h-6 shrink-0 touch-manipulation items-center gap-1 rounded-md p-1 system-xs-medium text-text-tertiary outline-hidden outline-offset-0 outline-state-accent-solid transition-colors hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-solid motion-reduce:transition-none"
          >
            {t(($) => $['apps.viewMore'], { ns: 'explore' })}
            <span
              className="i-ri-arrow-right-line size-3 shrink-0 rtl:rotate-180"
              aria-hidden="true"
            />
          </a>
        )}
      </div>

      <div className="flex items-start justify-between gap-2 px-8 pt-3 pb-3">{children}</div>
    </div>
  )
}

function TemplatesSearchInput(
  props: Pick<ComponentProps<typeof SearchInput>, 'value' | 'onValueChange'>,
) {
  const { t } = useTranslation(['app'])

  return (
    <SearchInput
      className="w-40 shrink-0"
      aria-label={t(($) => $['newAppFromTemplate.searchAllTemplate'], { ns: 'app' })}
      {...props}
    />
  )
}

export function HomeTemplatesHeader({
  allCategoriesEn,
  categories,
  currCategory,
  keywords,
  onCategoryChange,
  onKeywordsChange,
}: {
  allCategoriesEn: string
  categories: string[]
  currCategory: string
  keywords: string
  onCategoryChange: (category: string) => void
  onKeywordsChange: (keywords: string) => void
}) {
  return (
    <TemplatesHeaderLayout titleId="home-templates-title">
      <Category
        className="min-w-0"
        list={categories}
        value={currCategory}
        onChange={onCategoryChange}
        allCategoriesEn={allCategoriesEn}
      />
      <TemplatesSearchInput value={keywords} onValueChange={onKeywordsChange} />
    </TemplatesHeaderLayout>
  )
}

export function HomeTemplatesHeaderSkeleton() {
  return (
    <TemplatesHeaderLayout>
      <div className="flex min-w-0 flex-1 gap-1 overflow-hidden">
        {Array.from({ length: 6 }, (_, index) => (
          <Skeleton key={index} className="h-8 w-24 rounded-lg" />
        ))}
      </div>
      <TemplatesSearchInput value="" onValueChange={noop} />
    </TemplatesHeaderLayout>
  )
}
