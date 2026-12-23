'use client'

import type { CSSProperties, ReactNode } from 'react'
import type { KnowledgeFsApiAccessStatus } from './api-access-dialog'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DatasetApiKeyDialogContent } from '@/app/components/api-key/dataset-api-key-dialog-content'
import { useDatasetApiKeyMutations } from '@/app/components/api-key/use-dataset-api-key-mutations'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import useDocumentTitle from '@/hooks/use-document-title'
import Link from '@/next/link'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { hasPermission } from '@/utils/permission'
import { KnowledgeSpaceIcon } from '../components/knowledge-space-icon'
import {
  newKnowledgeDetailPath,
  newKnowledgeDocumentsPath,
  newKnowledgeListPath,
  newKnowledgeOverviewPath,
  newKnowledgeQualityPath,
  newKnowledgeRetrievalTestPath,
  newKnowledgeSettingsPath,
  newKnowledgeTidyPath,
} from '../routes'
import { KnowledgeFsApiAccessDialogContent } from './api-access-dialog'
import { KnowledgeSpaceProvider } from './provider'

const knowledgeSpacePageTitle = (
  pathname: string,
  t: ReturnType<typeof useTranslation<'knowledgeSpace'>>['t'],
  tCommon: ReturnType<typeof useTranslation<'common'>>['t'],
) => {
  const [, root, view, , section, detail] = pathname.split('/')
  if (root !== 'datasets' || view !== 'new') return t(($) => $.knowledge, { ns: 'dataset' })

  if (!section) return t(($) => $.overviewTitle)
  if (section === 'sources' && detail === 'new') return t(($) => $.addSource)
  if (section === 'sources') return t(($) => $.sources)
  if (section === 'documents') return t(($) => $.documents)
  if (section === 'retrieval') return t(($) => $['retrievalTest.title'])
  if (section === 'tidy') return t(($) => $['tidy.name'])
  if (section === 'quality') return t(($) => $.quality)
  if (section === 'settings') return tCommon(($) => $['datasetMenus.settings'])

  return t(($) => $.knowledge, { ns: 'dataset' })
}

const isDocumentDetailPath = (pathname: string) =>
  /^\/datasets\/new\/[^/]+\/documents\/[^/]+\/?$/.test(pathname)

function KnowledgeSpacePageTitle({ title }: { title: string }) {
  useDocumentTitle(title)

  return null
}

export function KnowledgeSpaceShell({
  children,
  knowledgeSpaceId,
}: {
  children: ReactNode
  knowledgeSpaceId: string
}) {
  const { t } = useTranslation(['knowledgeSpace', 'dataset'])
  const { t: tDataset } = useTranslation(['dataset'])
  const { t: tCommon } = useTranslation(['common', 'navigation'])
  const describeRequestError = useRequestErrorDescriber()
  const [sidebarExpanded, setSidebarExpanded] = useState(true)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManageApiKey = hasPermission(workspacePermissionKeys, 'dataset.api_key.manage')
  const [apiAccessDialog] = useState(() => createDialogHandle())
  const [apiKeyDialog] = useState(() => createDialogHandle())
  const apiAccessTriggerRef = useRef<HTMLButtonElement>(null)
  const apiKeyMutations = useDatasetApiKeyMutations()
  const pathname = usePathname()
  const knowledgeSpaceQuery = useQuery({
    ...consoleQuery.knowledgeFs.spaces.byControlSpaceId.get.queryOptions({
      input: { params: { control_space_id: knowledgeSpaceId } },
    }),
    // Any failure replaces the space with its own error page, even over cached data.
    meta: { errorToast: false },
    refetchInterval: (query) => (query.state.data?.state === 'provisioning' ? 1000 : false),
    retry: (failureCount, error) => {
      const status = getHttpErrorStatus(error)
      if (status === 403 || status === 404) return false

      return failureCount < 3
    },
  })
  const canManageAccess = (knowledgeSpaceQuery.data?.permission_keys ?? []).includes(
    'knowledge_space_access_config',
  )
  const externalAccessQuery = useQuery({
    ...consoleQuery.knowledgeFs.spaces.byControlSpaceId.externalAccess.get.queryOptions({
      input: { params: { control_space_id: knowledgeSpaceId } },
    }),
    enabled: canManageAccess && knowledgeSpaceQuery.data?.state === 'active',
  })
  const apiAccessStatus: KnowledgeFsApiAccessStatus = !canManageAccess
    ? 'unavailable'
    : externalAccessQuery.isPending
      ? 'loading'
      : externalAccessQuery.isError || !externalAccessQuery.data
        ? 'unavailable'
        : externalAccessQuery.data.service_api_enabled === true
          ? 'active'
          : 'inactive'
  const knowledgeSpaceName =
    knowledgeSpaceQuery.data?.technical_summary?.name ?? t(($) => $.knowledge, { ns: 'dataset' })
  const pageTitle = knowledgeSpacePageTitle(pathname, t, tCommon)
  const documentTitle = `${pageTitle} · ${knowledgeSpaceName}`
  const documentTitleOwnedByChild =
    isDocumentDetailPath(pathname) &&
    !knowledgeSpaceQuery.isPending &&
    !knowledgeSpaceQuery.error &&
    !!knowledgeSpaceQuery.data
  const pageTitleElement = !documentTitleOwnedByChild ? (
    <KnowledgeSpacePageTitle title={documentTitle} />
  ) : null

  if (knowledgeSpaceQuery.isPending || knowledgeSpaceQuery.data?.state === 'provisioning')
    return (
      <>
        {pageTitleElement}
        <div className="flex min-h-0 min-w-0 flex-1 items-center justify-center">
          <LoadingPlaceholder />
        </div>
      </>
    )

  if (knowledgeSpaceQuery.error || !knowledgeSpaceQuery.data) {
    const status = getHttpErrorStatus(knowledgeSpaceQuery.error)
    const notFound = status === 403 || status === 404
    return (
      <>
        {pageTitleElement}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col items-center justify-center px-6 text-center">
          <span aria-hidden className="i-ri-book-open-line size-8 text-text-tertiary" />
          <h1 className="mt-4 title-2xl-semi-bold text-text-primary">
            {t(($) => (notFound ? $.notFoundTitle : $.detailErrorTitle))}
          </h1>
          <p className="mt-2 max-w-md body-sm-regular text-text-tertiary">
            {notFound
              ? t(($) => $.notFoundDescription)
              : describeRequestError(
                  knowledgeSpaceQuery.error,
                  t(($) => $.detailErrorDescription),
                )}
          </p>
          <div className="mt-5 flex gap-2">
            <Link href={newKnowledgeListPath} className={buttonVariants()}>
              {t(($) => $.backToList)}
            </Link>
            {!notFound && (
              <Button variant="primary" onClick={() => void knowledgeSpaceQuery.refetch()}>
                {tCommon(($) => $['operation.retry'])}
              </Button>
            )}
          </div>
        </div>
      </>
    )
  }

  const sourcesPath = newKnowledgeDetailPath(knowledgeSpaceId)
  const overviewPath = newKnowledgeOverviewPath(knowledgeSpaceId)
  const documentsPath = newKnowledgeDocumentsPath(knowledgeSpaceId)
  const retrievalTestPath = newKnowledgeRetrievalTestPath(knowledgeSpaceId)
  const tidyPath = newKnowledgeTidyPath(knowledgeSpaceId)
  const tidyActive = pathname === tidyPath
  const qualityPath = newKnowledgeQualityPath(knowledgeSpaceId)
  const settingsPath = newKnowledgeSettingsPath(knowledgeSpaceId)
  const overviewActive = pathname === overviewPath
  const sourcesActive = pathname === sourcesPath || pathname.startsWith(`${sourcesPath}/`)
  const documentsActive = pathname === documentsPath || pathname.startsWith(`${documentsPath}/`)
  const retrievalTestActive =
    pathname === retrievalTestPath || pathname.startsWith(`${retrievalTestPath}/`)
  const qualityActive = pathname === qualityPath || pathname.startsWith(`${qualityPath}/`)
  const settingsActive = pathname === settingsPath || pathname.startsWith(`${settingsPath}/`)
  const navItemLayoutClassName =
    'flex h-8 shrink-0 items-center gap-2 rounded-lg ps-3 pe-1 system-sm-medium'
  const navItemClassName = cn(
    navItemLayoutClassName,
    'text-text-secondary outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid aria-[current=page]:bg-components-menu-item-bg-active aria-[current=page]:font-semibold aria-[current=page]:text-text-accent',
  )
  const navIcon = (className: string) => (
    <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
      <span className={cn('size-4.5', className)} />
    </span>
  )

  return (
    <div
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-clip bg-background-body py-1"
      style={
        {
          '--new-rag-sidebar-width': sidebarExpanded ? '248px' : '64px',
        } as CSSProperties
      }
    >
      {pageTitleElement}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-1 overflow-clip ps-1 sm:flex-row">
        <aside
          className={cn(
            'flex shrink-0 flex-col overflow-hidden rounded-lg bg-components-panel-bg shadow-xs transition-[width] motion-reduce:transition-none',
            sidebarExpanded ? 'sm:w-60' : 'sm:w-14',
          )}
        >
          <DetailSidebarTop
            expand={sidebarExpanded}
            onToggle={() => setSidebarExpanded((expanded) => !expanded)}
            returnHref={newKnowledgeListPath}
            returnLabel={tCommon(($) => $['menus.datasets'], { ns: 'navigation' })}
          />
          <div className="flex min-w-0 items-center px-1 py-2">
            <div
              className={cn(
                'flex min-w-0 flex-1 items-center rounded-xl p-2',
                sidebarExpanded ? 'gap-2' : 'justify-center',
              )}
            >
              <KnowledgeSpaceIcon
                background={knowledgeSpaceQuery.data.technical_summary?.icon_background}
                icon={knowledgeSpaceQuery.data.technical_summary?.icon}
                size="medium"
              />
              {sidebarExpanded && (
                <div className="flex min-w-0 flex-1">
                  <h1 className="truncate system-md-semibold text-text-secondary">
                    {knowledgeSpaceName}
                  </h1>
                </div>
              )}
            </div>
          </div>
          <nav
            className="grid grid-cols-3 gap-0.5 px-2 py-1 sm:flex sm:flex-1 sm:flex-col"
            aria-label={knowledgeSpaceName}
          >
            <Link
              href={overviewPath}
              aria-label={t(($) => $.overviewTitle)}
              aria-current={overviewActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(overviewActive ? 'i-ri-layout-grid-fill' : 'i-ri-layout-grid-line')}
              {sidebarExpanded && t(($) => $.overviewTitle)}
            </Link>
            <Link
              href={sourcesPath}
              aria-label={t(($) => $.sourceColumn)}
              aria-current={sourcesActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(sourcesActive ? 'i-ri-book-open-fill' : 'i-ri-book-open-line')}
              {sidebarExpanded && t(($) => $.sourceColumn)}
            </Link>
            <Link
              href={documentsPath}
              aria-label={t(($) => $.documentColumn)}
              aria-current={documentsActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(documentsActive ? 'i-ri-file-text-fill' : 'i-ri-file-text-line')}
              {sidebarExpanded && t(($) => $.documentColumn)}
            </Link>
            <Link
              href={retrievalTestPath}
              aria-label={t(($) => $['retrievalTest.title'], { ns: 'knowledgeSpace' })}
              aria-current={retrievalTestActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(retrievalTestActive ? 'i-ri-search-eye-fill' : 'i-ri-search-eye-line')}
              {sidebarExpanded && t(($) => $['retrievalTest.title'], { ns: 'knowledgeSpace' })}
            </Link>
            <Link
              href={qualityPath}
              aria-label={t(($) => $.quality)}
              aria-current={qualityActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(qualityActive ? 'i-ri-shield-check-fill' : 'i-ri-shield-check-line')}
              {sidebarExpanded && t(($) => $.quality)}
            </Link>
            <Link
              href={tidyPath}
              aria-label={t(($) => $['tidy.name'])}
              aria-current={tidyActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(tidyActive ? 'i-ri-sparkling-fill' : 'i-ri-sparkling-line')}
              {sidebarExpanded && t(($) => $['tidy.name'])}
            </Link>
            <Link
              href={settingsPath}
              aria-label={tCommon(($) => $['datasetMenus.settings'])}
              aria-current={settingsActive ? 'page' : undefined}
              className={cn(
                navItemClassName,
                sidebarExpanded ? 'justify-start' : 'justify-center px-0',
              )}
            >
              {navIcon(settingsActive ? 'i-ri-equalizer-2-fill' : 'i-ri-equalizer-2-line')}
              {sidebarExpanded && tCommon(($) => $['datasetMenus.settings'])}
            </Link>
          </nav>
          <div className={cn('shrink-0 py-2', sidebarExpanded ? 'px-3' : 'px-2')}>
            <DialogTrigger
              handle={apiAccessDialog}
              render={
                <Button
                  ref={apiAccessTriggerRef}
                  aria-label={t(($) => $.apiAgentAccess)}
                  variant="ghost"
                  className={cn(
                    navItemLayoutClassName,
                    'w-full border-[0.5px] border-components-panel-border text-text-secondary',
                    sidebarExpanded ? 'justify-start' : 'justify-center px-0',
                  )}
                >
                  {navIcon('i-custom-vender-knowledge-api-aggregate')}
                  {sidebarExpanded && (
                    <span className="min-w-0 flex-1 truncate text-start">
                      {t(($) => $.apiAgentAccess)}
                    </span>
                  )}
                  <span className="sr-only">
                    {apiAccessStatus === 'active'
                      ? t(($) => $.apiAccessActive)
                      : apiAccessStatus === 'inactive'
                        ? t(($) => $.apiAccessInactive)
                        : tDataset(($) => $.unavailable)}
                  </span>
                  {apiAccessStatus === 'loading' ? (
                    <Skeleton className="size-2 rounded-full" />
                  ) : (
                    <span
                      aria-hidden
                      className={cn(
                        'size-2 shrink-0 rounded-full',
                        apiAccessStatus === 'active'
                          ? 'bg-util-colors-green-green-500'
                          : 'bg-text-quaternary',
                      )}
                    />
                  )}
                </Button>
              }
            />
          </div>
        </aside>
        <section className="@container/knowledge-content mx-1 flex min-h-0 min-w-0 flex-1 overflow-clip rounded-lg bg-components-panel-bg shadow-xs">
          <KnowledgeSpaceProvider
            space={knowledgeSpaceQuery.data}
            refetch={async () => (await knowledgeSpaceQuery.refetch()).data}
          >
            {children}
          </KnowledgeSpaceProvider>
        </section>
      </div>
      <Dialog handle={apiAccessDialog}>
        <KnowledgeFsApiAccessDialogContent
          status={apiAccessStatus}
          knowledgeSpaceId={knowledgeSpaceId}
          onOpenApiKeys={() => {
            apiAccessDialog.close()
            apiKeyDialog.open(null)
          }}
        />
      </Dialog>
      <Dialog
        handle={apiKeyDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && apiKeyMutations.pending)
            details.cancel()
        }}
      >
        <DatasetApiKeyDialogContent
          canManage={canManageApiKey}
          finalFocus={apiAccessTriggerRef}
          mutations={apiKeyMutations}
        />
      </Dialog>
    </div>
  )
}
