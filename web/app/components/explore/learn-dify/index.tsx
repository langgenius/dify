'use client'

import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { ComponentProps, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import LearnDifyItem, { LearnDifyItemSkeleton } from './item'
import { learnDifyQueryOptions } from './queries'
import {
  useLearnDifyCountValue,
  useLearnDifyHiddenValue,
  useSetLearnDifyCount,
  useSetLearnDifyHidden,
} from './storage'

type LearnDifyProps = {
  canCreate?: boolean
  className?: string
  dismissible?: boolean
  forceVisible?: boolean
  itemLimit?: number
  loadingFallback?: ReactNode
  onCreate?: (app: RecommendedAppResponse) => void
  onTry?: (app: RecommendedAppResponse) => void
  showDescription?: boolean
  stepByStepTourTarget?: string
  title?: string
}

type LearnDifyContentProps = LearnDifyProps & {
  onHide?: () => void
}

function LearnDifySection({
  action,
  children,
  className,
  heading,
  showDescription = true,
  ...props
}: ComponentProps<'section'> & {
  action?: ReactNode
  heading?: string
  showDescription?: boolean
}) {
  const { t } = useTranslation(['explore'])
  const titleId = useId()
  const sectionTitle = heading ?? t(($) => $['learnDify.title'], { ns: 'explore' })

  return (
    <section className={cn('px-8 pb-6', className)} aria-labelledby={titleId} {...props}>
      <div className="-mx-4 rounded-2xl bg-background-section p-4">
        <div className="flex items-start justify-between gap-4 pb-2.5">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="truncate system-xl-medium text-text-primary"
              title={sectionTitle}
            >
              {sectionTitle}
            </h2>
            {showDescription && (
              <p className="mt-0.5 truncate system-xs-regular text-text-tertiary">
                {t(($) => $['learnDify.description'], { ns: 'explore' })}
              </p>
            )}
          </div>
          {action}
        </div>
        <div className={cn('gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME)}>{children}</div>
      </div>
    </section>
  )
}

/** Renders nothing when the last visit had no lessons, which many self-hosted workspaces never do. */
export function LearnDifySkeleton({ className }: { className?: string }) {
  const count = useLearnDifyCountValue()
  if (!count) return null

  return (
    <LearnDifySection className={className} aria-busy="true">
      {Array.from({ length: count }, (_, index) => (
        <LearnDifyItemSkeleton key={index} />
      ))}
    </LearnDifySection>
  )
}

const LearnDifyContent = ({
  canCreate = false,
  className,
  itemLimit,
  loadingFallback = null,
  onHide,
  onCreate,
  onTry,
  showDescription = true,
  stepByStepTourTarget,
  title,
}: LearnDifyContentProps) => {
  const { t } = useTranslation(['explore'])
  const locale = useLocale()
  const [isClosing, setIsClosing] = useState(false)
  const [collapseTransform, setCollapseTransform] = useState<string>()
  const hideTimeout = useTimeout()
  const sectionRef = useRef<HTMLElement>(null)
  const { data, isLoading } = useQuery({
    ...learnDifyQueryOptions(locale),
    select: (response) =>
      [...response.recommended_apps].sort((a, b) => (a.position ?? 0) - (b.position ?? 0)),
  })
  const learnDifyItems = data ?? []
  const loadedCount = data?.length
  const setLearnDifyCount = useSetLearnDifyCount()

  useEffect(() => {
    if (loadedCount !== undefined) setLearnDifyCount(loadedCount)
  }, [loadedCount, setLearnDifyCount])

  const handleHide = () => {
    const sectionRect = sectionRef.current?.getBoundingClientRect()
    const helpTargetRect = document
      .querySelector('[data-learn-dify-help-target]')
      ?.getBoundingClientRect()
    if (sectionRect && helpTargetRect) {
      const sectionCenterX = sectionRect.left + sectionRect.width / 2
      const sectionCenterY = sectionRect.top + sectionRect.height / 2
      const helpCenterX = helpTargetRect.left + helpTargetRect.width / 2
      const helpCenterY = helpTargetRect.top + helpTargetRect.height / 2

      setCollapseTransform(
        `translate3d(${helpCenterX - sectionCenterX}px, ${helpCenterY - sectionCenterY}px, 0) scale(0.08)`,
      )
    } else {
      setCollapseTransform('scale(0.08)')
    }
    setIsClosing(true)
    hideTimeout.start(800, () => {
      onHide?.()
      setIsClosing(false)
      setCollapseTransform(undefined)
    })
  }

  const visibleItems = itemLimit ? learnDifyItems.slice(0, itemLimit) : learnDifyItems

  if (isLoading) return loadingFallback
  if (visibleItems.length === 0) return null

  return (
    <LearnDifySection
      ref={sectionRef}
      className={cn(
        'transition-[opacity,transform] duration-800 ease-in-out',
        isClosing && 'pointer-events-none relative z-50 opacity-20',
        className,
      )}
      style={
        isClosing ? { transform: collapseTransform, transformOrigin: 'center center' } : undefined
      }
      data-step-by-step-tour-target={stepByStepTourTarget}
      heading={title}
      showDescription={showDescription}
      action={
        onHide && (
          <button
            type="button"
            className="flex size-8 shrink-0 touch-manipulation items-center justify-center rounded-lg text-text-tertiary outline-hidden outline-offset-0 outline-state-accent-solid transition-colors hover:bg-state-base-hover hover:text-text-secondary focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-solid motion-reduce:transition-none"
            aria-label={t(($) => $['learnDify.hide'], { ns: 'explore' })}
            onClick={handleHide}
          >
            <span className="i-ri-close-line size-4" aria-hidden="true" />
          </button>
        )
      }
    >
      {visibleItems.map((item) => (
        <LearnDifyItem
          key={item.app_id}
          canCreate={canCreate}
          item={item}
          onCreate={onCreate}
          onTry={onTry}
        />
      ))}
    </LearnDifySection>
  )
}

const DismissibleLearnDify = (props: LearnDifyProps) => {
  const hidden = useLearnDifyHiddenValue()
  const setHidden = useSetLearnDifyHidden()

  if (hidden) return null

  return <LearnDifyContent {...props} onHide={() => setHidden(true)} />
}

const LearnDify = (props: LearnDifyProps) => {
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())

  if (!systemFeatures.enable_learn_app) return null

  if (props.dismissible === false || props.forceVisible) return <LearnDifyContent {...props} />

  return <DismissibleLearnDify {...props} />
}

export default memo(LearnDify)
