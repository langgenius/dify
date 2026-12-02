'use client'

import type { GetAppsData } from '@dify/contracts/api/console/apps/types.gen'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { AppListCreationDialog } from './app-list-creation-modals'
import type { AppListUrlQuery } from './query-params'
import { useDebounce } from 'ahooks'
import { useAtomValue } from 'jotai'
import dynamic from 'next/dynamic'
import { throttle, useQueryStates } from 'nuqs'
import { useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FileDrop } from '@/app/components/base/file-drop'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { CheckResultToast } from '@/hooks/use-pay'
import { hasPermission } from '@/utils/permission'
import { AppListCatalog } from './app-list-catalog'
import { AppListCreationModals } from './app-list-creation-modals'
import { AppListHeader } from './app-list-header'
import { AppListPlanNotice } from './app-list-plan-notice'
import { APP_LIST_SEARCH_DEBOUNCE_MS } from './constants'
import { StudioListNavigation } from './list-navigation'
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

type AppListQuery = NonNullable<GetAppsData['query']>
type AppListSortBy = NonNullable<AppListQuery['sort_by']>
type AppListCategory = AppListUrlQuery['category']

type Props = Readonly<{
  onCreateLearnDify?: (app: RecommendedAppResponse) => void
  onTryLearnDify?: (app: RecommendedAppResponse) => void
}>

export function List({ onCreateLearnDify, onTryLearnDify }: Props) {
  const { t } = useTranslation(['app', 'billing', 'datasetCreation'])
  const plan = useAppListPlanLimits()
  const [showCreationLimitDialog, setShowCreationLimitDialog] = useState(false)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)

  const [urlQuery, setUrlQuery] = useQueryStates(appListQueryParsers)
  const { category, keywords, creatorIDs, tagIDs, sort_by: sortBy } = urlQuery
  const debouncedKeywords = useDebounce(keywords, { wait: APP_LIST_SEARCH_DEBOUNCE_MS })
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
    creatorIDs.length > 0

  const appListQuery = useMemo<AppListQuery>(
    () => ({
      page: 1,
      limit: 30,
      name: debouncedKeywords,
      sort_by: sortBy,
      ...(tagIDs.length ? { tag_ids: tagIDs } : {}),
      ...(creatorIDs.length ? { creator_ids: creatorIDs } : {}),
      ...(category !== 'all' ? { mode: category } : {}),
    }),
    [category, creatorIDs, debouncedKeywords, sortBy, tagIDs],
  )

  const resetCatalogScroll = () => {
    scrollViewportRef.current?.scrollTo({ top: 0 })
  }
  const changeCategory = (nextCategory: AppListCategory) => {
    resetCatalogScroll()
    void setUrlQuery({ category: nextCategory })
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

  // Opening pushes a history entry and switching between blank and template replaces it,
  // so closing (or Back) returns to the list in one step. Blank creation defaults to the
  // selected category; `mode` is only for links from elsewhere.
  const openCreationDialog = useCallback(
    async (create: 'blank' | 'template') => {
      if (!canCreateApp) return
      if (creationRestricted) {
        setShowCreationLimitDialog(true)
        return
      }
      const switching = creationQuery.create !== null
      // Replacing the entry drops its state, so carry the mark over when switching.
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
      href={serializeAppListQuery('/apps', urlQuery)}
      flush={() => setUrlQuery(urlQuery, { history: 'replace', limitUrlUpdates: throttle(0) })}
    >
      <FileDrop
        accept=".yaml,.yml,.ifpkg"
        disabled={!canCreateApp || creationRestricted}
        onFileSelect={(file) => setDSLImport({ droppedFile: file })}
        onFilesReject={(rejections) => {
          toast.error(
            rejections.some(({ reason }) => reason === 'count')
              ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
              : t(($) => $['dslUploader.invalidFileType'], {
                  ns: 'app',
                  types: '.yaml, .yml, .ifpkg',
                }),
          )
        }}
        className="group/dsl-drop relative flex h-0 min-h-0 shrink-0 grow flex-col bg-background-body"
      >
        <div className="pointer-events-none absolute inset-0 z-50 m-0.5 hidden rounded-2xl border-2 border-dashed border-components-dropzone-border-accent bg-[rgba(21,90,239,0.14)] p-2 group-data-dragging/dsl-drop:block"></div>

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
            onCategoryChange={changeCategory}
            onTagIDsChange={changeTagIDs}
            onKeywordsChange={changeKeywords}
            onCreatorIDsChange={changeCreatorIDs}
            onSortByChange={changeSortBy}
            onCreateBlank={openCreateBlankModal}
            onCreateTemplate={openCreateTemplateDialog}
            onImportDSL={openCreateFromDSLModal}
            onOpenTagManagement={openTagManagement}
            showCreateButton={canCreateApp}
            onOpenCreationLimit={
              creationRestricted ? () => setShowCreationLimitDialog(true) : undefined
            }
          />
          {plan.showNotice && (
            <AppListPlanNotice
              limit={plan.limit}
              canUpgrade={plan.canUpgrade}
              preview={plan.preview}
            />
          )}
          <AppListCatalog
            appListQuery={appListQuery}
            canCreateApp={canCreateApp}
            canUpgrade={plan.canUpgrade}
            hasActiveFilters={hasActiveFilters}
            onCreateBlank={openCreateBlankModal}
            onCreateLearnDify={onCreateLearnDify}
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
      </FileDrop>

      <AppListCreationModals
        canCreateApp={canCreateApp && !creationRestricted}
        defaultMode={creationQuery.mode ?? category}
        dialog={creationDialog}
        onClose={closeCreationDialog}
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
