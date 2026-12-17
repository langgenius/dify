'use client'

import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { AppListCreationDialog } from './app-list-creation-modals'
import type { AppListQuery } from './queries'
import type { AppListUrlQuery } from './query-params'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import dynamic from 'next/dynamic'
import { throttle, useQueryStates } from 'nuqs'
import { useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { AppImportFileDrop } from '@/features/app-creation/app-import-file-drop'
import { useDifyBuilderAvailability } from '@/features/dify-builder/use-enabled'
import { AppRetention } from '@/features/subscription-downgrade/app-retention'
import { CheckResultToast } from '@/hooks/use-pay'
import { hasPermission } from '@/utils/permission'
import { AppListCatalog } from './app-list-catalog'
import { AppListCreationModals } from './app-list-creation-modals'
import { AppListHeader } from './app-list-header'
import { AppListPlanNotice } from './app-list-plan-notice'
import { supportsPublishStatusFilter } from './app-type'
import { APP_LIST_SEARCH_DEBOUNCE_MS } from './constants'
import { StudioListNavigation } from './list-navigation'
import { buildAppListQueryInput } from './queries'
import { appCreationQueryParsers, appListQueryParsers, serializeAppListQuery } from './query-params'
import { useAppListPlanLimits } from './use-app-list-plan-limits'

const TagManagementDialog = dynamic(
  () =>
    import('@/features/tag-management/tag-management-dialog').then(
      (mod) => mod.TagManagementDialog,
    ),
  { ssr: false },
)

// Marks a creation history entry that the list pushed over its own entry, so closing can
// go back to it. It lives in history.state because Back and Forward restore it with the entry.
const PUSHED_CREATION_ENTRY = 'difyPushedAppCreation'
const isPushedCreationEntry = () => window.history.state?.[PUSHED_CREATION_ENTRY] === true
const markPushedCreationEntry = () =>
  window.history.replaceState({ ...window.history.state, [PUSHED_CREATION_ENTRY]: true }, '')

type AppListSortBy = NonNullable<AppListQuery['sort_by']>
type AppListCategory = AppListUrlQuery['category']

type Props = {
  onCreateLearnDify?: (app: RecommendedAppResponse) => void
  onTryLearnDify?: (app: RecommendedAppResponse) => void
}

export function List({ onCreateLearnDify, onTryLearnDify }: Props) {
  const { t } = useTranslation(['app', 'billing'])
  const plan = useAppListPlanLimits()
  const [showCreationLimitDialog, setShowCreationLimitDialog] = useState(false)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { enabled: isBuilderEnabled, isPending: isBuilderFeaturePending } =
    useDifyBuilderAvailability()

  const [urlQuery, setUrlQuery] = useQueryStates(appListQueryParsers)
  const normalizedQuery: AppListUrlQuery = supportsPublishStatusFilter(urlQuery.category)
    ? urlQuery
    : { ...urlQuery, published: 'all' }
  const {
    category,
    keywords,
    creatorIDs,
    tagIDs,
    sort_by: sortBy,
    published: publishStatus,
  } = normalizedQuery
  const debouncedKeywords = useDebouncedValue(keywords, APP_LIST_SEARCH_DEBOUNCE_MS)
  const scrollViewportRef = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const [showTagManagementDialog, setShowTagManagementDialog] = useState(false)
  const [creationQuery, setCreationQuery] = useQueryStates(appCreationQueryParsers)
  // DSL import has no URL; it holds the file dropped on the list, if any.
  const [dslImport, setDSLImport] = useState<{ droppedFile?: File } | null>(null)
  const creationDialog: AppListCreationDialog = dslImport
    ? { type: 'dsl', ...dslImport }
    : creationQuery.create && { type: creationQuery.create }
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const creationRestricted = canCreateApp && plan.showCreationLimit
  const hasActiveFilters =
    category !== 'all' ||
    tagIDs.length > 0 ||
    keywords.trim().length > 0 ||
    debouncedKeywords.trim().length > 0 ||
    creatorIDs.length > 0 ||
    publishStatus !== 'all'

  const appListQuery = useMemo<AppListQuery>(
    () =>
      buildAppListQueryInput({
        category,
        creatorIDs,
        keywords: debouncedKeywords,
        published: publishStatus,
        sort_by: sortBy,
        tagIDs,
      }),
    [category, creatorIDs, debouncedKeywords, publishStatus, sortBy, tagIDs],
  )

  const resetCatalogScroll = () => {
    scrollViewportRef.current?.scrollTo({ top: 0 })
  }
  const changeCategory = (nextCategory: AppListCategory) => {
    resetCatalogScroll()
    void setUrlQuery({
      category: nextCategory,
      published: supportsPublishStatusFilter(nextCategory) ? publishStatus : 'all',
    })
  }
  const changeTagIDs = (nextTagIDs: string[]) => {
    resetCatalogScroll()
    void setUrlQuery({ tagIDs: nextTagIDs })
  }
  const changeKeywords = (nextKeywords: string) => {
    resetCatalogScroll()
    void setUrlQuery({ keywords: nextKeywords })
  }
  const changeCreatorIDs = (nextCreatorIDs: string[]) => {
    resetCatalogScroll()
    void setUrlQuery({ creatorIDs: nextCreatorIDs })
  }
  const changeSortBy = (nextSortBy: AppListSortBy) => {
    resetCatalogScroll()
    void setUrlQuery({ sort_by: nextSortBy })
  }
  const changePublishStatus = (nextPublishStatus: AppListUrlQuery['published']) => {
    resetCatalogScroll()
    void setUrlQuery({ published: nextPublishStatus })
  }

  const openCreationDialog = useCallback(
    async (create: 'blank' | 'template') => {
      if (!canCreateApp) return
      if (creationRestricted) {
        setShowCreationLimitDialog(true)
        return
      }
      const switching = creationQuery.create !== null
      const pushed = !switching || isPushedCreationEntry()
      await setCreationQuery({ create, mode: null }, { history: switching ? 'replace' : 'push' })
      if (pushed) markPushedCreationEntry()
    },
    [canCreateApp, creationQuery.create, creationRestricted, setCreationQuery],
  )
  const openCreateBlankModal = useCallback(
    () => void openCreationDialog('blank'),
    [openCreationDialog],
  )
  const openCreateTemplateDialog = useCallback(
    () => void openCreationDialog('template'),
    [openCreationDialog],
  )
  const closeCreationDialog = useCallback(() => {
    if (dslImport) {
      setDSLImport(null)
    } else if (isPushedCreationEntry()) {
      window.history.back()
    } else {
      // Opened from a link or a reload: clear the query without leaving the page.
      void setCreationQuery(null, { history: 'replace' })
    }
  }, [dslImport, setCreationQuery])
  const openCreateFromDSLModal = useCallback(() => {
    if (!canCreateApp) return
    if (creationRestricted) {
      setShowCreationLimitDialog(true)
      return
    }
    setDSLImport({})
  }, [canCreateApp, creationRestricted])
  const openTagManagement = useCallback(() => setShowTagManagementDialog(true), [])

  return (
    <StudioListNavigation
      path="/apps"
      href={serializeAppListQuery('/apps', normalizedQuery)}
      flush={() =>
        setUrlQuery(normalizedQuery, { history: 'replace', limitUrlUpdates: throttle(0) })
      }
    >
      <AppImportFileDrop
        disabled={!canCreateApp || creationRestricted}
        onFileSelect={(file) => setDSLImport({ droppedFile: file })}
        className="flex h-0 min-h-0 shrink-0 grow flex-col bg-background-body"
      >
        <div
          ref={scrollViewportRef}
          role="region"
          aria-labelledby={titleId}
          tabIndex={-1}
          className="flex min-h-0 grow flex-col overflow-x-hidden overflow-y-auto overscroll-contain outline-hidden"
        >
          <AppListHeader
            titleId={titleId}
            category={category}
            tagIDs={tagIDs}
            keywords={keywords}
            creatorIDs={creatorIDs}
            sortBy={sortBy}
            publishStatus={publishStatus}
            isBuilderEnabled={isBuilderEnabled}
            isBuilderFeaturePending={isBuilderFeaturePending}
            onCategoryChange={changeCategory}
            onTagIDsChange={changeTagIDs}
            onKeywordsChange={changeKeywords}
            onCreatorIDsChange={changeCreatorIDs}
            onSortByChange={changeSortBy}
            onPublishStatusChange={changePublishStatus}
            onCreateBlank={openCreateBlankModal}
            onCreateTemplate={openCreateTemplateDialog}
            onImportDSL={openCreateFromDSLModal}
            onOpenTagManagement={openTagManagement}
            showCreateButton={canCreateApp}
            onOpenCreationLimit={
              creationRestricted ? () => setShowCreationLimitDialog(true) : undefined
            }
          />
          <AppRetention
            fallback={
              plan.exceededLimit !== null && (
                <AppListPlanNotice limit={plan.exceededLimit} canUpgrade={plan.canUpgrade} />
              )
            }
          />
          <AppListCatalog
            appListQuery={appListQuery}
            canCreateApp={canCreateApp}
            canUpgrade={plan.canUpgrade}
            creationRestricted={creationRestricted}
            hasActiveFilters={hasActiveFilters}
            isBuilderEnabled={isBuilderEnabled && !creationRestricted}
            isBuilderFeaturePending={isBuilderFeaturePending && !creationRestricted}
            onCreateBlank={openCreateBlankModal}
            onCreateLearnDify={
              creationRestricted ? () => setShowCreationLimitDialog(true) : onCreateLearnDify
            }
            onCreateTemplate={openCreateTemplateDialog}
            onImportDSL={openCreateFromDSLModal}
            onOpenTagManagement={openTagManagement}
            onTryLearnDify={onTryLearnDify}
            scrollViewportRef={scrollViewportRef}
          />
        </div>

        <CheckResultToast />
        <TagManagementDialog
          type="app"
          show={showTagManagementDialog}
          onClose={() => setShowTagManagementDialog(false)}
        />
      </AppImportFileDrop>

      <AppListCreationModals
        canCreateApp={canCreateApp && !creationRestricted}
        defaultMode={creationQuery.mode ?? (category === 'all' ? 'advanced-chat' : category)}
        dialog={creationDialog}
        onOpenChange={(open) => {
          if (!open) closeCreationDialog()
        }}
        onOpenBlank={openCreateBlankModal}
        onOpenTemplate={openCreateTemplateDialog}
      />
      {creationRestricted && (
        <PlanLimitDialog
          title={t(($) => $['studio.activeAppLimit.dialogTitle'])}
          description={
            plan.canUpgrade
              ? t(($) => $['studio.activeAppLimit.dialogDescription'])
              : t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })
          }
          upgradeLabelKey={plan.canUpgrade ? undefined : null}
          open={showCreationLimitDialog || !!creationDialog}
          onClose={() => {
            setShowCreationLimitDialog(false)
            if (creationDialog) closeCreationDialog()
          }}
        />
      )}
    </StudioListNavigation>
  )
}
