'use client'

import type { GetAppsData } from '@dify/contracts/api/console/apps/types.gen'
import type { AppListUrlQuery } from './query-params'
import { Button } from '@langgenius/dify-ui/button'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { CreateAppMenu } from '@/app/components/app/create-app-menu'
import { SearchInput } from '@/app/components/base/search-input'
import {
  activeStepByStepTourGuideGroupAtom,
  activeStepByStepTourGuideIndexAtom,
  activeStepByStepTourTaskIdAtom,
} from '@/app/components/step-by-step-tour/state'
import {
  getStepByStepTourGuides,
  STEP_BY_STEP_TOUR_TARGETS,
} from '@/app/components/step-by-step-tour/target-registry'
import { TagFilter } from '@/features/tag-management/tag-filter'
import { AppSortFilter } from './app-sort-filter'
import { AppTypeFilter } from './app-type-filter'
import CreatorsFilter from './creators-filter'
import { StudioListLink } from './list-navigation'
import { useStudioListHref } from './list-navigation-state'
import { StudioListHeader } from './studio-list-header'

type AppListQuery = NonNullable<GetAppsData['query']>
type AppListCategory = AppListUrlQuery['category']
type AppListSortBy = NonNullable<AppListQuery['sort_by']>

type AppListHeaderProps = {
  titleId: string
  category: AppListCategory
  tagIDs: string[]
  keywords: string
  creatorIDs: string[]
  sortBy: AppListSortBy
  onCategoryChange: (category: AppListCategory) => void
  onTagIDsChange: (tagIDs: string[]) => void
  onKeywordsChange: (keywords: string) => void
  onCreatorIDsChange: (creatorIDs: string[]) => void
  onSortByChange: (sortBy: AppListSortBy) => void
  onCreateBlank: () => void
  onCreateTemplate: () => void
  onImportDSL: () => void
  onOpenTagManagement: () => void
  onOpenCreationLimit?: () => void
  showCreateButton: boolean
}

export function AppListHeader({
  titleId,
  category,
  tagIDs,
  keywords,
  creatorIDs,
  sortBy,
  onCategoryChange,
  onTagIDsChange,
  onKeywordsChange,
  onCreatorIDsChange,
  onSortByChange,
  onCreateBlank,
  onCreateTemplate,
  onImportDSL,
  onOpenTagManagement,
  onOpenCreationLimit,
  showCreateButton,
}: AppListHeaderProps) {
  const { t } = useTranslation(['app', 'common', 'navigation'])
  const snippetsHref = useStudioListHref('/snippets')
  const activeStepByStepTourTaskId = useAtomValue(activeStepByStepTourTaskIdAtom)
  const activeStepByStepTourGuideIndex = useAtomValue(activeStepByStepTourGuideIndexAtom)
  const activeStepByStepTourGuideGroup = useAtomValue(activeStepByStepTourGuideGroupAtom)
  const activeStudioGuides =
    activeStepByStepTourTaskId === 'studio' && activeStepByStepTourGuideGroup
      ? getStepByStepTourGuides('studio', activeStepByStepTourGuideGroup)
      : []
  const activeStudioGuide = activeStudioGuides[activeStepByStepTourGuideIndex ?? 0]
  const shouldOpenStepByStepTourCreateMenu =
    activeStudioGuide?.target === STEP_BY_STEP_TOUR_TARGETS.studioWithAppsCreate

  return (
    <StudioListHeader
      title={
        <div className="flex items-center">
          <h1 id={titleId} className="text-[18px]/[21.6px] font-semibold text-text-primary">
            {t(($) => $['menus.apps'], { ns: 'navigation' })}
          </h1>
        </div>
      }
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <AppTypeFilter value={category} onValueChange={onCategoryChange} />
          <TagFilter
            type="app"
            value={tagIDs}
            onChange={onTagIDsChange}
            onOpenTagManagement={onOpenTagManagement}
            showLeadingIcon={false}
            triggerClassName="min-w-0"
          />
          <CreatorsFilter value={creatorIDs} onChange={onCreatorIDsChange} />
          <AppSortFilter value={sortBy} onChange={onSortByChange} />
          <SearchInput
            className="w-50 max-w-full"
            value={keywords}
            onValueChange={onKeywordsChange}
            aria-label={t(($) => $['gotoAnything.actions.searchApplications'], { ns: 'app' })}
          />
        </div>
        <div className="ms-auto flex max-w-full min-w-0 flex-wrap items-center justify-end gap-2">
          <StudioListLink
            href={snippetsHref}
            className="inline-flex h-8 cursor-pointer items-center justify-center gap-1 rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-3.5 text-[13px] leading-4 font-medium whitespace-nowrap text-components-button-secondary-text shadow-xs outline-hidden backdrop-blur-[5px] hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover focus-visible:ring-2 focus-visible:ring-state-accent-solid"
          >
            <span aria-hidden className="i-ri-braces-line size-4 shrink-0" />
            {t(($) => $['studio.viewSnippets'], { ns: 'app' })}
          </StudioListLink>
          {showCreateButton && onOpenCreationLimit && (
            <Button
              variant="primary"
              size="medium"
              className="px-2 whitespace-nowrap shadow-xs shadow-shadow-shadow-3"
              aria-haspopup="dialog"
              onClick={onOpenCreationLimit}
            >
              <span aria-hidden className="i-ri-lock-line size-4 shrink-0" />
              <span>{t(($) => $['operation.create'], { ns: 'common' })}</span>
              <span aria-hidden className="i-ri-arrow-down-s-line size-4 shrink-0" />
            </Button>
          )}
          {showCreateButton && !onOpenCreationLimit && (
            <CreateAppMenu
              onCreateBlank={onCreateBlank}
              onCreateTemplate={onCreateTemplate}
              onImportDSL={onImportDSL}
              stepByStepTourControlledOpen={
                activeStudioGuide ? shouldOpenStepByStepTourCreateMenu : undefined
              }
              stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.studioWithAppsCreate}
              stepByStepTourHighlightPart={STEP_BY_STEP_TOUR_TARGETS.studioWithAppsCreateMenu}
            />
          )}
        </div>
      </div>
    </StudioListHeader>
  )
}
