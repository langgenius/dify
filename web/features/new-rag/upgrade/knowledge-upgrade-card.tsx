'use client'

import type { KnowledgeUpgrade } from './knowledge-upgrade-context-value'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { CardStatus } from '@/app/components/base/card-status'
import {
  ResourceCard,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardLink,
  ResourceCardStat,
  ResourceCardTags,
} from '@/app/components/base/resource-card'
import DatasetCardHeader from '@/app/components/datasets/list/dataset-card/components/dataset-card-header'
import { toast } from '@/app/notifications'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { newKnowledgeOverviewPath } from '../routes'

const UPGRADE_POLL_INTERVAL = 2_000

const isActiveUpgrade = (status: KnowledgeUpgrade['job']['status']) =>
  status === 'queued' || status === 'running'

export function KnowledgeUpgradeCard({
  upgrade,
  highlighted = false,
  onSucceeded,
  onSettled,
}: {
  upgrade: KnowledgeUpgrade
  highlighted?: boolean
  onSucceeded?: (controlSpaceId: string) => void
  onSettled?: (upgrade: KnowledgeUpgrade) => void
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeUpgrade'])
  const { t: tCommon } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const { canRetry, dataset } = upgrade
  const jobInput = {
    params: {
      dataset_id: upgrade.job.old_dataset_id,
      job_id: upgrade.job.id,
    },
  }
  const jobQueryOptions =
    consoleQuery.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.get.queryOptions({
      input: jobInput,
    })
  const retryMutation = useMutation(
    consoleQuery.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.post.mutationOptions(),
  )
  const { data: job } = useQuery({
    ...jobQueryOptions,
    enabled: isActiveUpgrade(upgrade.job.status) || retryMutation.isSuccess,
    initialData: upgrade.job,
    refetchInterval: (query) =>
      query.state.data && isActiveUpgrade(query.state.data.status) ? UPGRADE_POLL_INTERVAL : false,
  })
  const resetRetryMutation = retryMutation.reset
  const previousStatusRef = useRef(job.status)

  useEffect(() => {
    const previousStatus = previousStatusRef.current
    previousStatusRef.current = job.status
    if (!isActiveUpgrade(previousStatus) || isActiveUpgrade(job.status)) return

    resetRetryMutation()
    onSettled?.({ canRetry: job.status === 'failed', dataset, job })
    const keysToInvalidate = [
      consoleQuery.datasets.get.key(),
      consoleQuery.datasets.knowledgeFsUpgradeJobs.get.key(),
    ]
    if (job.status === 'succeeded') {
      if (job.new_control_space_id) onSucceeded?.(job.new_control_space_id)
      toast.success(
        t(($) => $['upgrade.completeTitle'], { ns: 'knowledgeUpgrade' }),
        {
          description: t(($) => $['upgrade.completeDescription'], {
            ns: 'knowledgeUpgrade',
            name: dataset.name,
          }),
        },
      )
      keysToInvalidate.push(consoleQuery.knowledgeFs.spaces.get.key())
      void invalidateQueryKeys(queryClient, keysToInvalidate)
      return
    }
    void invalidateQueryKeys(queryClient, keysToInvalidate)

    toast.error(
      t(($) => $['upgrade.failedTitle'], { ns: 'knowledgeUpgrade' }),
      {
        description: t(($) => $['upgrade.failedToastDescription'], {
          ns: 'knowledgeUpgrade',
          name: dataset.name,
        }),
      },
    )
  }, [dataset, job, onSettled, onSucceeded, queryClient, resetRetryMutation, t])

  const active = isActiveUpgrade(job.status)
  const failed = job.status === 'failed'
  const succeeded = job.status === 'succeeded'
  const totalDocuments = job.total_documents || dataset.document_count
  const totalSources = job.total_sources
  const failureMessage = job.last_error_message || job.last_error_code
  const documentsProgress = active ? `${job.completed_documents}/${totalDocuments}` : totalDocuments
  const sourcesProgress = active ? `${job.completed_sources}/${totalSources}` : totalSources
  const headline = (
    <>
      <DatasetCardHeader
        dataset={dataset}
        nameTitle={succeeded && job.new_control_space_id ? undefined : dataset.name}
      />
      <ResourceCardDescription>
        {failed
          ? failureMessage || t(($) => $['upgrade.failedDescription'], { ns: 'knowledgeUpgrade' })
          : dataset.description}
      </ResourceCardDescription>
    </>
  )

  return (
    <ResourceCard interactive={false} dimmed={active || failed} highlighted={highlighted}>
      {succeeded && job.new_control_space_id ? (
        <ResourceCardLink
          render={<Link href={newKnowledgeOverviewPath(job.new_control_space_id)} />}
          aria-label={dataset.name}
        >
          {headline}
        </ResourceCardLink>
      ) : (
        headline
      )}
      {(active || failed) && (
        <CardStatus
          tone={active ? 'accent' : 'destructive'}
          icon={
            active ? (
              <span
                aria-hidden
                className="i-ri-loader-2-line size-3 animate-spin motion-reduce:animate-none"
              />
            ) : undefined
          }
        >
          {active
            ? t(($) => $['upgrade.statusUpgrading'], { ns: 'knowledgeUpgrade' })
            : t(($) => $['upgrade.statusFailed'], { ns: 'knowledgeUpgrade' })}
        </CardStatus>
      )}
      <ResourceCardTags className="gap-1 overflow-hidden px-1 pt-1">
        {dataset.tags.slice(0, 3).map((tag) => (
          <Badge key={tag.id}>{tag.name}</Badge>
        ))}
      </ResourceCardTags>
      <ResourceCardFooter className="gap-3">
        <ResourceCardStat
          icon="i-ri-file-text-fill"
          aria-label={`${t(($) => $.documents)}: ${documentsProgress}`}
        >
          {documentsProgress}
        </ResourceCardStat>
        <ResourceCardStat
          icon="i-ri-database-2-fill"
          aria-label={`${t(($) => $.sources)}: ${sourcesProgress}`}
        >
          {sourcesProgress}
        </ResourceCardStat>
        <ResourceCardFooterSeparator className="text-divider-deep">/</ResourceCardFooterSeparator>
        <ResourceCardFooterText>
          {active
            ? t(($) => $['upgrade.migratingDocuments'], { ns: 'knowledgeUpgrade' })
            : failed
              ? t(($) => $['upgrade.justNow'], { ns: 'knowledgeUpgrade' })
              : t(($) => $['upgrade.upgradedJustNow'], { ns: 'knowledgeUpgrade' })}
        </ResourceCardFooterText>
      </ResourceCardFooter>
      {failed && (
        <div className="absolute inset-x-0 bottom-0 flex h-14 items-end justify-end gap-1 bg-linear-to-b from-transparent to-components-card-bg p-2">
          {canRetry && (
            <Button
              size="sm"
              loading={retryMutation.isPending}
              onClick={() => retryMutation.mutate(jobInput)}
            >
              {tCommon(($) => $['operation.retry'])}
            </Button>
          )}
          <a
            href="mailto:support@dify.ai"
            className={buttonVariants({ variant: 'secondary-accent', size: 'sm' })}
          >
            {t(($) => $['upgrade.contactSupport'], { ns: 'knowledgeUpgrade' })}
          </a>
        </div>
      )}
    </ResourceCard>
  )
}
