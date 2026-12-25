'use client'

import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useSuspenseQuery } from '@tanstack/react-query'
// Libraries
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue, useSetAtom } from 'jotai'
import { parseAsStringLiteral, useQueryState, useQueryStates } from 'nuqs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
// Components
import FilterEmptyState from '@/app/components/base/filter-empty-state'
import {
  activeStepByStepTourGuideGroupAtom,
  activeStepByStepTourGuideIndexAtom,
  activeStepByStepTourTaskIdAtom,
  resolveStepByStepTourGuideGroupAtom,
} from '@/app/components/step-by-step-tour/state'
import {
  getStepByStepTourGuides,
  STEP_BY_STEP_TOUR_TARGETS,
} from '@/app/components/step-by-step-tour/target-registry'
import { useDocLink } from '@/context/i18n'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceOwnerAtom } from '@/context/workspace-state'
import { McpConnectorButton } from '@/features/new-rag/agent-access/mcp-connector-panel'
import { NewKnowledgeList } from '@/features/new-rag/list/new-knowledge-list'
import { KnowledgeUpgradeProvider } from '@/features/new-rag/upgrade/knowledge-upgrade-context'
import { TagManagementDialog } from '@/features/tag-management/tag-management-dialog'
import useDocumentTitle from '@/hooks/use-document-title'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { creatorIdsParser } from '../creator-filter-query'
import Datasets from './datasets'
import DatasetFirstEmptyState from './first-empty-state'
import DatasetListHeader from './header'
import { KnowledgeListTitleBar } from './title-bar'
import { useDatasetList } from './use-dataset-list'

const knowledgeViewParser = parseAsStringLiteral(['classic', 'agent']).withDefault('classic')

function useClassicFilters() {
  const [includeAll, setIncludeAll] = useState(false)
  const [keywords, setKeywords] = useState('')
  const [tagFilterValue, setTagFilterValue] = useState<string[]>([])
  return { includeAll, setIncludeAll, keywords, setKeywords, tagFilterValue, setTagFilterValue }
}

type ClassicFilters = ReturnType<typeof useClassicFilters>

function LegacyList({
  filters,
  showType = false,
}: {
  filters: ClassicFilters
  showType?: boolean
}) {
  const { t } = useTranslation(['dataset'])
  const { push } = useRouter()
  const isCurrentWorkspaceOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  const [showTagManagementDialog, setShowTagManagementDialog] = useState(false)
  const { includeAll, setIncludeAll, keywords, setKeywords, tagFilterValue, setTagFilterValue } =
    filters

  const debouncedKeywords = useDebouncedValue(keywords, 500)
  const searchKeywords = keywords ? debouncedKeywords : ''
  const [creatorIDs, setCreatorIDs] = useQueryState('creator_ids', creatorIdsParser)
  const debouncedTagIDs = useDebouncedValue(tagFilterValue, 500)
  const tagIDs = tagFilterValue.length > 0 ? debouncedTagIDs : []

  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateDataset = hasPermission(workspacePermissionKeys, 'dataset.create_and_management')
  const canConnectExternalDataset = hasPermission(
    workspacePermissionKeys,
    'dataset.external.connect',
  )
  const datasetListQuery = useDatasetList({
    creatorIds: creatorIDs,
    includeAll,
    keyword: searchKeywords,
    tagIds: tagIDs,
  })
  const pages = datasetListQuery.data?.pages ?? []
  const hasResolvedFirstPage = pages.length > 0
  const hasAnyDataset = (pages[0]?.total ?? 0) > 0
  const hasActiveFilters =
    tagIDs.length > 0 ||
    creatorIDs.length > 0 ||
    keywords.trim().length > 0 ||
    searchKeywords.trim().length > 0 ||
    includeAll
  const showEmptyDataList = !hasAnyDataset && hasResolvedFirstPage && !hasActiveFilters
  const showFilteredEmptyState = !hasAnyDataset && hasResolvedFirstPage && hasActiveFilters
  const filtersHaveSettled =
    keywords === searchKeywords &&
    tagFilterValue.length === tagIDs.length &&
    tagFilterValue.every((id, index) => id === tagIDs[index])
  const announceFilteredEmptyState =
    showFilteredEmptyState &&
    filtersHaveSettled &&
    !datasetListQuery.isFetching &&
    !datasetListQuery.isPlaceholderData &&
    !datasetListQuery.isError
  const filteredEmptyMessage = t(($) => $['filterEmpty.noKnowledge'], { ns: 'dataset' })
  const activeStepByStepTourTaskId = useAtomValue(activeStepByStepTourTaskIdAtom)
  const activeStepByStepTourGuideIndex = useAtomValue(activeStepByStepTourGuideIndexAtom)
  const activeStepByStepTourGuideGroup = useAtomValue(activeStepByStepTourGuideGroupAtom)
  const resolveStepByStepTourGuideGroup = useSetAtom(resolveStepByStepTourGuideGroupAtom)
  const activeKnowledgeGuideGroup = hasAnyDataset
    ? 'knowledgeWithDatasets'
    : showEmptyDataList && canCreateDataset && canConnectExternalDataset
      ? 'knowledgeEmpty'
      : undefined
  const activeKnowledgeGuides =
    activeStepByStepTourTaskId === 'knowledge' && activeKnowledgeGuideGroup
      ? getStepByStepTourGuides('knowledge', activeKnowledgeGuideGroup)
      : []
  const activeKnowledgeGuide = activeKnowledgeGuides[activeStepByStepTourGuideIndex ?? 0]
  const shouldOpenStepByStepTourCreateMenu =
    activeKnowledgeGuide?.target === STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsCreate
  const shouldOpenStepByStepTourDatasetCardActionMenu =
    activeKnowledgeGuide?.target === STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsFirstCard

  useEffect(() => {
    if (activeStepByStepTourTaskId !== 'knowledge') return
    if (!hasResolvedFirstPage || !activeKnowledgeGuideGroup) return
    if (activeStepByStepTourGuideGroup === activeKnowledgeGuideGroup) return

    resolveStepByStepTourGuideGroup({
      taskId: 'knowledge',
      guideGroup: activeKnowledgeGuideGroup,
    })
  }, [
    activeStepByStepTourGuideGroup,
    activeStepByStepTourTaskId,
    activeKnowledgeGuideGroup,
    hasResolvedFirstPage,
    resolveStepByStepTourGuideGroup,
  ])

  return (
    <div className="relative flex grow flex-col overflow-y-auto bg-background-body">
      <DatasetListHeader
        showType={showType}
        canConnectExternalDataset={canConnectExternalDataset}
        canCreateDataset={canCreateDataset}
        creatorFilterValue={creatorIDs}
        includeAll={includeAll}
        isCurrentWorkspaceOwner={isCurrentWorkspaceOwner}
        keywords={keywords}
        tagFilterValue={tagFilterValue}
        onCreateDataset={() => push('/datasets/create')}
        onCreateFromPipeline={() => push('/datasets/create-from-pipeline')}
        onConnectDataset={() => push('/datasets/connect')}
        onCreatorsChange={(value) => void setCreatorIDs(value)}
        onIncludeAllChange={() => setIncludeAll((prev) => !prev)}
        onKeywordsChange={setKeywords}
        onOpenTagManagement={() => setShowTagManagementDialog(true)}
        onTagsChange={setTagFilterValue}
        stepByStepTourCreateMenuOpen={
          activeKnowledgeGuide ? shouldOpenStepByStepTourCreateMenu : undefined
        }
        stepByStepTourCreateMenuTarget={STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsCreate}
        stepByStepTourCreateMenuHighlightPart={
          STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsCreateMenu
        }
      />
      <div role="status" aria-atomic="true" className="sr-only">
        {announceFilteredEmptyState ? filteredEmptyMessage : ''}
      </div>
      {showEmptyDataList ? (
        <DatasetFirstEmptyState
          showType={showType}
          canConnectExternalDataset={canConnectExternalDataset}
          canCreateDataset={canCreateDataset}
        />
      ) : (
        <Datasets
          datasetList={datasetListQuery.data}
          emptyElement={
            showFilteredEmptyState ? (
              <FilterEmptyState title={<span aria-hidden="true">{filteredEmptyMessage}</span>} />
            ) : undefined
          }
          fetchNextPage={datasetListQuery.fetchNextPage}
          hasNextPage={datasetListQuery.hasNextPage}
          isFetching={datasetListQuery.isFetching}
          isFetchingNextPage={datasetListQuery.isFetchingNextPage}
          isLoading={datasetListQuery.isLoading}
          isPlaceholderData={datasetListQuery.isPlaceholderData}
          onOpenTagManagement={() => setShowTagManagementDialog(true)}
          stepByStepTourActionMenuHighlightPart={
            STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsFirstCardActionsMenu
          }
          stepByStepTourActionMenuOpen={shouldOpenStepByStepTourDatasetCardActionMenu}
          stepByStepTourCardTarget={STEP_BY_STEP_TOUR_TARGETS.knowledgeWithDatasetsFirstCard}
        />
      )}
      <TagManagementDialog
        type="knowledge"
        show={showTagManagementDialog}
        onClose={() => setShowTagManagementDialog(false)}
      />
    </div>
  )
}

function KnowledgeFsList({ filters }: { filters: ClassicFilters }) {
  const { t } = useTranslation(['knowledgeSpace'])
  const docLink = useDocLink()
  const [guideDialog] = useState(() => createDialogHandle())
  const [query, setQuery] = useQueryStates({
    view: knowledgeViewParser,
    creator_ids: creatorIdsParser,
  })
  const { view, creator_ids: creatorIds } = query
  // Both lists use creator_ids in shared links. Keep the inactive selection out of the URL.
  const creatorsRef = useRef<{ classic: string[]; agent: string[] }>({ classic: [], agent: [] })
  function changeView(next: unknown) {
    if (view === next || (next !== 'classic' && next !== 'agent')) return
    creatorsRef.current[view] = creatorIds
    void setQuery({ view: next, creator_ids: creatorsRef.current[next] })
  }

  return (
    <KnowledgeUpgradeProvider onUpgradeStarted={() => changeView('agent')}>
      <Tabs
        value={view}
        onValueChange={changeView}
        className="flex min-h-0 min-w-0 grow flex-col bg-background-body"
      >
        <KnowledgeListTitleBar
          apiReferenceUrl={
            view === 'agent' ? docLink('/api-reference/guides/knowledge-base') : undefined
          }
          className="px-4 sm:px-8"
          extraActions={
            view === 'agent' && (
              <>
                <DialogTrigger
                  handle={guideDialog}
                  render={<Button size="sm" variant="ghost" className="text-text-secondary" />}
                >
                  <span aria-hidden className="i-ri-compass-3-line size-4" />
                  {t(($) => $['guide.open'])}
                </DialogTrigger>
                <McpConnectorButton />
              </>
            )
          }
        />
        <div className="shrink-0 px-4 pt-3 sm:px-8">
          <TabsList
            activateOnFocus
            aria-label={t(($) => $.viewLabel)}
            className="gap-6 border-b border-components-panel-border-subtle"
          >
            <TabsTab value="classic" className="min-w-0 text-start data-active:text-text-accent">
              {t(($) => $['view.classic'])}
            </TabsTab>
            <TabsTab
              value="agent"
              className="min-w-0 gap-1.5 text-start data-active:text-text-accent"
            >
              {t(($) => $['view.agent'])}
              <Badge size="xs">{t(($) => $['view.beta'])}</Badge>
            </TabsTab>
            <TabsIndicator />
          </TabsList>
        </div>
        <TabsPanel value="classic" tabIndex={-1} className="flex min-h-0 flex-1 flex-col">
          {view === 'classic' && <LegacyList filters={filters} showType />}
        </TabsPanel>
        <TabsPanel value="agent" tabIndex={-1} className="flex min-h-0 flex-1 flex-col">
          {view === 'agent' && <NewKnowledgeList guideDialog={guideDialog} />}
        </TabsPanel>
      </Tabs>
    </KnowledgeUpgradeProvider>
  )
}

function List() {
  const { t } = useTranslation(['dataset'])
  useDocumentTitle(t(($) => $.knowledge))
  const filters = useClassicFilters()
  const { data: knowledgeFsEnabled } = useSuspenseQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_knowledge_fs,
    }),
  )

  if (!knowledgeFsEnabled) {
    return (
      <div className="flex min-h-0 grow flex-col bg-background-body">
        <KnowledgeListTitleBar className="px-8" />
        <LegacyList filters={filters} />
      </div>
    )
  }

  return <KnowledgeFsList filters={filters} />
}

export default List
