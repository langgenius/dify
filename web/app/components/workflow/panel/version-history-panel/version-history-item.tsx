import type { VersionHistoryContextMenuOptions } from '../../types'
import type { WorkflowVersionListItem } from '@/service/workflow-queries'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import dayjs from 'dayjs'
import { memo, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getWorkflowVersionName } from '@/app/components/workflow/utils/version'
import { WorkflowVersion } from '../../types'
import ActionMenu from './action-menu'

type VersionHistoryItemProps = {
  item: WorkflowVersionListItem
  currentVersion: WorkflowVersionListItem | null
  latestVersionId: string
  onClick: (item: WorkflowVersionListItem) => void
  handleClickActionMenuItem: (operation: VersionHistoryContextMenuOptions) => void
  canImportExportDSL: boolean
  isLast: boolean
  hideActionMenu?: boolean
}

const formatVersion = (
  versionHistory: WorkflowVersionListItem,
  latestVersionId: string,
): string => {
  const { version, id } = versionHistory
  if (version === WorkflowVersion.Draft) return WorkflowVersion.Draft
  if (id === latestVersionId) return WorkflowVersion.Latest
  try {
    const date = new Date(version)
    if (Number.isNaN(date.getTime())) return version

    // format as YYYY-MM-DD HH:mm:ss
    return date.toISOString().slice(0, 19).replace('T', ' ')
  } catch {
    return version
  }
}

function VersionHistoryItem({
  item,
  currentVersion,
  latestVersionId,
  onClick,
  handleClickActionMenuItem,
  canImportExportDSL,
  isLast,
  hideActionMenu,
}: VersionHistoryItemProps) {
  const { t } = useTranslation(['workflowHistory'])
  const [open, setOpen] = useState(false)

  const formatTime = (time: number) => dayjs.unix(time).format('YYYY-MM-DD HH:mm')
  const formattedVersion = formatVersion(item, latestVersionId)
  const isSelected = item.version === currentVersion?.version
  const isDraft = formattedVersion === WorkflowVersion.Draft
  const isLatest = formattedVersion === WorkflowVersion.Latest
  const deployedEnvironments = item.environments || []
  const titleId = useId()
  const didSelectDraftRef = useRef(false)

  useEffect(() => {
    if (!isDraft || didSelectDraftRef.current) return

    didSelectDraftRef.current = true
    onClick(item)
  }, [isDraft, item, onClick])

  const handleClickItem = () => {
    if (isSelected) return
    onClick(item)
  }

  return (
    <div
      className={cn(
        'group relative flex gap-x-1 rounded-lg p-2',
        isSelected ? 'bg-state-accent-active' : 'hover:bg-state-base-hover',
      )}
    >
      <button
        type="button"
        aria-labelledby={titleId}
        aria-current={isSelected ? 'true' : undefined}
        className={cn(
          'absolute inset-0 rounded-lg outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isSelected && 'cursor-default',
        )}
        onClick={handleClickItem}
        onContextMenu={(e) => {
          if (hideActionMenu) return

          e.preventDefault()
          setOpen(true)
        }}
      />
      {!isLast && (
        <div
          aria-hidden
          className="pointer-events-none absolute inset-s-4 top-6 h-[calc(100%-0.75rem)] w-0.5 bg-divider-subtle"
        />
      )}
      <div className="pointer-events-none relative z-1 flex h-5 w-4.5 shrink-0 items-center justify-center">
        <div
          aria-hidden
          className={cn(
            'size-2 rounded-lg border-2',
            isSelected ? 'border-text-accent' : 'border-text-quaternary',
          )}
        />
      </div>
      <div className="pointer-events-none relative z-1 flex grow flex-col gap-y-0.5 overflow-hidden">
        <div className="me-6 flex h-5 items-center gap-x-1">
          <div
            id={titleId}
            className={cn(
              'truncate py-px system-sm-semibold',
              isSelected ? 'text-text-accent' : 'text-text-secondary',
            )}
          >
            {isDraft
              ? t(($) => $['versionHistory.currentDraft'], { ns: 'workflowHistory' })
              : getWorkflowVersionName(
                  item,
                  t(($) => $['versionHistory.defaultName'], { ns: 'workflowHistory' }),
                )}
          </div>
          {isLatest && (
            <Badge tone="accent">
              {t(($) => $['versionHistory.latest'], { ns: 'workflowHistory' })}
            </Badge>
          )}
        </div>
        {!isDraft && (
          <div className="system-xs-regular wrap-break-word text-text-secondary">
            {item.marked_comment || ''}
          </div>
        )}
        {!isDraft && (
          <div className="truncate system-xs-regular text-text-tertiary">
            {`${formatTime(item.created_at)} · ${item.created_by?.name ?? ''}`}
          </div>
        )}
        {!isDraft && deployedEnvironments.length > 0 && (
          <div className="flex w-full flex-wrap content-start items-start gap-x-1 gap-y-2 pt-0.5">
            {deployedEnvironments.map((environment) => (
              <Badge key={environment.id}>{environment.name}</Badge>
            ))}
          </div>
        )}
      </div>
      {/* Action Menu */}
      {!hideActionMenu && !isDraft && (
        <ActionMenu
          workflowId={item.id}
          isShowDelete={!isLatest}
          isNamedVersion={!!item.marked_name}
          canImportExportDSL={canImportExportDSL}
          open={open}
          setOpen={setOpen}
          handleClickActionMenuItem={handleClickActionMenuItem}
        />
      )}
    </div>
  )
}

type VersionHistoryItemSkeletonProps = {
  isDraft: boolean
  isLast: boolean
}

export function VersionHistoryItemSkeleton({ isDraft, isLast }: VersionHistoryItemSkeletonProps) {
  return (
    <div className="relative flex gap-x-1 p-2">
      {!isLast && (
        <div className="absolute inset-s-4 top-6 h-[calc(100%-0.75rem)] w-0.5 bg-divider-subtle" />
      )}
      <div className="flex h-5 w-4.5 shrink-0 items-center justify-center">
        <div className="size-2 rounded-lg border-2 border-text-quaternary" />
      </div>
      <div className="flex grow flex-col gap-y-1">
        <div className="flex h-5 items-center">
          <SkeletonText className="w-2/5 system-sm-semibold" />
        </div>
        {!isDraft && <SkeletonText className="w-3/4 system-xs-regular" />}
      </div>
    </div>
  )
}

export default memo(VersionHistoryItem)
