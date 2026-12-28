import type {
  KnowledgeBasesConsentAnswer,
  McpAuthorizationResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import type { DatasetCardItem } from '@dify/web-sdk/datasets'
import type { ReactNode, RefObject } from 'react'
import { consoleQuery, getErrorMessage } from '@dify/web-sdk/console'
import {
  KnowledgeListTitleBar,
  knowledgeViewParser,
  resolveLogicalDocumentCitation,
} from '@dify/web-sdk/datasets'
import { toast } from '@dify/web-sdk/notifications'
import { useDocLink } from '@dify/web-sdk/state'
import { Button } from '@langgenius/dify-ui/button'
import { MenuItem, MenuSeparator } from '@langgenius/dify-ui/menu'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { lazy, Suspense, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { KnowledgeBaseConsent } from './knowledge-base-consent'
import { newKnowledgeDocumentDetailPath } from './routes'
import { useKnowledgeUpgrade } from './upgrade/knowledge-upgrade-context-value'

const LazyMcpConnectorButton = lazy(() =>
  import('./agent-access/mcp-connector-panel').then((m) => ({ default: m.McpConnectorButton })),
)
const LazyKnowledgeViewSwitcher = lazy(() =>
  import('./list/knowledge-view-switcher').then((m) => ({ default: m.KnowledgeViewSwitcher })),
)
const LazyNewKnowledgeList = lazy(() =>
  import('./list/new-knowledge-list').then((m) => ({ default: m.NewKnowledgeList })),
)
const LazyKnowledgeUpgradeProvider = lazy(() =>
  import('./upgrade/knowledge-upgrade-context').then((m) => ({
    default: m.KnowledgeUpgradeProvider,
  })),
)

function KnowledgeFsListShell({ legacyList }: { legacyList: ReactNode }) {
  const docLink = useDocLink()
  const [view, setView] = useQueryState('view', knowledgeViewParser)

  return (
    <Suspense fallback={null}>
      <LazyKnowledgeUpgradeProvider onUpgradeStarted={() => void setView('agent')}>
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
              <Suspense fallback={null}>
                <LazyKnowledgeViewSwitcher
                  value={view}
                  onChange={(nextView) => void setView(nextView)}
                />
              </Suspense>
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
      </LazyKnowledgeUpgradeProvider>
    </Suspense>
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

export function DatasetsCardMenuTopSlot({
  canEdit,
  dataset,
  triggerRef,
}: {
  dataset: DatasetCardItem
  triggerRef: RefObject<HTMLButtonElement | null>
  canEdit: boolean
}) {
  const { t } = useTranslation(['knowledgeUpgrade'])
  const knowledgeUpgrade = useKnowledgeUpgrade()
  const canUpgrade =
    knowledgeUpgrade.enabled && canEdit && dataset.knowledge_fs_upgrade?.can_upgrade === true

  if (!canUpgrade) return null

  return (
    <>
      <MenuItem
        className="gap-2 text-text-accent"
        onClick={() => knowledgeUpgrade.requestUpgrade(dataset, triggerRef)}
      >
        <span aria-hidden className="i-ri-arrow-up-circle-line size-4" />
        {t(($) => $['upgrade.menuLabel'], { ns: 'knowledgeUpgrade' })}
      </MenuItem>
      <MenuSeparator />
    </>
  )
}

export function ChatCitationKnowledgeFsActionSlot({
  className,
  source,
}: {
  source: {
    dataset_id: string
    document_asset_id?: string | null
    document_id: string
    document_revision?: number | null
    document_version?: number | null
    segment_id: string
  }
  className: string
}) {
  const { t } = useTranslation(['knowledgeCitation', 'common'])
  const navigate = useNavigate()
  const [isResolving, setIsResolving] = useState(false)

  if (typeof source.document_revision === 'number') {
    return (
      <Link
        to={newKnowledgeDocumentDetailPath(source.dataset_id, source.document_id, {
          chunkId: source.segment_id,
          revision: source.document_revision,
        })}
        className={className}
      >
        {t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })}
        <i className="ms-1 i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      </Link>
    )
  }

  const handleOpen = async () => {
    if (isResolving) return
    setIsResolving(true)
    try {
      const citation = await resolveLogicalDocumentCitation({
        documentAssetId: source.document_asset_id ?? source.document_id,
        documentVersion: source.document_version ?? undefined,
        knowledgeSpaceId: source.dataset_id,
      })
      if (!citation) {
        toast.error(t(($) => $.documentNotFoundDescription, { ns: 'knowledgeCitation' }))
        return
      }
      void navigate(
        newKnowledgeDocumentDetailPath(source.dataset_id, citation.documentId, {
          chunkId: source.segment_id,
          revision: citation.revision,
        }),
      )
    } catch (error) {
      toast.error(
        getErrorMessage(error) ??
          t(($) => $.documentLoadErrorDescription, { ns: 'knowledgeCitation' }),
      )
    } finally {
      setIsResolving(false)
    }
  }

  return (
    <Button
      variant="ghost-accent"
      size="sm"
      className={className}
      loading={isResolving}
      onClick={() => void handleOpen()}
    >
      {t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })}
      {!isResolving && (
        <i className="i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      )}
    </Button>
  )
}

export function McpAuthorizeKnowledgeConsentSlot(props: {
  data: NonNullable<McpAuthorizationResponse['knowledge_bases']>
  value: KnowledgeBasesConsentAnswer | undefined
  onChange: (value: KnowledgeBasesConsentAnswer | undefined) => void
  disabled: boolean
  error: unknown
}) {
  return <KnowledgeBaseConsent {...props} />
}
