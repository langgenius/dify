'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryParam } from './filter'
import type { AnnotationReplyConfig } from '@/models/debug'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Pagination } from '@langgenius/dify-ui/pagination'
import { Switch } from '@langgenius/dify-ui/switch'
import { RiEqualizer2Line } from '@remixicon/react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import * as React from 'react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ConfigParamModal from '@/app/components/base/features/new-feature-panel/annotation-reply/config-param-modal'
import AnnotationFullContent from '@/app/components/billing/annotation-full/modal'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { toast } from '@/app/notifications'
import { ANNOTATION_DEFAULT, APP_PAGE_LIMIT } from '@/config'
import { useDocLink } from '@/context/i18n'
import { consoleClient, consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { sleep } from '@/utils'
import { getErrorMessage } from '@/utils/error-message'
import PageTitle from '../log-annotation/page-title'
import Filter from './filter'
import HeaderOpts from './header-opts'
import { List } from './list'
import { AnnotationEnableStatus, JobStatus } from './type'

type AnnotationProps = {
  appDetail: AppDetailWithSite
}

function Annotation({ appDetail }: AnnotationProps) {
  const { t } = useTranslation(['appAnnotation', 'common'])
  const docLink = useDocLink()
  const [isShowEdit, setIsShowEdit] = useState(false)
  const queryClient = useQueryClient()
  const [isChatApp] = useState(appDetail.mode !== 'completion')
  const [controlRefreshSwitch, setControlRefreshSwitch] = useState(() => Date.now())
  const { data: annotationQuota } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (data) => getCountQuota(data.annotation_quota_limit),
    }),
  )
  const isAnnotationQuotaUnavailable = annotationQuota === undefined
  const isAnnotationFull = annotationQuota !== undefined && isQuotaReached(annotationQuota)
  const [isShowAnnotationFullModal, setIsShowAnnotationFullModal] = useState(false)
  const [queryParams, setQueryParams] = useState<QueryParam>({})
  const [currPage, setCurrPage] = useState(0)
  const [limit, setLimit] = useState(APP_PAGE_LIMIT)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const debouncedQueryParams = useDebounce(queryParams, { wait: 500 })

  const annotationSettingInput = { params: { app_id: appDetail.id } }
  const { data: annotationConfig } = useQuery(
    consoleQuery.apps.byAppId.annotationSetting.get.queryOptions({
      input: annotationSettingInput,
      enabled: isChatApp,
      // The app editor saves these settings without touching this cache, so reload on every visit.
      staleTime: 0,
      select: (data) => data as AnnotationReplyConfig,
    }),
  )
  // Reloads after a settings change are reported by their callers.
  const fetchAnnotationConfig = async () => {
    const res = await queryClient.query(
      consoleQuery.apps.byAppId.annotationSetting.get.queryOptions({
        input: annotationSettingInput,
        meta: { errorToast: false },
        staleTime: 0,
      }),
    )
    return (res as AnnotationReplyConfig).id
  }

  const {
    data: annotationPage,
    isFetching: isLoading,
    isPlaceholderData,
  } = useQuery(
    consoleQuery.apps.byAppId.annotations.get.queryOptions({
      input: {
        params: { app_id: appDetail.id },
        query: { page: currPage + 1, limit, keyword: debouncedQueryParams.keyword || '' },
      },
      // Annotations can change outside this client (service API, other sessions), so reload on every visit.
      staleTime: 0,
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.annotations.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )
  const list = annotationPage?.data ?? []
  const total = annotationPage?.total ?? 0
  const totalPages = total ? Math.max(Math.ceil(total / limit), 1) : 1
  // A removal can empty the last page; show the new last page instead.
  // Wait for the fetch so a stale cached total cannot hide a page that has rows again.
  if (annotationPage && !isPlaceholderData && !isLoading && currPage + 1 > totalPages)
    setCurrPage(totalPages - 1)

  // Bulk deletes and CSV imports have no cache policy, so the list and export are refreshed here.
  const invalidateAnnotations = () =>
    invalidateQueryKeys(queryClient, [
      consoleQuery.apps.byAppId.annotations.key({
        input: { params: { app_id: appDetail.id } },
      }),
    ])

  const ensureJobCompleted = async (jobId: string, status: AnnotationEnableStatus) => {
    while (true) {
      const res = await consoleClient.apps.byAppId.annotationReply.byAction.status.byJobId.get({
        params: { app_id: appDetail.id, action: status, job_id: jobId },
      })
      if (res.job_status === JobStatus.completed) break
      if (res.job_status === JobStatus.error) {
        throw new Error(res.error_msg || t(($) => $['api.actionFailed'], { ns: 'common' }))
      }
      await sleep(2000)
    }
  }

  const handleBatchDelete = async () => {
    try {
      await consoleClient.apps.byAppId.annotations.delete({
        params: { app_id: appDetail.id },
        query: { annotation_id: selectedIds },
      })
      void invalidateAnnotations()
      setSelectedIds([])
    } catch (e: any) {
      toast.error(e.message || t(($) => $['api.actionFailed'], { ns: 'common' }))
      throw e
    }
  }

  useEffect(() => {
    if (!isShowEdit) setControlRefreshSwitch(Date.now())
  }, [isShowEdit])

  return (
    <div className="flex h-full flex-col">
      <PageTitle
        title={t(($) => $.title, { ns: 'appAnnotation' })}
        description={t(($) => $['noData.description'], { ns: 'appAnnotation' })}
        learnMoreHref={docLink('/use-dify/monitor/annotation-reply')}
        learnMoreLabel={t(($) => $['operation.learnMore'], { ns: 'common' })}
      />
      <div className="relative flex min-h-0 flex-1 flex-col py-4">
        <Filter appId={appDetail.id} queryParams={queryParams} setQueryParams={setQueryParams}>
          <div className="flex items-center space-x-2">
            {isChatApp && (
              <>
                <div
                  className={cn(
                    !annotationConfig?.enabled && 'pe-2',
                    'flex h-7 items-center space-x-1 rounded-lg border border-components-panel-border bg-components-panel-bg-blur ps-2',
                  )}
                >
                  <span
                    aria-hidden
                    className="i-custom-vender-solid-communication-message-fast size-4 text-util-colors-indigo-indigo-600"
                  />
                  <div className="system-sm-medium text-text-primary">
                    {t(($) => $.name, { ns: 'appAnnotation' })}
                  </div>
                  <Switch
                    key={controlRefreshSwitch}
                    checked={annotationConfig?.enabled ?? false}
                    disabled={!annotationConfig?.enabled && isAnnotationQuotaUnavailable}
                    size="md"
                    onCheckedChange={async (value) => {
                      if (value) {
                        if (isAnnotationQuotaUnavailable) return
                        if (isAnnotationFull) {
                          setIsShowAnnotationFullModal(true)
                          setControlRefreshSwitch(Date.now())
                          return
                        }
                        setIsShowEdit(true)
                      } else {
                        try {
                          const { job_id: jobId } =
                            await consoleClient.apps.byAppId.annotationReply.byAction.post({
                              params: {
                                app_id: appDetail.id,
                                action: AnnotationEnableStatus.disable,
                              },
                              body: {
                                score_threshold:
                                  annotationConfig?.score_threshold ??
                                  ANNOTATION_DEFAULT.score_threshold,
                                // Disabling does not use the embedding model; the API still requires the fields.
                                embedding_provider_name:
                                  annotationConfig?.embedding_model?.embedding_provider_name ?? '',
                                embedding_model_name:
                                  annotationConfig?.embedding_model?.embedding_model_name ?? '',
                              },
                            })
                          await ensureJobCompleted(jobId, AnnotationEnableStatus.disable)
                          await fetchAnnotationConfig()
                        } catch (error) {
                          toast.error(
                            getErrorMessage(error) ||
                              t(($) => $['api.actionFailed'], { ns: 'common' }),
                          )
                        }
                      }
                    }}
                  ></Switch>
                  {annotationConfig?.enabled && (
                    <div className="flex items-center ps-1.5 pe-1">
                      <div className="me-1 h-3.5 w-px shrink-0 bg-divider-subtle"></div>
                      <IconButton
                        aria-label={t(($) => $['initSetup.configTitle'], {
                          ns: 'appAnnotation',
                        })}
                        onClick={() => setIsShowEdit(true)}
                      >
                        <RiEqualizer2Line
                          aria-hidden="true"
                          className="size-4 text-text-tertiary"
                        />
                      </IconButton>
                    </div>
                  )}
                </div>
                <div className="mx-3 h-3.5 w-px shrink-0 bg-divider-regular"></div>
              </>
            )}

            <HeaderOpts
              appId={appDetail.id}
              onAdded={() => {
                void invalidateAnnotations()
              }}
            />
          </div>
        </Filter>
        <List
          isLoading={isLoading}
          isPlaceholderData={isPlaceholderData}
          appId={appDetail.id}
          list={list}
          selectedIds={selectedIds}
          onSelectedIdsChange={setSelectedIds}
          onBatchDelete={handleBatchDelete}
        />
        {/* Show Pagination only if the total is more than the limit */}
        {total && total > APP_PAGE_LIMIT ? (
          <Pagination
            page={currPage + 1}
            totalPages={totalPages}
            onPageChange={(page) => setCurrPage(page - 1)}
            labels={{
              previous: t(($) => $['pagination.previous'], { ns: 'common' }),
              next: t(($) => $['pagination.next'], { ns: 'common' }),
              editPageNumber: (page, totalPages) =>
                t(($) => $['pagination.editPageNumber'], { ns: 'common', page, totalPages }),
              pageNumberInput: t(($) => $['pagination.pageNumber'], { ns: 'common' }),
            }}
            pageSize={{
              value: limit,
              options: [10, 25, 50],
              onValueChange: setLimit,
              label: t(($) => $['pagination.perPage'], { ns: 'common' }),
              ariaLabel: t(($) => $['pagination.perPage'], { ns: 'common' }),
            }}
          />
        ) : null}

        {isShowEdit && (
          <ConfigParamModal
            appId={appDetail.id}
            isShow
            isInit={!annotationConfig?.enabled}
            onHide={() => {
              setIsShowEdit(false)
            }}
            onSave={async (embeddingModel, score) => {
              if (
                embeddingModel.embedding_model_name !==
                  annotationConfig?.embedding_model?.embedding_model_name ||
                embeddingModel.embedding_provider_name !==
                  annotationConfig?.embedding_model?.embedding_provider_name
              ) {
                const { job_id: jobId } =
                  await consoleClient.apps.byAppId.annotationReply.byAction.post({
                    params: { app_id: appDetail.id, action: AnnotationEnableStatus.enable },
                    body: {
                      score_threshold: score,
                      embedding_provider_name: embeddingModel.embedding_provider_name,
                      embedding_model_name: embeddingModel.embedding_model_name,
                    },
                  })
                await ensureJobCompleted(jobId, AnnotationEnableStatus.enable)
              }
              const annotationId = await fetchAnnotationConfig()
              if (score !== annotationConfig?.score_threshold)
                await consoleClient.apps.byAppId.annotationSettings.byAnnotationSettingId.post({
                  params: { app_id: appDetail.id, annotation_setting_id: annotationId! },
                  body: { score_threshold: score },
                })

              await fetchAnnotationConfig()
              toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
              setIsShowEdit(false)
            }}
            annotationConfig={annotationConfig!}
          />
        )}
        <Dialog open={isShowAnnotationFullModal} onOpenChange={setIsShowAnnotationFullModal}>
          <AnnotationFullContent />
        </Dialog>
      </div>
    </div>
  )
}
export default React.memo(Annotation)
