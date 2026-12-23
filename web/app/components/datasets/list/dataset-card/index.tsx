'use client'

import type { DatasetCardItem } from './types'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CardStatus } from '@/app/components/base/card-status'
import {
  ResourceCard,
  ResourceCardButton,
  ResourceCardDescription,
  ResourceCardLink,
  ResourceCardTags,
} from '@/app/components/base/resource-card'
import { getDefaultDocumentListQuery } from '@/app/components/datasets/documents/status-filter'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { TagSelector } from '@/features/tag-management/tag-selector'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import {
  getDatasetACLCapabilities,
  hasOnlyDatasetPreviewPermission,
  hasPermission,
} from '@/utils/permission'
import RenameDatasetModal from '../../rename-modal'
import DatasetCardFooter from './components/dataset-card-footer'
import DatasetCardHeader from './components/dataset-card-header'
import OperationsMenu from './components/operations-menu'
import { useDatasetCardActions } from './hooks/use-dataset-card-actions'

const EXTERNAL_PROVIDER = 'external'

type DatasetCardProps = {
  dataset: DatasetCardItem
  onSuccess?: () => void
  onDelete: (item: HTMLLIElement | null) => void
  onOpenTagManagement?: () => void
  stepByStepTourActionMenuHighlightPart?: string
  stepByStepTourActionMenuOpen?: boolean
  stepByStepTourCardTarget?: string
}

const DatasetCard = ({
  dataset,
  onSuccess,
  onDelete,
  onOpenTagManagement = () => {},
  stepByStepTourActionMenuHighlightPart,
  stepByStepTourActionMenuOpen,
  stepByStepTourCardTarget,
}: DatasetCardProps) => {
  const itemRef = useRef<HTMLLIElement>(null)
  const { t } = useTranslation(['app', 'dataset'])
  const nameId = useId()
  const statusId = useId()
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)

  const [renameOpen, setRenameOpen] = useState(false)
  const { openAccessConfig, handleExportPipeline } = useDatasetCardActions({ dataset })

  const isExternalProvider = dataset.provider === EXTERNAL_PROVIDER
  const isPipelineUnpublished = useMemo(() => {
    return dataset.runtime_mode === 'rag_pipeline' && !dataset.is_published
  }, [dataset.runtime_mode, dataset.is_published])
  const isPreviewOnly = hasOnlyDatasetPreviewPermission(dataset.permission_keys)
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(dataset.permission_keys, {
        currentUserId,
        resourceMaintainer: dataset.maintainer ?? undefined,
        workspacePermissionKeys,
      }),
    [dataset.maintainer, dataset.permission_keys, currentUserId, workspacePermissionKeys],
  )
  const canManageAppTags = hasPermission(workspacePermissionKeys, 'dataset.tag.manage')
  const canBindOrUnbindTags = !isPreviewOnly && (canManageAppTags || datasetACLCapabilities.canEdit)

  const showPreviewOnlyAccessWarning = () => {
    toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
  }

  const href = isExternalProvider
    ? datasetACLCapabilities.canRetrievalRecall
      ? `/datasets/${dataset.id}/hitTesting`
      : `/datasets/${dataset.id}/settings`
    : isPipelineUnpublished
      ? `/datasets/${dataset.id}/pipeline`
      : `/datasets/${dataset.id}/documents`

  const intentHandlers = usePrefetchOnIntent({
    href,
    enabled: !isPreviewOnly && Boolean(dataset.id),
    getQueries: () => [
      consoleQuery.datasets.byDatasetId.get.queryOptions({
        input: { params: { dataset_id: dataset.id } },
      }),
      ...(isExternalProvider && datasetACLCapabilities.canRetrievalRecall
        ? [
            consoleQuery.datasets.byDatasetId.queries.get.queryOptions({
              input: { params: { dataset_id: dataset.id }, query: { limit: 10, page: 1 } },
            }),
          ]
        : []),
      ...(!isExternalProvider && !isPipelineUnpublished
        ? [
            consoleQuery.datasets.byDatasetId.documents.get.queryOptions({
              input: {
                params: { dataset_id: dataset.id },
                query: getDefaultDocumentListQuery(),
              },
            }),
          ]
        : []),
    ],
  })

  const describedBy = dataset.embedding_available ? undefined : statusId

  const content = (
    <>
      <DatasetCardHeader dataset={dataset} nameId={nameId} />
      <ResourceCardDescription>{dataset.description}</ResourceCardDescription>
    </>
  )

  return (
    <ResourceCard
      ref={itemRef}
      interactive={!isPreviewOnly}
      dimmed={!dataset.embedding_available}
      className={isPreviewOnly ? 'opacity-60' : undefined}
      data-disable-nprogress={true}
      data-step-by-step-tour-target={stepByStepTourCardTarget}
    >
      {isPreviewOnly ? (
        <ResourceCardButton
          aria-labelledby={nameId}
          aria-describedby={describedBy}
          className="cursor-not-allowed"
          onClick={showPreviewOnlyAccessWarning}
        >
          {content}
        </ResourceCardButton>
      ) : (
        <ResourceCardLink
          render={<Link href={href} />}
          aria-labelledby={nameId}
          aria-describedby={describedBy}
          {...intentHandlers}
        >
          {content}
        </ResourceCardLink>
      )}
      {!dataset.embedding_available && (
        <CardStatus id={statusId}>
          {t(($) => $['cornerLabel.unavailable'], { ns: 'dataset' })}
        </CardStatus>
      )}
      {!isPreviewOnly && (
        <OperationsMenu
          dataset={dataset}
          openRenameModal={() => setRenameOpen(true)}
          handleExportPipeline={handleExportPipeline}
          onDelete={() => onDelete(itemRef.current)}
          openAccessConfig={openAccessConfig}
          stepByStepTourHighlightPart={stepByStepTourActionMenuHighlightPart}
          stepByStepTourOpen={stepByStepTourActionMenuOpen}
        />
      )}
      <ResourceCardTags>
        <TagSelector
          type="knowledge"
          targetId={dataset.id}
          contextLabel={dataset.name}
          value={dataset.tags}
          onOpenTagManagement={onOpenTagManagement}
          onTagsChange={onSuccess}
          canBindOrUnbindTags={canBindOrUnbindTags}
        />
      </ResourceCardTags>
      <DatasetCardFooter dataset={dataset} />
      <RenameDatasetModal
        dataset={dataset}
        open={renameOpen}
        onOpenChange={setRenameOpen}
        onSuccess={onSuccess}
      />
    </ResourceCard>
  )
}

export default DatasetCard
