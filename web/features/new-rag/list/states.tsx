'use client'

import type { ReactNode } from 'react'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { KnowledgeCardSkeleton } from '@/app/components/base/knowledge-card'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import Link from '@/next/link'
import { newKnowledgeCreatePath } from '../routes'

export function NewKnowledgeLoadingState() {
  const { t } = useTranslation(['common'])

  return (
    <div
      className={cn('gap-2.5', MAIN_NAV_APP_CARD_GRID_CLASS_NAME)}
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
    >
      <KnowledgeCardSkeleton count={8} />
    </div>
  )
}

export function NewKnowledgePageState({
  action,
  description,
  title,
}: {
  action?: ReactNode
  description: ReactNode
  title: ReactNode
}) {
  return (
    <div className="flex min-h-105 flex-col items-center justify-center px-6 text-center">
      <div className="mb-5 flex size-12 items-center justify-center rounded-xl border border-components-card-border bg-components-card-bg shadow-xs">
        <span aria-hidden className="i-ri-book-open-line size-6 text-text-tertiary" />
      </div>
      <h2 className="title-2xl-semi-bold text-text-primary">{title}</h2>
      <p className="mt-2 max-w-130 body-md-regular text-text-tertiary">{description}</p>
      {action ? <div className="mt-6">{action}</div> : null}
    </div>
  )
}

export function NewKnowledgeEmptyState({
  canCreate,
  guideButton,
}: {
  canCreate: boolean
  guideButton: ReactNode
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeCreate'])

  return (
    <div className="@container relative flex flex-1 items-center justify-center px-5 pt-10 pb-24 text-center">
      <div className="flex w-full max-w-120 flex-col items-center">
        <div aria-hidden className="relative mb-5 flex h-20 w-44 items-center justify-center">
          <div className="absolute inset-x-0 top-2 h-16 bg-linear-to-r from-transparent via-state-accent-solid/10 to-transparent blur-xl" />
          <div className="absolute start-6 flex size-12 -rotate-12 items-center justify-center rounded-xl border border-components-card-border bg-components-card-bg text-text-tertiary shadow-xs">
            <span className="i-ri-file-text-line size-6" />
          </div>
          <div className="absolute end-6 flex size-12 rotate-12 items-center justify-center rounded-xl border border-components-card-border bg-components-card-bg text-text-tertiary shadow-xs">
            <span className="i-ri-list-check-2 size-6" />
          </div>
          <div className="relative flex size-16 items-center justify-center rounded-2xl border border-components-panel-border bg-components-panel-bg text-text-accent shadow-md">
            <span className="i-ri-book-open-line size-8" />
          </div>
        </div>
        <h2 className="title-4xl-semi-bold text-balance text-text-primary">
          {t(($) => $.emptyTitle)}
        </h2>
        <p className="mt-2 max-w-104 body-lg-regular leading-6 text-balance text-text-secondary">
          {t(($) => $.emptyDescription)}
        </p>
        {!canCreate && (
          <p className="mt-3 body-sm-regular text-text-secondary">{t(($) => $.readOnlyEmpty)}</p>
        )}
        <div className="mt-6 flex max-w-full flex-wrap items-center justify-center gap-2">
          {canCreate && (
            <Link
              href={newKnowledgeCreatePath}
              className={cn(
                buttonVariants({ variant: 'primary', size: 'lg' }),
                'max-w-full gap-1 @max-sm:px-2 @max-sm:text-[13px]',
              )}
            >
              <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
              {t(($) => $.createTitle, { ns: 'knowledgeCreate' })}
            </Link>
          )}
          {guideButton}
        </div>
      </div>
    </div>
  )
}
