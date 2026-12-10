import type { ExternalAgentAssetResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { keepPreviousData, useInfiniteQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { WorkflowAgentSelectorSkeleton } from '@/app/components/workflow/block-selector/workflow-agent-selector-skeleton'
import { currentWorkspaceAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import { toExternalAgentListItem } from '../model'

const EMPTY_TAG_IDS: string[] = []

export function ExternalAgentOptions({
  keyword,
  showInitialLoading,
  tagIds = EMPTY_TAG_IDS,
  showEmpty,
  showError,
  onSelect,
}: {
  keyword: string
  showInitialLoading: boolean
  tagIds?: string[]
  showEmpty: boolean
  showError: boolean
  onSelect: (agent: ExternalAgentAssetResponse) => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const workspace = useAtomValue(currentWorkspaceAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const canBind = !workspaceLoading && ['owner', 'admin', 'editor'].includes(workspace.role)
  const agents = useInfiniteQuery(
    consoleQuery.externalAgents.get.infiniteOptions({
      input: (page) => ({
        query: {
          page,
          limit: 20,
          ...(keyword ? { keyword } : {}),
          ...(tagIds.length ? { tag_ids: tagIds } : {}),
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (page) => (page.page * page.limit < page.total ? page.page + 1 : undefined),
      placeholderData: keepPreviousData,
    }),
  )
  if (agents.isPending || workspaceLoading)
    return showInitialLoading ? <WorkflowAgentSelectorSkeleton /> : null
  if (!agents.data)
    return showError ? (
      <p role="status" className="p-3 system-xs-regular text-text-tertiary">
        {t(($) => $['roster.loadingError'])}
      </p>
    ) : null

  const items = agents.data.pages.flatMap((page) => page.items)
  return (
    <>
      {items.map((asset) => {
        const agent = toExternalAgentListItem(asset)
        return (
          <Button
            key={asset.id}
            variant="ghost"
            disabled={!canBind || !asset.enabled}
            className="h-8 w-full shrink-0 justify-start gap-2 rounded-lg ps-3 pe-2 disabled:opacity-50"
            onClick={() => onSelect(asset)}
          >
            <AppIcon
              size="tiny"
              shape="circle"
              icon={agent.icon}
              fallback={{
                content: '🔗',
                background: 'var(--color-components-icon-bg-midnight-soft)',
              }}
            />
            <span className="truncate system-sm-medium text-text-secondary">{agent.name}</span>
            <span className="shrink-0 system-xs-regular text-text-quaternary">
              {asset.enabled
                ? t(($) => $['roster.nodeSelector.source.external'])
                : t(($) => $['external.filters.disabled'])}
            </span>
          </Button>
        )
      })}
      {showEmpty && !agents.isPlaceholderData && items.length === 0 && (
        <p role="status" className="p-3 system-xs-regular text-text-tertiary">
          {keyword || tagIds.length
            ? t(($) => $['roster.emptySearch'])
            : t(($) => $['roster.empty'])}
        </p>
      )}
      {agents.hasNextPage && (
        <Button
          variant="ghost"
          disabled={agents.isFetchingNextPage}
          onClick={() => agents.fetchNextPage()}
        >
          {t(($) => $['external.workflow.loadMore'])}
        </Button>
      )}
      {showError && agents.isFetchNextPageError && (
        <p role="status" className="p-3 system-xs-regular text-text-tertiary">
          {t(($) => $['roster.loadingError'])}
        </p>
      )}
    </>
  )
}
