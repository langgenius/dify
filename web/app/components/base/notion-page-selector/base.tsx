import type { DatasourceCredentialResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { NotionIntegrateInfoListResponse } from '@dify/contracts/api/console/notion/types.gen'
import type { NotionCredential } from './credential-selector'
import type {
  DataSourceNotionPageMap,
  DataSourceNotionWorkspace,
  NotionPage,
} from '@/models/common'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import NotionConnector from '@/app/components/base/notion-connector'
import Header from '@/app/components/datasets/create/website/base/header'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import WorkspaceSelector from './credential-selector'
import PageSelector from './page-selector'
import SearchInput from './search-input'

const NOTION_PRE_IMPORT_PAGE_SIZE = 50

const createPreImportPagesInput =
  (credentialId: string, datasetId?: string) => (pageParam: string | undefined) => ({
    query: {
      credential_id: credentialId,
      ...(datasetId && { dataset_id: datasetId }),
      page_size: NOTION_PRE_IMPORT_PAGE_SIZE,
      ...(pageParam ? { start_cursor: pageParam } : {}),
    },
  })

// Top-level pages have no parent in the API response; the page tree calls them `root`.
const toNotionWorkspaces = (
  pages: readonly NotionIntegrateInfoListResponse[],
): DataSourceNotionWorkspace[] => {
  const byWorkspace = new Map<string, DataSourceNotionWorkspace>()
  for (const batch of pages) {
    for (const workspace of batch.notion_info) {
      const normalizedPages = workspace.pages.map((page) => ({
        ...page,
        parent_id: page.parent_id ?? 'root',
        page_icon: page.page_icon && {
          type: page.page_icon.type ?? null,
          url: page.page_icon.url ?? null,
          emoji: page.page_icon.emoji ?? null,
        },
      }))
      const workspaceId = workspace.workspace_id ?? ''
      const existing = byWorkspace.get(workspaceId)
      if (existing) {
        existing.pages = [...existing.pages, ...normalizedPages]
      } else {
        byWorkspace.set(workspaceId, {
          ...workspace,
          workspace_id: workspaceId,
          workspace_name: workspace.workspace_name ?? '',
          pages: normalizedPages,
        })
      }
    }
  }
  return [...byWorkspace.values()]
}

const getStringField = (record: Record<string, unknown>, key: string) => {
  const value = record[key]
  return typeof value === 'string' ? value : undefined
}

type NotionPageSelectorProps = {
  value?: string[]
  onSelect: (selectedPages: NotionPage[]) => void
  canPreview?: boolean
  previewPageId?: string
  onPreview?: (selectedPage: NotionPage) => void
  datasetId?: string
  credentialList: DatasourceCredentialResponse[]
  onSelectCredential?: (credentialId: string) => void
}

const NotionPageSelector = ({
  value,
  onSelect,
  canPreview,
  previewPageId,
  onPreview,
  datasetId,
  credentialList,
  onSelectCredential,
}: NotionPageSelectorProps) => {
  const { t } = useTranslation(['common'])
  const [searchValue, setSearchValue] = useState('')
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)

  const queryClient = useQueryClient()
  const invalidPreImportNotionPages = useCallback(
    ({ datasetId, credentialId }: { datasetId?: string; credentialId: string }) =>
      invalidateQueryKeys(queryClient, [
        consoleQuery.notion.preImport.pages.get.infiniteKey({
          input: createPreImportPagesInput(credentialId, datasetId),
          initialPageParam: undefined as string | undefined,
        }),
      ]),
    [queryClient],
  )

  const notionCredentials: NotionCredential[] = credentialList.map((item) => {
    return {
      credentialId: item.id,
      credentialName: item.name,
      workspaceIcon: getStringField(item.credential, 'workspace_icon'),
      workspaceName: getStringField(item.credential, 'workspace_name'),
    }
  })
  const [selectedCredentialId, setSelectedCredentialId] = useState(
    () => notionCredentials[0]?.credentialId ?? '',
  )
  const currentCredential =
    notionCredentials.find((item) => item.credentialId === selectedCredentialId) ??
    notionCredentials[0] ??
    null
  const currentCredentialId = currentCredential?.credentialId ?? ''

  useEffect(() => {
    onSelectCredential?.(currentCredentialId)
  }, [currentCredentialId, onSelectCredential])

  useEffect(() => {
    if (!notionCredentials.length) {
      onSelect([])
      return
    }

    if (!selectedCredentialId || selectedCredentialId === currentCredentialId) return

    invalidPreImportNotionPages({ datasetId, credentialId: currentCredentialId })
    onSelect([])
  }, [
    currentCredentialId,
    datasetId,
    invalidPreImportNotionPages,
    notionCredentials.length,
    onSelect,
    selectedCredentialId,
  ])

  const {
    data: notionPagesData,
    dataUpdatedAt,
    fetchNextPage,
    hasNextPage,
    isFetching: isFetchingNotionPages,
    isFetchingNextPage,
    isFetchNextPageError,
    isLoadingError: isLoadingNotionPagesError,
    isPending: isLoadingNotionPages,
    refetch: refetchNotionPages,
  } = useInfiniteQuery(
    consoleQuery.notion.preImport.pages.get.infiniteOptions({
      input: currentCredentialId
        ? createPreImportPagesInput(currentCredentialId, datasetId)
        : skipToken,
      initialPageParam: undefined as string | undefined,
      getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
      retry: 0,
    }),
  )

  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && !isLoadingNotionPages && !isFetchNextPageError) {
      void fetchNextPage()
    }
  }, [
    dataUpdatedAt,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
    isLoadingNotionPages,
  ])

  const notionsPages = useMemo(
    () => (notionPagesData ? toNotionWorkspaces(notionPagesData.pages) : undefined),
    [notionPagesData],
  )
  const notionPages = notionsPages?.flatMap((workspace) => workspace.pages) || []

  const pagesMapAndSelectedPagesId: [DataSourceNotionPageMap, Set<string>, Set<string>] =
    useMemo(() => {
      const selectedPagesId = new Set<string>()
      const boundPagesId = new Set<string>()
      const notionWorkspaces = notionsPages || []
      const pagesMap = notionWorkspaces.reduce(
        (prev: DataSourceNotionPageMap, cur: DataSourceNotionWorkspace) => {
          cur.pages.forEach((page) => {
            if (page.is_bound) {
              selectedPagesId.add(page.page_id)
              boundPagesId.add(page.page_id)
            }
            prev[page.page_id] = {
              ...page,
              workspace_id: cur.workspace_id,
            }
          })

          return prev
        },
        {},
      )
      return [pagesMap, selectedPagesId, boundPagesId]
    }, [notionsPages])

  const defaultSelectedPagesId = useMemo(() => {
    return [...Array.from(pagesMapAndSelectedPagesId[1]), ...(value || [])]
  }, [pagesMapAndSelectedPagesId, value])
  const selectedPagesId = new Set(defaultSelectedPagesId)

  const handleSearchValueChange = (value: string) => {
    setSearchValue(value)
  }

  const handleSelectCredential = (credentialId: string) => {
    if (credentialId === currentCredentialId) return

    invalidPreImportNotionPages({ datasetId, credentialId })
    setSelectedCredentialId(credentialId)
    onSelect([]) // Clear selected pages when changing credential
  }

  const handleSelectPages = (newSelectedPagesId: Set<string>) => {
    // A refresh may have removed a page that is still selected.
    const selectedPages = Array.from(newSelectedPagesId).flatMap(
      (pageId) => pagesMapAndSelectedPagesId[0][pageId] ?? [],
    )

    onSelect(selectedPages)
  }

  const handlePreviewPage = (previewPageId: string) => {
    if (onPreview) onPreview(pagesMapAndSelectedPagesId[0][previewPageId]!)
  }

  const handleConfigureNotion = () => {
    setSettingsDestination('data-source')
  }

  if (!currentCredentialId) {
    return <NotionConnector onSetting={handleConfigureNotion} />
  }

  return (
    <div className="flex flex-col gap-y-2" data-testid="notion-page-selector-base">
      <Header
        onClickConfiguration={handleConfigureNotion}
        title={t(($) => $['dataSource.notion.selector.headerTitle'], { ns: 'common' })}
        buttonText={t(($) => $['dataSource.notion.selector.configure'], { ns: 'common' })}
        docTitle={t(($) => $['dataSource.notion.selector.docs'], { ns: 'common' })}
        docLink="https://www.notion.so/docs"
      />
      <div className="rounded-xl border border-components-panel-border bg-background-default-subtle">
        <div className="flex h-12 items-center gap-x-2 rounded-t-xl border-b border-b-divider-regular bg-components-panel-bg p-2">
          <div className="flex grow items-center gap-x-1">
            <WorkspaceSelector
              value={currentCredentialId}
              items={notionCredentials}
              onSelect={handleSelectCredential}
            />
          </div>
          <SearchInput value={searchValue} onChange={handleSearchValueChange} />
        </div>
        <div className="overflow-hidden rounded-b-xl">
          {isLoadingNotionPagesError ? (
            <div className="flex h-74 flex-col items-center justify-center gap-3">
              <p role="alert" className="text-text-secondary">
                {t(($) => $['api.actionFailed'], { ns: 'common' })}
              </p>
              <Button
                size="sm"
                loading={isFetchingNotionPages}
                onClick={() => void refetchNotionPages()}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          ) : isLoadingNotionPages ? (
            <div
              className="flex h-74 items-center justify-center"
              data-testid="notion-page-selector-loading"
            >
              <LoadingPlaceholder />
            </div>
          ) : (
            <PageSelector
              key={currentCredentialId || 'default'}
              value={selectedPagesId}
              disabledValue={pagesMapAndSelectedPagesId[2]}
              searchValue={searchValue}
              list={notionPages}
              pagesMap={pagesMapAndSelectedPagesId[0]}
              onSelect={handleSelectPages}
              canPreview={canPreview}
              previewPageId={previewPageId}
              onPreview={handlePreviewPage}
            />
          )}
        </div>
      </div>
    </div>
  )
}

export default NotionPageSelector
