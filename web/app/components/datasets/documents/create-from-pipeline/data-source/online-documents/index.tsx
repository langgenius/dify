import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { DataSourceNotionPageMap, DataSourceNotionWorkspace } from '@/models/common'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useShallow } from 'zustand/react/shallow'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import SearchInput from '@/app/components/base/notion-page-selector/search-input'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import Header from '../base/header'
import { useDataSourceStore, useDataSourceStoreWithSelector } from '../store'
import PageSelector from './page-selector'
import { DatasourceNodeError, onlineDocumentsQueryOptions } from './query'
import Title from './title'

const getPagesMap = (workspaces: DataSourceNotionWorkspace[] = []) => {
  const pagesMap: DataSourceNotionPageMap = {}
  for (const { pages, workspace_id } of workspaces)
    for (const page of pages) pagesMap[page.page_id] = { ...page, workspace_id }
  return pagesMap
}

type OnlineDocumentsProps = {
  nodeId: string
  nodeData: DataSourceNodeType
  onCredentialChange: (credentialId: string) => void
  isInPipeline?: boolean
  supportBatchUpload?: boolean
}

const OnlineDocuments = ({
  nodeId,
  nodeData,
  isInPipeline = false,
  supportBatchUpload = true,
  onCredentialChange,
}: OnlineDocumentsProps) => {
  const { t } = useTranslation(['common', 'datasetPipeline'])
  const docLink = useDocLink()
  const pipelineId = useDatasetDetailContextWithSelector((s) => s.dataset?.pipeline_id)
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const { searchValue, selectedPagesId, currentCredentialId } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      searchValue: state.searchValue,
      selectedPagesId: state.selectedPagesId,
      currentCredentialId: state.currentCredentialId,
    })),
  )

  const credentialsQuery = useQuery(
    consoleQuery.auth.plugin.datasource.byProviderId.get.queryOptions({
      input: { params: { provider_id: `${nodeData.plugin_id}/${nodeData.provider_name}` } },
      meta: { errorToast: false },
    }),
  )
  const credentials = credentialsQuery.data?.result

  const dataSourceStore = useDataSourceStore()

  const documentsQuery = useQuery(
    onlineDocumentsQueryOptions({
      pipelineId,
      nodeId,
      isInPipeline,
      parameters: nodeData.datasource_parameters,
      credentialId: currentCredentialId,
    }),
  )
  const documents = documentsQuery.data
  const failedQuery = credentialsQuery.isLoadingError
    ? credentialsQuery
    : documentsQuery.isError
      ? documentsQuery
      : undefined
  const errorMessage = useRequestErrorMessage(
    failedQuery?.error,
    failedQuery?.error instanceof DatasourceNodeError ? failedQuery.error.message : undefined,
  )
  const pagesMap = useMemo(() => getPagesMap(documents), [documents])

  const handleSearchValueChange = useCallback(
    (value: string) => {
      const { setSearchValue } = dataSourceStore.getState()
      setSearchValue(value)
    },
    [dataSourceStore],
  )

  const handleSelectPages = useCallback(
    (newSelectedPagesId: Set<string>) => {
      const { setSelectedPagesId, setOnlineDocuments } = dataSourceStore.getState()
      const selectedPages = Array.from(newSelectedPagesId).flatMap(
        (pageId) => pagesMap[pageId] ?? [],
      )
      setSelectedPagesId(new Set(Array.from(newSelectedPagesId)))
      setOnlineDocuments(selectedPages)
    },
    [dataSourceStore, pagesMap],
  )

  const handlePreviewPage = useCallback(
    (previewPageId: string) => {
      const { setCurrentDocument } = dataSourceStore.getState()
      setCurrentDocument(pagesMap[previewPageId])
    },
    [pagesMap, dataSourceStore],
  )

  const handleSetting = useCallback(() => {
    setSettingsDestination('data-source')
  }, [setSettingsDestination])

  return (
    <div className="flex flex-col gap-y-2">
      <Header
        docTitle="Docs"
        docLink={docLink('/use-dify/knowledge/knowledge-pipeline/authorize-data-source')}
        onClickConfiguration={handleSetting}
        pluginName={nodeData.datasource_label}
        currentCredentialId={currentCredentialId}
        onCredentialChange={onCredentialChange}
        credentials={credentials ?? []}
      />
      <div className="rounded-xl border border-components-panel-border bg-background-default-subtle">
        <div className="flex items-center gap-x-2 rounded-t-xl border-b border-b-divider-regular bg-components-panel-bg p-1 ps-3">
          <div className="flex grow items-center">
            <Title name={nodeData.datasource_label} />
          </div>
          <SearchInput value={searchValue} onChange={handleSearchValueChange} />
        </div>
        <div className="overflow-hidden rounded-b-xl">
          {failedQuery && (
            <div
              className={cn(
                'flex items-center gap-3 px-4',
                // Pages that are already listed stay below the error.
                documents?.length
                  ? 'justify-between border-b border-divider-subtle py-2'
                  : 'h-74 flex-col justify-center text-center',
              )}
            >
              <p role="alert" className="system-sm-regular text-text-secondary">
                {errorMessage}
              </p>
              <Button
                size="sm"
                loading={failedQuery.isFetching}
                onClick={() => void failedQuery.refetch()}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          )}
          {documents?.length ? (
            <PageSelector
              key={`${currentCredentialId}:${supportBatchUpload ? 'multiple' : 'single'}`}
              checkedIds={selectedPagesId}
              disabledValue={new Set()}
              searchValue={searchValue}
              list={documents[0]!.pages}
              pagesMap={pagesMap}
              onSelect={handleSelectPages}
              canPreview={!isInPipeline}
              onPreview={handlePreviewPage}
              isMultipleChoice={supportBatchUpload}
            />
          ) : (
            !failedQuery && (
              <div className="flex h-74 items-center justify-center">
                {credentials?.length === 0 && !currentCredentialId ? (
                  <Button size="sm" onClick={handleSetting}>
                    {t(($) => $.configurationTip, {
                      ns: 'datasetPipeline',
                      pluginName: nodeData.datasource_label,
                    })}
                  </Button>
                ) : documents ? (
                  <p className="text-[13px] text-text-tertiary">
                    {t(($) => $.noData, { ns: 'common' })}
                  </p>
                ) : (
                  <LoadingPlaceholder className="h-full" />
                )}
              </div>
            )
          )}
        </div>
      </div>
    </div>
  )
}

export default OnlineDocuments
