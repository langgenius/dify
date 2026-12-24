import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { OnlineDriveFile } from '@/models/pipeline'
import type { DataSourceNodeCompletedResponse, DataSourceNodeErrorResponse } from '@/types/pipeline'
import { useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useQueryState } from 'nuqs'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { useShallow } from 'zustand/react/shallow'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { toast } from '@/app/notifications'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { useDocLink } from '@/context/i18n'
import { DatasourceType, OnlineDriveFileType } from '@/models/pipeline'
import { consoleQuery } from '@/service/console'
import Header from '../base/header'
import { runDatasourceNode } from '../run-datasource-node'
import { useDataSourceStore, useDataSourceStoreWithSelector } from '../store'
import FileList from './file-list'
import { convertOnlineDriveData } from './utils'

type OnlineDriveProps = {
  nodeId: string
  nodeData: DataSourceNodeType
  onCredentialChange: (credentialId: string) => void
  isInPipeline?: boolean
  supportBatchUpload?: boolean
}

const OnlineDrive = ({
  nodeId,
  nodeData,
  isInPipeline = false,
  supportBatchUpload = true,
  onCredentialChange,
}: OnlineDriveProps) => {
  const docLink = useDocLink()
  const lastHandledRequestRef = useRef<{
    nextPageParameters: Record<string, unknown>
    prefix: string[]
    bucket: string
    currentCredentialId: string
  } | null>(null)
  const pipelineId = useDatasetDetailContextWithSelector((s) => s.dataset?.pipeline_id)
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const {
    nextPageParameters,
    breadcrumbs,
    prefix,
    keywords,
    bucket,
    selectedFileIds,
    onlineDriveFileList,
    currentCredentialId,
  } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      nextPageParameters: state.nextPageParameters,
      breadcrumbs: state.breadcrumbs,
      prefix: state.prefix,
      keywords: state.keywords,
      bucket: state.bucket,
      selectedFileIds: state.selectedFileIds,
      onlineDriveFileList: state.onlineDriveFileList,
      currentCredentialId: state.currentCredentialId,
    })),
  )
  const dataSourceStore = useDataSourceStore()
  const [isLoading, setIsLoading] = useState(false)
  const isLoadingRef = useRef(false)

  const { data: dataSourceAuth, isPending: isLoadingCredentials } = useQuery(
    consoleQuery.auth.plugin.datasource.byProviderId.get.queryOptions({
      input: { params: { provider_id: `${nodeData.plugin_id}/${nodeData.provider_name}` } },
    }),
  )

  const getOnlineDriveFiles = useCallback(async () => {
    if (isLoadingRef.current) return
    const { nextPageParameters, prefix, bucket, onlineDriveFileList, currentCredentialId } =
      dataSourceStore.getState()
    setIsLoading(true)
    isLoadingRef.current = true
    runDatasourceNode(
      { pipelineId, nodeId, isInPipeline },
      {
        inputs: {
          prefix: prefix[prefix.length - 1],
          bucket,
          next_page_parameters: nextPageParameters,
          max_keys: 30,
        },
        datasource_type: DatasourceType.onlineDrive,
        credential_id: currentCredentialId,
      },
      {
        onDataSourceNodeCompleted: (documentsData: DataSourceNodeCompletedResponse) => {
          const {
            setOnlineDriveFileList,
            isTruncated,
            currentNextPageParametersRef,
            setHasBucket,
          } = dataSourceStore.getState()
          const {
            fileList: newFileList,
            isTruncated: newIsTruncated,
            nextPageParameters: newNextPageParameters,
            hasBucket: newHasBucket,
          } = convertOnlineDriveData(documentsData.data, breadcrumbs, bucket)
          setOnlineDriveFileList([...onlineDriveFileList, ...newFileList])
          isTruncated.current = newIsTruncated
          currentNextPageParametersRef.current = newNextPageParameters
          setHasBucket(newHasBucket)
          setIsLoading(false)
          isLoadingRef.current = false
        },
        onDataSourceNodeError: (error: DataSourceNodeErrorResponse) => {
          toast.error(error.error)
          setIsLoading(false)
          isLoadingRef.current = false
        },
        onError: () => {
          setIsLoading(false)
          isLoadingRef.current = false
        },
      },
    )
  }, [dataSourceStore, pipelineId, nodeId, isInPipeline, breadcrumbs])

  const loadOnlineDriveFiles = useEffectEvent(() => {
    const prev = lastHandledRequestRef.current
    if (
      prev &&
      prev.nextPageParameters === nextPageParameters &&
      prev.prefix === prefix &&
      prev.bucket === bucket &&
      prev.currentCredentialId === currentCredentialId
    )
      return

    const isInitialLoad = prev === null
    lastHandledRequestRef.current = {
      nextPageParameters,
      prefix,
      bucket,
      currentCredentialId,
    }
    // Only fetch files on initial mount if fileList is empty
    if (isInitialLoad && onlineDriveFileList.length > 0) return
    void getOnlineDriveFiles()
  })

  useEffect(() => {
    if (!currentCredentialId) return
    loadOnlineDriveFiles()
  }, [nextPageParameters, prefix, bucket, currentCredentialId])

  const filteredOnlineDriveFileList = useMemo(() => {
    if (keywords)
      return onlineDriveFileList.filter((file) =>
        file.name.toLowerCase().includes(keywords.toLowerCase()),
      )
    return onlineDriveFileList
  }, [onlineDriveFileList, keywords])

  const updateKeywords = useCallback(
    (keywords: string) => {
      const { setKeywords } = dataSourceStore.getState()
      setKeywords(keywords)
    },
    [dataSourceStore],
  )

  const resetKeywords = useCallback(() => {
    const { setKeywords } = dataSourceStore.getState()

    setKeywords('')
  }, [dataSourceStore])

  const handleSelectFile = useCallback(
    (file: OnlineDriveFile) => {
      const { selectedFileIds, setSelectedFileIds } = dataSourceStore.getState()
      if (file.type === OnlineDriveFileType.bucket) return
      if (!supportBatchUpload) {
        setSelectedFileIds([file.id])
        return
      }
      const newSelectedFileList = produce(selectedFileIds, (draft) => {
        if (draft.includes(file.id)) {
          const index = draft.indexOf(file.id)
          draft.splice(index, 1)
        } else {
          draft.push(file.id)
        }
      })
      setSelectedFileIds(newSelectedFileList)
    },
    [dataSourceStore, supportBatchUpload],
  )

  const handleOpenFolder = useCallback(
    (file: OnlineDriveFile) => {
      const {
        breadcrumbs,
        prefix,
        setBreadcrumbs,
        setPrefix,
        setBucket,
        setOnlineDriveFileList,
        setSelectedFileIds,
      } = dataSourceStore.getState()
      if (file.type === OnlineDriveFileType.file) return
      setOnlineDriveFileList([])
      if (file.type === OnlineDriveFileType.bucket) {
        setBucket(file.name)
      } else {
        setSelectedFileIds([])
        const newBreadcrumbs = produce(breadcrumbs, (draft) => {
          draft.push(file.name)
        })
        const newPrefix = produce(prefix, (draft) => {
          draft.push(file.id)
        })
        setBreadcrumbs(newBreadcrumbs)
        setPrefix(newPrefix)
      }
    },
    [dataSourceStore],
  )

  const handleSetting = useCallback(() => {
    setSettingsDestination('data-source')
  }, [setSettingsDestination])

  const credentials = dataSourceAuth?.result ?? []
  // The first credential is selected once they arrive.
  const isAwaitingCredential =
    !currentCredentialId && (isLoadingCredentials || credentials.length > 0)

  return (
    <div className="flex flex-col gap-y-2">
      <Header
        docTitle="Docs"
        docLink={docLink('/use-dify/knowledge/knowledge-pipeline/authorize-data-source')}
        onClickConfiguration={handleSetting}
        pluginName={nodeData.datasource_label}
        currentCredentialId={currentCredentialId}
        onCredentialChange={onCredentialChange}
        credentials={credentials}
      />
      <FileList
        fileList={filteredOnlineDriveFileList}
        selectedFileIds={selectedFileIds}
        breadcrumbs={breadcrumbs}
        keywords={keywords}
        bucket={bucket}
        resetKeywords={resetKeywords}
        updateKeywords={updateKeywords}
        searchResultsLength={filteredOnlineDriveFileList.length}
        handleSelectFile={handleSelectFile}
        handleOpenFolder={handleOpenFolder}
        isInPipeline={isInPipeline}
        isLoading={isLoading || isAwaitingCredential}
        supportBatchUpload={supportBatchUpload}
      />
    </div>
  )
}

export default OnlineDrive
