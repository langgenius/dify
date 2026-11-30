'use client'

import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import CornerLabel from '@/app/components/base/corner-label'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import Link from '@/next/link'
import { newKnowledgeCreatePathWithStartMode } from '../routes'

const LOADING_CARD_IDS = [
  'loading-card-1',
  'loading-card-2',
  'loading-card-3',
  'loading-card-4',
  'loading-card-5',
  'loading-card-6',
  'loading-card-7',
  'loading-card-8',
] as const

const EMPTY_GHOST_CARD_IDS = Array.from({ length: 16 }, (_, index) => `empty-ghost-card-${index}`)

export function NewKnowledgeLoadingState() {
  const { t } = useTranslation(['common'])

  return (
    <div
      className={cn('gap-2.5', MAIN_NAV_APP_CARD_GRID_CLASS_NAME)}
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
    >
      {LOADING_CARD_IDS.map((id) => (
        <div
          key={id}
          className="flex h-41.5 flex-col rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3"
        >
          <div className="flex items-center gap-3 px-4 pt-4 pb-2">
            <SkeletonRectangle className="my-0 size-10 shrink-0 rounded-[10px] opacity-20" />
            <SkeletonRectangle className="my-0 h-3 w-36 max-w-full rounded-md opacity-20" />
          </div>
          <div className="flex min-h-10 flex-col gap-2 px-4 py-2">
            <SkeletonRectangle className="my-0 h-2 w-full rounded-md opacity-12" />
            <SkeletonRectangle className="my-0 h-2 w-3/4 rounded-md opacity-10" />
          </div>
          <div className="flex h-6.5 items-start px-4">
            <SkeletonRectangle className="my-0 h-5 w-16 rounded-md opacity-12" />
          </div>
          <div className="mt-auto flex items-center gap-2 px-4 pt-2 pb-3">
            <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
            <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
            <SkeletonRectangle className="my-0 ms-auto h-3 w-28 rounded-md opacity-10" />
          </div>
        </div>
      ))}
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

function EmptyAction({
  description,
  href,
  iconClassName,
  iconSizeClassName,
  recommended = false,
  title,
}: {
  description: string
  href?: string
  iconClassName: string
  iconSizeClassName?: string
  recommended?: boolean
  title: string
}) {
  const { t } = useTranslation(['dataset'])
  const unavailable = t(($) => $['cornerLabel.unavailable'], { ns: 'dataset' })
  const recommendedLabel = t(($) => $['firstEmpty.recommended'], { ns: 'dataset' })
  const descriptionId = useId()
  const unavailableId = useId()
  const recommendedId = useId()

  return (
    <ButtonOrLink
      href={href}
      aria-label={title}
      aria-describedby={`${descriptionId}${href ? '' : ` ${unavailableId}`}${recommended ? ` ${recommendedId}` : ''}`}
      className="relative flex min-h-14.5 w-full items-center overflow-hidden rounded-xl bg-components-button-secondary-bg px-3 py-2 text-start text-text-secondary outline-hidden backdrop-blur-[6px] hover:bg-components-button-secondary-bg-hover focus-visible:ring-2 focus-visible:ring-state-accent-solid disabled:cursor-not-allowed disabled:text-text-disabled disabled:hover:bg-components-button-secondary-bg"
    >
      <span className="me-3 flex size-9 shrink-0 items-center justify-center rounded-lg bg-background-section">
        <span
          aria-hidden
          className={cn(
            iconClassName,
            'size-4',
            iconSizeClassName,
            href ? 'text-text-tertiary' : 'text-text-disabled',
          )}
        />
      </span>
      <span className="min-w-0 flex-1">
        <span
          className={cn(
            'block system-md-medium',
            href ? 'text-text-primary' : 'text-text-disabled',
          )}
        >
          {title}
        </span>
        <span
          id={descriptionId}
          className={cn(
            'mt-0.5 block system-xs-regular',
            href ? 'text-text-tertiary' : 'text-text-disabled',
          )}
        >
          {description}
        </span>
      </span>
      {!href && (
        <span id={unavailableId} className="ms-3 shrink-0 system-xs-medium text-text-disabled">
          {unavailable}
        </span>
      )}
      {recommended && (
        <div id={recommendedId}>
          <CornerLabel
            label={recommendedLabel}
            className="absolute inset-e-0 top-0 z-5"
            cornerClassName="text-util-colors-indigo-indigo-100"
            labelClassName="-ml-px rounded-tr-xl bg-util-colors-indigo-indigo-100 pr-2"
            textClassName="text-util-colors-indigo-indigo-700"
          />
        </div>
      )}
    </ButtonOrLink>
  )
}

function ButtonOrLink({
  children,
  href,
  ...props
}: {
  'aria-describedby': string
  'aria-label': string
  children: ReactNode
  className: string
  href?: string
}) {
  if (href)
    return (
      <Link href={href} {...props}>
        {children}
      </Link>
    )

  return (
    <button type="button" disabled {...props}>
      {children}
    </button>
  )
}

function EmptyGhostGrid() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
      <div
        className={cn('absolute inset-x-8 inset-y-2 gap-2.5', MAIN_NAV_APP_CARD_GRID_CLASS_NAME)}
      >
        {EMPTY_GHOST_CARD_IDS.map((id) => (
          <div key={id} className="h-41.5 rounded-xl bg-background-default-lighter opacity-75" />
        ))}
      </div>
      <div className="absolute inset-0 bg-linear-to-b from-background-body-transparent to-background-body" />
    </div>
  )
}

export function NewKnowledgeEmptyState({
  canConnect,
  canCreate,
  uploadAvailable,
}: {
  canConnect: boolean
  canCreate: boolean
  uploadAvailable: boolean
}) {
  const { t } = useTranslation(['knowledgeSpace', 'dataset'])
  const canStart = canCreate

  return (
    <div className="relative isolate flex min-h-0 flex-1 items-center justify-center overflow-hidden p-2 text-center">
      <EmptyGhostGrid />
      <div className="relative z-10 flex w-full flex-col items-center gap-6">
        <div className="flex w-full flex-col items-center gap-3">
          <div className="flex size-14 items-center justify-center rounded-xl border border-dashed border-divider-regular bg-components-card-bg p-1 backdrop-blur-[6px]">
            <span aria-hidden className="i-custom-public-new-rag-book-open size-6" />
          </div>
          <div className="flex w-full flex-col items-center gap-1">
            <h2 className="system-xl-semibold text-text-primary">{t(($) => $.emptyTitle)}</h2>
            <p className="w-full max-w-146.5 text-[13px]/5 font-normal text-text-tertiary">
              {t(($) => $.emptyDescription)}
            </p>
          </div>
        </div>
        {canStart ? (
          <div className="flex w-full max-w-130 flex-col gap-2 pb-8">
            {canConnect && (
              <EmptyAction
                recommended
                iconClassName="i-custom-public-new-rag-connect-source"
                iconSizeClassName="size-3"
                title={t(($) => $.connectSource)}
                description={t(($) => $.connectSourceDescription)}
                href={newKnowledgeCreatePathWithStartMode('source')}
              />
            )}
            {canCreate && (
              <EmptyAction
                iconClassName="i-ri-file-text-line"
                title={t(($) => $.uploadFiles)}
                description={t(($) => $.uploadFilesDescription)}
                href={uploadAvailable ? newKnowledgeCreatePathWithStartMode('upload') : undefined}
              />
            )}
            {canCreate && (
              <>
                <div className="flex h-4 items-center gap-2 system-xs-medium-uppercase text-text-tertiary">
                  <span className="h-px flex-1 bg-[linear-gradient(to_right,rgba(255,255,255,0.01)_0%,rgba(16,24,40,0.08)_100%)]" />
                  <span>{t(($) => $['firstEmpty.or'], { ns: 'dataset' })}</span>
                  <span className="h-px flex-1 bg-[linear-gradient(to_left,rgba(255,255,255,0.01)_0%,rgba(16,24,40,0.08)_100%)]" />
                </div>
                <EmptyAction
                  iconClassName="i-ri-folder-6-line"
                  title={t(($) => $.startEmpty)}
                  description={t(($) => $.startEmptyDescription)}
                  href={newKnowledgeCreatePathWithStartMode('empty')}
                />
              </>
            )}
          </div>
        ) : (
          <span className="mt-6 body-sm-regular text-text-tertiary">
            {t(($) => $.readOnlyEmpty)}
          </span>
        )}
      </div>
    </div>
  )
}
