import type { ReactNode } from 'react'
import type { DeploymentVersion } from '../../utils/version'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import {
  appWorkflowVersionsAtom,
  appWorkflowVersionsErrorAtom,
  appWorkflowVersionsFetchNextPageAtom,
  appWorkflowVersionsHasNextPageAtom,
  appWorkflowVersionsIsFetchingAtom,
  appWorkflowVersionsIsFetchingNextPageAtom,
  appWorkflowVersionsIsLoadingAtom,
} from '../../state'
import { useInfiniteScroll } from './use-infinite-scroll'

function VersionBadge({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex min-w-4 shrink-0 items-center justify-center rounded-[5px] border border-text-accent bg-components-badge-bg-dimm px-1 py-0.5 system-2xs-medium-uppercase text-text-accent">
      {children}
    </span>
  )
}

function VersionTag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex h-4.5 min-w-4.5 items-center justify-center rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1.25 system-2xs-medium text-text-tertiary">
      {children}
    </span>
  )
}

const VersionChoice = memo(
  ({
    version,
    current,
    disabled = false,
    onSelect,
  }: {
    version: DeploymentVersion
    current: boolean
    disabled?: boolean
    onSelect: (version: DeploymentVersion) => void
  }) => {
    const { t } = useTranslation(['deployments'])
    const { t: tWorkflow } = useTranslation(['workflow'])
    const { formatTimeFromNow } = useFormatTimeFromNow()

    return (
      <button
        type="button"
        disabled={current || disabled}
        onClick={() => onSelect(version)}
        className="flex w-full flex-col items-start gap-0.5 rounded-lg p-2 text-start outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:hover:bg-transparent"
      >
        <span className="flex min-w-0 items-center gap-1">
          <span
            className={cn('truncate system-md-medium text-text-secondary', current && 'opacity-50')}
          >
            {version.name}
          </span>
          {version.latest && <VersionBadge>{t(($) => $['overview.chip.latest'])}</VersionBadge>}
          {current && <VersionBadge>{t(($) => $['studio.current'])}</VersionBadge>}
        </span>
        {version.description && (
          <span className="line-clamp-3 system-xs-regular text-text-tertiary">
            {version.description}
          </span>
        )}
        {version.publishedAt !== undefined && version.publishedBy && (
          <span className={cn('system-xs-regular text-text-tertiary', current && 'opacity-50')}>
            {tWorkflow(($) => $['common.publishedBy'], {
              time: formatTimeFromNow(version.publishedAt),
              author: version.publishedBy,
            })}
          </span>
        )}
        {version.tags && version.tags.length > 0 && (
          <span className="flex flex-wrap items-center gap-1 pt-1">
            {version.tags.map((tag) => (
              <VersionTag key={tag}>{tag}</VersionTag>
            ))}
          </span>
        )}
      </button>
    )
  },
)
VersionChoice.displayName = 'VersionChoice'

const VersionChoices = memo(
  ({
    currentVersionId,
    disabled,
    onSelect,
    versions,
  }: {
    currentVersionId?: string
    disabled: boolean
    onSelect: (version: DeploymentVersion) => void
    versions: DeploymentVersion[]
  }) => {
    return versions.map((version) => (
      <VersionChoice
        key={version.id}
        version={version}
        current={version.id === currentVersionId}
        disabled={disabled}
        onSelect={onSelect}
      />
    ))
  },
)
VersionChoices.displayName = 'VersionChoices'

export function VersionList({
  className,
  currentVersionId,
  disabled = false,
  label,
  publishHref,
  onSelect,
}: {
  className?: string
  currentVersionId?: string
  disabled?: boolean
  label: string
  publishHref?: string
  onSelect: (version: DeploymentVersion) => void
}) {
  const { t: tCommon } = useTranslation(['common'])
  const { t } = useTranslation(['deployments'])
  const versions = useAtomValue(appWorkflowVersionsAtom)
  const versionsError = useAtomValue(appWorkflowVersionsErrorAtom)
  const fetchNextPage = useAtomValue(appWorkflowVersionsFetchNextPageAtom)
  const hasNextPage = useAtomValue(appWorkflowVersionsHasNextPageAtom)
  const isFetching = useAtomValue(appWorkflowVersionsIsFetchingAtom)
  const isFetchingNextPage = useAtomValue(appWorkflowVersionsIsFetchingNextPageAtom)
  const isLoading = useAtomValue(appWorkflowVersionsIsLoadingAtom)
  const { rootRef, sentinelRef } = useInfiniteScroll<HTMLDivElement>({
    error: versionsError,
    fetchNextPage,
    hasNextPage,
    isFetching,
    isFetchingNextPage,
    isLoading,
  })

  return (
    <ScrollArea className="relative min-h-0 flex-1 overflow-hidden">
      <ScrollAreaViewport
        ref={rootRef}
        aria-label={label}
        className="max-h-full max-w-full overscroll-contain"
        role="region"
        style={{ overflowX: 'hidden' }}
      >
        <ScrollAreaContent
          className={cn('h-full w-full max-w-full', className)}
          style={{ minWidth: 0 }}
        >
          <div className="flex flex-col gap-px">
            <VersionChoices
              currentVersionId={currentVersionId}
              disabled={disabled}
              onSelect={onSelect}
              versions={versions}
            />
          </div>
          {isLoading && <LoadingPlaceholder className="h-full" />}
          {!isLoading && versionsError && versions.length === 0 && (
            <div className="flex h-full flex-col items-center justify-center px-2 py-6">
              <p role="alert" className="text-center system-xs-regular text-text-tertiary">
                {tCommon(($) => $.error)}
              </p>
            </div>
          )}
          {!isLoading && !versionsError && versions.length === 0 && (
            <div className="flex h-full flex-col items-center justify-center gap-2 px-2 py-6">
              <p className="text-center system-sm-regular text-text-tertiary">
                {t(($) => $['studio.accessPoint.noPublishedTitle'])}
              </p>
              {publishHref && (
                <Link
                  href={publishHref}
                  className={cn(buttonVariants({ size: 'medium' }), 'flex items-center gap-1')}
                >
                  {t(($) => $['studio.accessPoint.goToPublish'])}
                  <span aria-hidden className="i-ri-arrow-right-line size-4" />
                </Link>
              )}
            </div>
          )}
          {isFetchingNextPage && versions.length > 0 && <LoadingPlaceholder className="h-8" />}
          <div ref={sentinelRef} aria-hidden className="h-px" />
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )
}
