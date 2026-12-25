'use client'

import type { ReactNode } from 'react'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { KnowledgeCardSkeleton } from '@/app/components/base/knowledge-card'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import Link from '@/next/link'
import { newKnowledgeCreatePath } from '../routes'
import { KnowledgeDemo } from './guide/dialog'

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
  guideOpen,
}: {
  canCreate: boolean
  guideButton: ReactNode
  guideOpen: boolean
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeCreate'])

  return (
    <div className="@container flex flex-1 items-center justify-center px-5 py-8">
      <div className="flex w-full max-w-280 flex-col items-center justify-center gap-8 @4xl:flex-row @5xl:gap-10">
        <div className="flex w-full max-w-168 min-w-0 flex-col items-start @4xl:w-96 @4xl:shrink-0">
          <span aria-hidden className="mb-4 i-ri-book-open-line size-10 text-text-accent" />
          <h2 className="title-4xl-semi-bold text-balance text-text-primary">
            {t(($) => $.emptyTitle)}
          </h2>
          <p className="mt-3 max-w-[32em] body-lg-regular leading-6 text-pretty text-text-secondary">
            {t(($) => $.emptyDescription)}
          </p>
          {!canCreate && (
            <p className="mt-4 body-sm-regular text-text-secondary">{t(($) => $.readOnlyEmpty)}</p>
          )}
          <div className="mt-6 flex max-w-full flex-wrap items-center gap-2">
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
        <div className="group/guide relative isolate w-full max-w-174 min-w-0 p-2 @4xl:flex-1">
          {/* Extend only the card background so the centered recording never moves on hover. */}
          <div
            aria-hidden
            className={cn(
              'absolute inset-x-0 top-0 bottom-9 -z-10 rounded-2xl border border-components-panel-border bg-components-panel-bg shadow-sm',
              'transition-[bottom] group-hover/guide:bottom-0 group-has-focus-visible/guide:bottom-0 motion-reduce:transition-none [@media(hover:none)]:bottom-0',
            )}
          />
          <KnowledgeDemo suspended={guideOpen} />
        </div>
      </div>
    </div>
  )
}
