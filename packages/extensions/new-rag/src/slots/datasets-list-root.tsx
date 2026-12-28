import type { ReactNode } from 'react'
import { consoleQuery } from '@dify/web-sdk/console'
import { KnowledgeListTitleBar, knowledgeViewParser } from '@dify/web-sdk/datasets'
import { useDocLink } from '@dify/web-sdk/state'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { lazy, Suspense } from 'react'
import { KnowledgeViewSwitcher } from '../list/knowledge-view-switcher'
import { KnowledgeUpgradeProvider } from '../upgrade/knowledge-upgrade-context'

const LazyMcpConnectorButton = lazy(() =>
  import('../agent-access/mcp-connector-panel').then((m) => ({ default: m.McpConnectorButton })),
)
const LazyNewKnowledgeList = lazy(() =>
  import('../list/new-knowledge-list').then((m) => ({ default: m.NewKnowledgeList })),
)

function KnowledgeFsListShell({ legacyList }: { legacyList: ReactNode }) {
  const docLink = useDocLink()
  const [view, setView] = useQueryState('view', knowledgeViewParser)

  return (
    <KnowledgeUpgradeProvider onUpgradeStarted={() => void setView('agent')}>
      <div className="flex min-h-0 grow flex-col bg-background-body">
        <KnowledgeListTitleBar
          apiReferenceUrl={
            view === 'agent' ? docLink('/api-reference/guides/knowledge-base') : undefined
          }
          className={view === 'agent' ? 'px-4 sm:px-8' : 'px-8'}
          extraActions={
            view === 'agent' ? (
              <Suspense fallback={null}>
                <LazyMcpConnectorButton />
              </Suspense>
            ) : undefined
          }
          viewSwitcher={
            <KnowledgeViewSwitcher value={view} onChange={(nextView) => void setView(nextView)} />
          }
        />
        {view === 'agent' ? (
          <Suspense fallback={null}>
            <LazyNewKnowledgeList />
          </Suspense>
        ) : (
          legacyList
        )}
      </div>
    </KnowledgeUpgradeProvider>
  )
}

export function DatasetsListRootSlot({ legacyList }: { legacyList: ReactNode }) {
  const { data: knowledgeFsEnabled } = useSuspenseQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_knowledge_fs,
    }),
  )

  if (!knowledgeFsEnabled) {
    return (
      <div className="flex min-h-0 grow flex-col bg-background-body">
        <KnowledgeListTitleBar className="px-8" />
        {legacyList}
      </div>
    )
  }

  return <KnowledgeFsListShell legacyList={legacyList} />
}
