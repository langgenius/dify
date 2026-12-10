import type { RagPipelineDatasourceProviderResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { ReactNode, Ref } from 'react'
import type { BlockEnum, NodeDefault, OnNodeAdd, OnSelectBlock } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { PluginSearchInput } from '@/app/components/plugins/plugin-search-input'
import AllStartBlocks from './all-start-blocks'
import Blocks from './blocks'
import DataSources from './data-sources'
import Snippets from './snippets'
import { ToolPanel } from './tool-panel'
import { TabType } from './types'

type TabConfig = {
  key: TabType
  name: string
  disabled?: boolean
  disabledTip?: ReactNode
}

type BlockSelectorPanelsProps = {
  defaultTab: TabType
  standalonePanel?: TabType
  tabs: TabConfig[]
  searchInputRef: Ref<HTMLInputElement>
  onSelect: OnSelectBlock
  onRequestClose: () => void
  availableBlocksTypes?: BlockEnum[]
  blocks: NodeDefault[]
  dataSources?: RagPipelineDatasourceProviderResponse[]
  allowStartNodeSelection?: boolean
  hasUserInputNode?: boolean
  hasTriggerNode?: boolean
  snippetInsertPayload?: Parameters<OnNodeAdd>[1]
}

const EMPTY_DATA_SOURCES: RagPipelineDatasourceProviderResponse[] = []

type TabFilterState = Record<
  TabType,
  {
    searchText: string
    tags: string[]
  }
>

const createTabFilterState = (): TabFilterState => ({
  [TabType.Blocks]: { searchText: '', tags: [] },
  [TabType.Tools]: { searchText: '', tags: [] },
  [TabType.Sources]: { searchText: '', tags: [] },
  [TabType.Start]: { searchText: '', tags: [] },
  [TabType.Snippets]: { searchText: '', tags: [] },
})

function TabHeaderItem({
  tab,
  fallbackDisabledTip,
}: {
  tab: TabConfig
  fallbackDisabledTip: ReactNode
}) {
  const tabElement = (
    <TabsTab
      value={tab.key}
      disabled={tab.disabled}
      className={cn(
        'z-10 me-0.5 h-8 rounded-t-lg border-b-0 px-3 py-0 system-sm-medium text-text-tertiary',
        'data-active:cursor-default data-active:text-text-accent',
        'data-disabled:text-text-disabled data-disabled:opacity-60',
      )}
    >
      {tab.name}
    </TabsTab>
  )

  if (!tab.disabled) return tabElement

  return (
    <Tooltip>
      <TooltipTrigger render={tabElement} />
      <TooltipContent className="max-w-57.5">
        {tab.disabledTip || fallbackDisabledTip}
      </TooltipContent>
    </Tooltip>
  )
}

type SearchFilterProps = {
  tab: TabType
  inputRef?: Ref<HTMLInputElement>
  searchText: string
  tags: string[]
  onSearchTextChange: (value: string) => void
  onTagsChange: (tags: string[]) => void
}

function SearchFilter({
  tab,
  inputRef,
  searchText,
  tags,
  onSearchTextChange,
  onTagsChange,
}: SearchFilterProps) {
  const { t } = useTranslation(['plugin', 'workflow'])
  if (tab === TabType.Snippets) return null

  const filter = (() => {
    if (tab === TabType.Start) {
      return (
        <PluginSearchInput
          ref={inputRef}
          value={searchText}
          onValueChange={onSearchTextChange}
          tags={tags}
          onTagsChange={onTagsChange}
          placeholder={t(($) => $['tabs.searchTrigger'], { ns: 'workflow' })}
        />
      )
    }

    if (tab === TabType.Tools) {
      return (
        <PluginSearchInput
          ref={inputRef}
          value={searchText}
          onValueChange={onSearchTextChange}
          tags={tags}
          onTagsChange={onTagsChange}
          placeholder={t(($) => $.searchTools, { ns: 'plugin' })}
        />
      )
    }

    return (
      <SearchInput
        ref={inputRef}
        value={searchText}
        placeholder={
          tab === TabType.Blocks
            ? t(($) => $['tabs.searchBlock'], { ns: 'workflow' })
            : t(($) => $['tabs.searchDataSource'], { ns: 'workflow' })
        }
        aria-label={
          tab === TabType.Blocks
            ? t(($) => $['tabs.searchBlock'], { ns: 'workflow' })
            : t(($) => $['tabs.searchDataSource'], { ns: 'workflow' })
        }
        onValueChange={onSearchTextChange}
      />
    )
  })()

  return <div className="relative m-2">{filter}</div>
}

type TabPanelProps = {
  tab: TabType
  inputRef?: Ref<HTMLInputElement>
  filters: TabFilterState
  onSearchTextChange: (tab: TabType, searchText: string) => void
  onTagsChange: (tab: TabType, tags: string[]) => void
  onSelect: OnSelectBlock
  onRequestClose: () => void
  availableBlocksTypes?: BlockEnum[]
  blocks: NodeDefault[]
  dataSources?: RagPipelineDatasourceProviderResponse[]
  allowStartNodeSelection: boolean
  hasUserInputNode: boolean
  hasTriggerNode: boolean
  snippetInsertPayload?: Parameters<OnNodeAdd>[1]
}

function Panel({
  tab,
  inputRef,
  filters,
  onSearchTextChange,
  onTagsChange,
  onSelect,
  onRequestClose,
  availableBlocksTypes,
  blocks,
  dataSources = EMPTY_DATA_SOURCES,
  allowStartNodeSelection,
  hasUserInputNode,
  hasTriggerNode,
  snippetInsertPayload,
}: TabPanelProps) {
  const searchFilter = (
    <SearchFilter
      tab={tab}
      inputRef={inputRef}
      searchText={filters[tab].searchText}
      tags={filters[tab].tags}
      onSearchTextChange={(value) => onSearchTextChange(tab, value)}
      onTagsChange={(value) => onTagsChange(tab, value)}
    />
  )

  if (tab === TabType.Start) {
    return (
      <>
        {searchFilter}
        <div className="border-t border-divider-subtle">
          <AllStartBlocks
            allowUserInputSelection={allowStartNodeSelection}
            hasUserInputNode={hasUserInputNode}
            hasTriggerNode={hasTriggerNode}
            searchText={filters[TabType.Start].searchText}
            onSelect={onSelect}
            availableBlocksTypes={availableBlocksTypes}
            tags={filters[TabType.Start].tags}
          />
        </div>
      </>
    )
  }

  if (tab === TabType.Blocks) {
    return (
      <>
        {searchFilter}
        <div className="border-t border-divider-subtle">
          <Blocks
            searchText={filters[TabType.Blocks].searchText}
            onSelect={onSelect}
            availableBlocksTypes={availableBlocksTypes}
            blocks={blocks}
          />
        </div>
      </>
    )
  }

  if (tab === TabType.Sources) {
    return (
      <>
        {searchFilter}
        <div className="border-t border-divider-subtle">
          <DataSources
            searchText={filters[TabType.Sources].searchText}
            onSelect={onSelect}
            dataSources={dataSources}
          />
        </div>
      </>
    )
  }

  if (tab === TabType.Tools) {
    return (
      <>
        {searchFilter}
        <ToolPanel
          searchText={filters[TabType.Tools].searchText}
          onSelect={onSelect}
          tags={filters[TabType.Tools].tags}
          onTagsChange={(value) => onTagsChange(TabType.Tools, value)}
          dataSources={dataSources}
        />
      </>
    )
  }

  return (
    <Snippets
      searchText={filters[TabType.Snippets].searchText}
      onSearchTextChange={(value) => onSearchTextChange(TabType.Snippets, value)}
      insertPayload={snippetInsertPayload}
      onInserted={onRequestClose}
    />
  )
}
function BlockSelectorPanels({
  defaultTab,
  standalonePanel,
  tabs,
  searchInputRef,
  onSelect,
  onRequestClose,
  availableBlocksTypes,
  blocks,
  dataSources = [],
  allowStartNodeSelection = false,
  hasUserInputNode = false,
  hasTriggerNode = false,
  snippetInsertPayload,
}: BlockSelectorPanelsProps) {
  const { t } = useTranslation(['plugin', 'workflow'])
  const [filters, setFilters] = useState(createTabFilterState)
  const fallbackDisabledTip = t(($) => $['tabs.startDisabledTip'], { ns: 'workflow' })

  const setSearchText = (tab: TabType, searchText: string) => {
    setFilters((currentFilters) => ({
      ...currentFilters,
      [tab]: { ...currentFilters[tab], searchText },
    }))
  }

  const setTags = (tab: TabType, tags: string[]) => {
    setFilters((currentFilters) => ({
      ...currentFilters,
      [tab]: { ...currentFilters[tab], tags },
    }))
  }

  if (standalonePanel) {
    return (
      <div className="w-full min-w-0">
        <Panel
          tab={standalonePanel}
          inputRef={standalonePanel === TabType.Snippets ? undefined : searchInputRef}
          filters={filters}
          onSearchTextChange={setSearchText}
          onTagsChange={setTags}
          onSelect={onSelect}
          onRequestClose={onRequestClose}
          availableBlocksTypes={availableBlocksTypes}
          blocks={blocks}
          dataSources={dataSources}
          allowStartNodeSelection={allowStartNodeSelection}
          hasUserInputNode={hasUserInputNode}
          hasTriggerNode={hasTriggerNode}
          snippetInsertPayload={snippetInsertPayload}
        />
      </div>
    )
  }

  return (
    <Tabs defaultValue={defaultTab} className="w-full min-w-0">
      <TabsList
        aria-label={t(($) => $['common.addBlock'], { ns: 'workflow' })}
        className="w-full min-w-0 gap-0 bg-background-section-burn ps-1 pt-1"
      >
        {tabs.map((tab) => (
          <TabHeaderItem key={tab.key} tab={tab} fallbackDisabledTip={fallbackDisabledTip} />
        ))}
        <TabsIndicator
          // oxlint-disable-next-line shadcn/no-restyle -- The Block Tab design raises the active tab as a panel surface instead of an underline.
          className="top-(--active-tab-top) h-(--active-tab-height) rounded-t-lg bg-components-panel-bg"
        />
      </TabsList>
      {tabs.map((tab) => (
        <TabsPanel key={tab.key} value={tab.key} tabIndex={-1}>
          <Panel
            tab={tab.key}
            inputRef={
              tab.key === defaultTab && tab.key !== TabType.Snippets ? searchInputRef : undefined
            }
            filters={filters}
            onSearchTextChange={setSearchText}
            onTagsChange={setTags}
            onSelect={onSelect}
            onRequestClose={onRequestClose}
            availableBlocksTypes={availableBlocksTypes}
            blocks={blocks}
            dataSources={dataSources}
            allowStartNodeSelection={allowStartNodeSelection}
            hasUserInputNode={hasUserInputNode}
            hasTriggerNode={hasTriggerNode}
            snippetInsertPayload={snippetInsertPayload}
          />
        </TabsPanel>
      ))}
    </Tabs>
  )
}

export { BlockSelectorPanels }
