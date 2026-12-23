'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { toChunkingMode } from '@/app/components/datasets/dataset-fields'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { useKnowledge } from '@/hooks/use-knowledge'
import { DOC_FORM_TEXT } from '@/models/datasets'
import ActionsMenu from './actions-menu'

type DatasetInfoLayoutProps = {
  expand: boolean
  icon: ReactNode
  name: ReactNode
  detail: ReactNode
  action?: ReactNode
  className?: string
}

function DatasetInfoLayout({
  expand,
  icon,
  name,
  detail,
  action,
  className,
}: DatasetInfoLayoutProps) {
  return (
    <div
      className={cn(
        'relative overflow-hidden rounded-xl',
        expand ? 'p-2' : 'flex items-center justify-center px-1 py-1.5',
        className,
      )}
    >
      <div
        className={cn(
          expand ? 'flex w-full items-start gap-2' : 'flex items-center justify-center',
        )}
      >
        <div className="flex shrink-0 items-center">{icon}</div>
        {expand && (
          <>
            <div className="flex min-w-0 flex-1 flex-col items-start justify-start gap-0.5">
              <div className="flex w-full min-w-0 items-center gap-2 pe-1 system-md-semibold text-text-secondary">
                {name}
              </div>
              <div className="flex w-full min-w-0 items-center gap-2 system-2xs-medium-uppercase text-text-tertiary">
                {detail}
              </div>
            </div>
            <div className="flex size-8 shrink-0 items-center justify-center">{action}</div>
          </>
        )}
      </div>
    </div>
  )
}

export function DatasetInfoSkeleton({ expand }: { expand: boolean }) {
  return (
    <DatasetInfoLayout
      expand={expand}
      icon={<Skeleton className="size-9 rounded-[10px]" />}
      name={<SkeletonText className="w-28 system-md-semibold" />}
      detail={<SkeletonText className="w-20 system-2xs-medium-uppercase" />}
    />
  )
}

type DatasetInfoProps = {
  expand: boolean
}

const DatasetInfo = ({ expand }: DatasetInfoProps) => {
  const { t } = useTranslation(['dataset'])
  const dataset = useDatasetDetailContextWithSelector(
    (state) => state.dataset,
  ) as DatasetDetailWithPartialMembersResponse
  const iconInfo = dataset.icon_info || {
    icon: '📙',
    icon_type: 'emoji',
    icon_background: '#FFF4ED',
    icon_url: '',
  }
  const isExternalProvider = dataset.provider === 'external'
  const chunkingMode = toChunkingMode(dataset.doc_form)
  const { formatIndexingTechniqueAndMethod } = useKnowledge()

  return (
    <DatasetInfoLayout
      expand={expand}
      className={expand ? 'hover:bg-state-base-hover' : undefined}
      icon={
        <>
          <AppIcon size="medium" icon={iconInfo} />
          {!expand && <span className="sr-only">{dataset.name}</span>}
        </>
      }
      name={
        <div className="min-w-0 flex-1 truncate" title={dataset.name}>
          {dataset.name}
        </div>
      }
      detail={
        <>
          {isExternalProvider && (
            <span className="truncate">{t(($) => $.externalTag, { ns: 'dataset' })}</span>
          )}
          {!!(!isExternalProvider && chunkingMode && dataset.indexing_technique) && (
            <>
              <span className="shrink-0 truncate">
                {t(($) => $[`chunkingMode.${DOC_FORM_TEXT[chunkingMode]}`], {
                  ns: 'dataset',
                })}
              </span>
              <span className="min-w-0 truncate">
                {formatIndexingTechniqueAndMethod(
                  dataset.indexing_technique,
                  dataset.retrieval_model_dict?.search_method,
                )}
              </span>
            </>
          )}
        </>
      }
      action={<ActionsMenu expand />}
    />
  )
}
export default memo(DatasetInfo)
