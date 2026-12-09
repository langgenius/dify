'use client'

import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { TemplateCreatePayload } from '../template-create-dialog'
import type { AppType } from '@/app/components/apps/app-type'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { memo, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import AppTypeSelector from '@/app/components/app/type-selector'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import TryApp from '@/app/components/explore/try-app'
import { canImportAgentsAtom, workspacePermissionKeysAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { TemplateCreateDialog } from '../template-create-dialog'
import AppCard from './app-card'
import Sidebar, { AppCategoryLabel } from './categories'
import { AppCategories } from './constants'

type AppsProps = {
  onCreateFromBlank?: () => void
  /** Called after a successful import, before the redirect. Without it the picker stays open. */
  onCreated?: () => void
  templateMode?: 'agent'
}

const Apps = ({ onCreateFromBlank, onCreated, templateMode }: AppsProps) => {
  const { t } = useTranslation(['app', 'common'])
  const locale = useLocale()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canImportAgents = useAtomValue(canImportAgentsAtom)
  const canCreateAppFromTemplate = hasPermission(
    workspacePermissionKeys,
    'app.create_and_management',
  )
  const canCreateTemplate = (mode?: string | null) =>
    mode === 'agent' ? canImportAgents : canCreateAppFromTemplate
  const allCategoriesEn = AppCategories.RECOMMENDED

  const [keywords, setKeywords] = useState('')
  const debouncedKeywords = useDebouncedValue(keywords, 500)
  const searchKeywords = keywords ? debouncedKeywords : ''
  const searchInputRef = useRef<HTMLInputElement>(null)

  const handleClearSearch = () => {
    setKeywords('')
    searchInputRef.current?.focus()
  }

  const [currentType, setCurrentType] = useState<AppType[]>([])
  const [currCategory, setCurrCategory] = useState<string>(allCategoriesEn)

  const { data, isLoading } = useQuery(
    consoleQuery.explore.apps.get.queryOptions({
      input: { query: { language: locale } },
    }),
  )
  const allList = useMemo(
    () =>
      [...(data?.recommended_apps ?? [])]
        .filter((item) =>
          templateMode ? item.app?.mode === templateMode : item.app?.mode !== 'agent',
        )
        .sort((a, b) => (a.position ?? 0) - (b.position ?? 0)),
    [data?.recommended_apps, templateMode],
  )

  const visibleCategories = useMemo(() => {
    if (!data) return []

    const categoriesWithApps = new Set<string>()
    allList.forEach((app) => {
      app.categories?.forEach((category) => categoriesWithApps.add(category))
    })

    return data.categories.filter((category) => categoriesWithApps.has(category))
  }, [data, allList])

  const activeCategory = visibleCategories.includes(currCategory) ? currCategory : allCategoriesEn

  const filteredList = useMemo(() => {
    if (!data) return []
    const filteredByCategory = allList.filter((item) => {
      if (activeCategory === allCategoriesEn) return true
      return item.categories?.includes(activeCategory) ?? false
    })
    if (currentType.length === 0) return filteredByCategory
    return filteredByCategory.filter((item) => {
      if (currentType.includes('chat') && item.app?.mode === 'chat') return true
      if (currentType.includes('advanced-chat') && item.app?.mode === 'advanced-chat') return true
      if (currentType.includes('agent-chat') && item.app?.mode === 'agent-chat') return true
      if (currentType.includes('completion') && item.app?.mode === 'completion') return true
      if (currentType.includes('workflow') && item.app?.mode === 'workflow') return true
      return false
    })
  }, [currentType, activeCategory, allCategoriesEn, data, allList])

  const searchFilteredList = useMemo(() => {
    if (!searchKeywords || !filteredList || filteredList.length === 0) return filteredList

    const lowerCaseSearchKeywords = searchKeywords.toLowerCase()

    return filteredList.filter(
      (item) =>
        item.app &&
        [item.app.name, item.description].some((value) =>
          value?.toLowerCase().includes(lowerCaseSearchKeywords),
        ),
    )
  }, [searchKeywords, filteredList])

  const [createHandle] = useState(() => createDialogHandle<TemplateCreatePayload>())
  const [previewHandle] = useState(() => createDialogHandle<RecommendedAppResponse>())
  const canCreateMode = (mode: string) =>
    canCreateTemplate(mode) && (templateMode ? mode === templateMode : mode !== 'agent')
  const openCreate = (app: RecommendedAppResponse) =>
    createHandle.openWithPayload({ app, source: 'studio_template_list' })

  if (isLoading) {
    return (
      <div className="flex h-full items-center">
        <LoadingPlaceholder />
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-divider-burn py-3">
        <div className="min-w-45 ps-5">
          <span className="title-xl-semi-bold text-text-primary">
            {t(($) => $['newApp.startFromTemplate'], { ns: 'app' })}
          </span>
        </div>
        <div className="flex max-w-137 flex-1 items-center rounded-xl border border-components-panel-border bg-components-panel-bg-blur p-1.5 shadow-md">
          {!templateMode && (
            <>
              <AppTypeSelector value={currentType} onChange={setCurrentType} />
              <div className="h-3.5">
                <Separator decorative className="mx-2" orientation="vertical" />
              </div>
            </>
          )}
          <InputGroup className="flex-1 bg-transparent hover:border-transparent hover:bg-transparent">
            <InputGroupInput
              ref={searchInputRef}
              type="search"
              name="query"
              autoComplete="off"
              enterKeyHint="search"
              aria-label={t(($) => $['newAppFromTemplate.searchAllTemplate'], { ns: 'app' })}
              className="[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
              placeholder={t(($) => $['newAppFromTemplate.searchAllTemplate'], { ns: 'app' })}
              value={keywords}
              onValueChange={setKeywords}
            />
            {keywords && (
              <InputGroupAddon align="inline-end" className="ps-0.75 pe-1.25">
                <IconButton
                  size="sm"
                  aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
                  className="text-text-quaternary hover:bg-transparent hover:text-text-tertiary focus-visible:bg-components-input-bg-hover focus-visible:-outline-offset-2"
                  onClick={handleClearSearch}
                >
                  <span aria-hidden className="i-ri-close-circle-fill size-3.5" />
                </IconButton>
              </InputGroupAddon>
            )}
          </InputGroup>
        </div>
        <div className="h-8 w-45"></div>
      </div>
      <div className="relative flex flex-1 overflow-y-auto">
        {!searchKeywords && (
          <div className="h-full w-50 p-4">
            <Sidebar
              current={activeCategory}
              categories={visibleCategories}
              onClick={(category) => {
                setCurrCategory(category)
              }}
              onCreateFromBlank={onCreateFromBlank}
            />
          </div>
        )}
        <div className="h-full flex-1 shrink-0 grow overflow-auto border-s border-divider-burn p-6 pt-2">
          {searchFilteredList && searchFilteredList.length > 0 && (
            <>
              <div className="pt-4 pb-1">
                {searchKeywords ? (
                  <p className="title-md-semi-bold text-text-tertiary">
                    {searchFilteredList.length > 1
                      ? t(($) => $['newApp.foundResults'], {
                          ns: 'app',
                          count: searchFilteredList.length,
                        })
                      : t(($) => $['newApp.foundResult'], {
                          ns: 'app',
                          count: searchFilteredList.length,
                        })}
                  </p>
                ) : (
                  <div className="flex h-5.5 items-center">
                    <AppCategoryLabel
                      category={activeCategory}
                      className="title-md-semi-bold text-text-primary"
                    />
                  </div>
                )}
              </div>
              <div className="grid shrink-0 grid-cols-[repeat(auto-fill,minmax(296px,1fr))] content-start gap-3">
                {searchFilteredList.map((app) => (
                  <AppCard
                    key={app.app_id}
                    app={app}
                    canCreate={canCreateTemplate(app.app?.mode)}
                    onPreview={() => previewHandle.openWithPayload(app)}
                    onCreate={() => openCreate(app)}
                  />
                ))}
              </div>
            </>
          )}
          {(!searchFilteredList || searchFilteredList.length === 0) && <NoTemplateFound />}
        </div>
      </div>
      <TemplateCreateDialog
        handle={createHandle}
        canCreateMode={canCreateMode}
        onCompleted={onCreated}
      />
      <TryApp
        handle={previewHandle}
        canCreate={(app) => canCreateTemplate(app.app?.mode)}
        onCreate={(app) => {
          previewHandle.close()
          openCreate(app)
        }}
      />
    </div>
  )
}

export default memo(Apps)

function NoTemplateFound() {
  const { t } = useTranslation(['app'])
  return (
    <div className="w-full rounded-lg bg-workflow-process-bg p-4">
      <div className="mb-2 inline-flex size-8 items-center justify-center rounded-lg bg-components-card-bg shadow-lg">
        <span aria-hidden className="i-ri-robot-2-line size-5 text-text-tertiary" />
      </div>
      <p className="title-md-semi-bold text-text-primary">
        {t(($) => $['newApp.noTemplateFound'], { ns: 'app' })}
      </p>
      <p className="system-sm-regular text-text-tertiary">
        {t(($) => $['newApp.noTemplateFoundTip'], { ns: 'app' })}
      </p>
    </div>
  )
}
