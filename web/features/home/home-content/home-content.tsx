import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { StepByStepTourTaskId } from '@/app/components/step-by-step-tour/types'
import type { TemplateCreatePayload } from '@/features/app-creation/template-create-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { noop, useQueryClient, useSuspenseQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useQueryState } from 'nuqs'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import TryApp from '@/app/components/explore/try-app'
import {
  getStepByStepTourPermissionVariant,
  trackStepByStepTourEvent,
} from '@/app/components/step-by-step-tour/analytics'
import {
  activeStepByStepTourGuideIndexAtom,
  activeStepByStepTourTaskIdAtom,
  advanceStepByStepTourGuideAtom,
  completedStepByStepTourTaskIdsAtom,
  completeStepByStepTourTaskAtom,
  resetStepByStepTourSessionAtom,
} from '@/app/components/step-by-step-tour/state'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { STEP_BY_STEP_TOUR_TASKS } from '@/app/components/step-by-step-tour/tasks'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { useCanImportAgents } from '@/features/agent-v2/permissions'
import { TemplateCreateDialog } from '@/features/app-creation/template-create-dialog'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { HomeBanner } from '../banner/home-banner'
import { HomeIntro } from '../home-intro'
import { HomeShell } from '../home-shell'
import { homeExploreAppsQueryOptions, homeRecentAppsQueryOptions } from '../queries'
import { TemplateCard } from '../template-card'
import { HomeRecommendations } from './recommendations'
import { HomeTemplatesHeader } from './templates-header'

const HOME_STEP_BY_STEP_TOUR_TASK_ID = 'home' satisfies StepByStepTourTaskId

export function HomeContent() {
  const { t } = useTranslation(['explore', 'app'])
  const locale = useLocale()
  const queryClient = useQueryClient()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const [templatesQuery, recentAppsQuery] = useSuspenseQueries({
    queries: [homeExploreAppsQueryOptions(locale), homeRecentAppsQueryOptions()],
  })
  const templatesData = templatesQuery.data
  const continueWorkApps = recentAppsQuery.data.data
  const allCategoriesEn = t(($) => $['apps.allCategories'], { ns: 'explore', lng: 'en' })
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const canImportAgents = useCanImportAgents()
  const canCreateTemplate = useCallback(
    (mode?: string | null) => (mode === 'agent' ? canImportAgents : canCreateApp),
    [canCreateApp, canImportAgents],
  )
  const activeStepByStepTourTaskId = useAtomValue(activeStepByStepTourTaskIdAtom)
  const activeStepByStepTourGuideIndex = useAtomValue(activeStepByStepTourGuideIndexAtom)
  const completedStepByStepTourTaskIds = useAtomValue(completedStepByStepTourTaskIdsAtom)
  const advanceStepByStepTourGuide = useSetAtom(advanceStepByStepTourGuideAtom)
  const completeStepByStepTourTask = useSetAtom(completeStepByStepTourTaskAtom)
  const resetStepByStepTourSession = useSetAtom(resetStepByStepTourSessionAtom)
  const trackHomeTourCompleted = useCallback(
    (
      completedTaskIds: StepByStepTourTaskId[],
      homeOutcome: 'lesson_app_created' | 'lesson_opened',
    ) => {
      trackStepByStepTourEvent({
        action: 'task_completed',
        task_id: HOME_STEP_BY_STEP_TOUR_TASK_ID,
        completed_task_count: completedTaskIds.length,
        home_outcome: homeOutcome,
        permission_variant: getStepByStepTourPermissionVariant({
          canCreateApp,
          hasIntegrationWalkthroughPermissions: true,
          hasKnowledgeWalkthroughPermissions: true,
          taskId: HOME_STEP_BY_STEP_TOUR_TASK_ID,
        }),
        task_total: STEP_BY_STEP_TOUR_TASKS.length,
      })

      if (STEP_BY_STEP_TOUR_TASKS.every((task) => completedTaskIds.includes(task.id))) {
        trackStepByStepTourEvent({
          action: 'tour_completed',
          completed_task_count: completedTaskIds.length,
          task_total: STEP_BY_STEP_TOUR_TASKS.length,
        })
      }
    },
    [canCreateApp],
  )

  const [keywords, setKeywords] = useState('')

  const [currCategory, setCurrCategory] = useQueryState('category', {
    defaultValue: allCategoriesEn,
  })

  const visibleCategories = useMemo(() => {
    const categoriesWithApps = new Set<string>()
    templatesData.recommended_apps.forEach((app) => {
      app.categories?.forEach((category) => categoriesWithApps.add(category))
    })

    return templatesData.categories.filter((category) => categoriesWithApps.has(category))
  }, [templatesData])

  const activeCategory = visibleCategories.includes(currCategory) ? currCategory : allCategoriesEn

  const filteredList = useMemo(() => {
    return [...templatesData.recommended_apps]
      .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
      .filter(
        (item) => activeCategory === allCategoriesEn || item.categories?.includes(activeCategory),
      )
  }, [templatesData, activeCategory, allCategoriesEn])

  const searchFilteredList = useMemo(() => {
    const searchKeywords = keywords.trim().toLowerCase()
    if (!searchKeywords) return filteredList

    return filteredList.filter(
      (item) =>
        item.app?.name?.toLowerCase().includes(searchKeywords) ||
        item.description?.toLowerCase().includes(searchKeywords),
    )
  }, [keywords, filteredList])

  const [createHandle] = useState(() => createDialogHandle<TemplateCreatePayload>())
  const [previewHandle] = useState(() => createDialogHandle<RecommendedAppResponse>())
  const [isPreviewOpen, setIsPreviewOpen] = useState(false)
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const isCurrentTryAppFromLearnDifyRef = useRef(false)
  const [showLearnDifyCreateTarget, setShowLearnDifyCreateTarget] = useState(false)
  // Handlers read the ref right after writing it; the state mirrors it for rendering.
  const setIsCurrentTryAppFromLearnDify = useCallback((fromLearnDify: boolean) => {
    isCurrentTryAppFromLearnDifyRef.current = fromLearnDify
    setShowLearnDifyCreateTarget(fromLearnDify)
  }, [])
  const shouldCompleteHomeTourOnCreateRef = useRef(false)
  const isSubmittingHomeTourCreateRef = useRef(false)
  const wasHomeTryAppCreateGuideActiveRef = useRef(false)
  const shouldForceShowLearnDifyForTour =
    activeStepByStepTourTaskId === HOME_STEP_BY_STEP_TOUR_TASK_ID &&
    !completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID) &&
    (activeStepByStepTourGuideIndex ?? 0) === 0
  const abandonHomeTour = useCallback(() => {
    if (
      activeStepByStepTourTaskId !== HOME_STEP_BY_STEP_TOUR_TASK_ID ||
      completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID)
    ) {
      return
    }

    resetStepByStepTourSession()
  }, [activeStepByStepTourTaskId, completedStepByStepTourTaskIds, resetStepByStepTourSession])

  const completeHomeTourAfterCreate = useCallback(() => {
    if (!shouldCompleteHomeTourOnCreateRef.current) return

    resetStepByStepTourSession()
    setIsCurrentTryAppFromLearnDify(false)
    shouldCompleteHomeTourOnCreateRef.current = false
    isSubmittingHomeTourCreateRef.current = false
    completeStepByStepTourTask({
      taskId: HOME_STEP_BY_STEP_TOUR_TASK_ID,
      onSuccess: (completedTaskIds) => {
        trackHomeTourCompleted(completedTaskIds, 'lesson_app_created')
      },
    })
  }, [
    completeStepByStepTourTask,
    resetStepByStepTourSession,
    setIsCurrentTryAppFromLearnDify,
    trackHomeTourCompleted,
  ])

  const completeHomeTourAfterOpenDetails = useCallback(() => {
    if (
      activeStepByStepTourTaskId !== HOME_STEP_BY_STEP_TOUR_TASK_ID ||
      completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID) ||
      (activeStepByStepTourGuideIndex ?? 0) !== 0
    ) {
      return
    }

    resetStepByStepTourSession()
    completeStepByStepTourTask({
      taskId: HOME_STEP_BY_STEP_TOUR_TASK_ID,
      onSuccess: (completedTaskIds) => trackHomeTourCompleted(completedTaskIds, 'lesson_opened'),
    })
  }, [
    activeStepByStepTourGuideIndex,
    activeStepByStepTourTaskId,
    completedStepByStepTourTaskIds,
    completeStepByStepTourTask,
    resetStepByStepTourSession,
    trackHomeTourCompleted,
  ])

  const abandonHomeTourCreate = useCallback(() => {
    if (!isCurrentTryAppFromLearnDifyRef.current || isSubmittingHomeTourCreateRef.current) return

    setIsCurrentTryAppFromLearnDify(false)
    shouldCompleteHomeTourOnCreateRef.current = false
    abandonHomeTour()
    setIsPreviewOpen(false)
  }, [abandonHomeTour, setIsCurrentTryAppFromLearnDify])

  const homeTryAppCreateGuideActive =
    activeStepByStepTourTaskId === HOME_STEP_BY_STEP_TOUR_TASK_ID &&
    activeStepByStepTourGuideIndex === 1 &&
    !completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID)
  useEffect(() => {
    if (!isCurrentTryAppFromLearnDifyRef.current || !isPreviewOpen || isCreateOpen) {
      wasHomeTryAppCreateGuideActiveRef.current = false
      return
    }

    if (homeTryAppCreateGuideActive) {
      wasHomeTryAppCreateGuideActiveRef.current = true
      return
    }

    if (wasHomeTryAppCreateGuideActiveRef.current) {
      wasHomeTryAppCreateGuideActiveRef.current = false
      setIsPreviewOpen(false)
      abandonHomeTourCreate()
    }
  }, [abandonHomeTourCreate, homeTryAppCreateGuideActive, isCreateOpen, isPreviewOpen])
  const handleTryApp = useCallback(
    (app: RecommendedAppResponse, fromLearnDify = false) => {
      // Start the workflow request while the preview dialog's code and app details load.
      if (app.app?.mode === 'workflow' || app.app?.mode === 'advanced-chat') {
        void queryClient
          .query(
            consoleQuery.trialApps.byAppId.workflows.get.queryOptions({
              input: { params: { app_id: app.app_id } },
            }),
          )
          .catch(noop)
      }
      setIsCurrentTryAppFromLearnDify(fromLearnDify)
      previewHandle.openWithPayload(app)
    },
    [previewHandle, queryClient, setIsCurrentTryAppFromLearnDify],
  )
  const handleTryAppFromLearnDify = useCallback(
    (app: RecommendedAppResponse) => {
      handleTryApp(app, true)

      if (
        activeStepByStepTourTaskId === HOME_STEP_BY_STEP_TOUR_TASK_ID &&
        !completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID) &&
        (activeStepByStepTourGuideIndex ?? 0) === 0
      ) {
        if (!canCreateApp) {
          completeHomeTourAfterOpenDetails()
          setIsCurrentTryAppFromLearnDify(false)
          return
        }

        advanceStepByStepTourGuide({
          guideIndex: 1,
        })
      }
    },
    [
      activeStepByStepTourGuideIndex,
      activeStepByStepTourTaskId,
      advanceStepByStepTourGuide,
      canCreateApp,
      completedStepByStepTourTaskIds,
      completeHomeTourAfterOpenDetails,
      handleTryApp,
      setIsCurrentTryAppFromLearnDify,
    ],
  )
  const createFromPreview = (app: RecommendedAppResponse) => {
    if (!canCreateTemplate(app.app?.mode)) return
    shouldCompleteHomeTourOnCreateRef.current =
      isCurrentTryAppFromLearnDifyRef.current &&
      activeStepByStepTourTaskId === HOME_STEP_BY_STEP_TOUR_TASK_ID &&
      !completedStepByStepTourTaskIds.includes(HOME_STEP_BY_STEP_TOUR_TASK_ID) &&
      activeStepByStepTourGuideIndex === 1
    createHandle.openWithPayload({
      app,
      source: 'explore_template_preview',
      redirect: !shouldCompleteHomeTourOnCreateRef.current,
    })
  }
  const createFromTemplate = (app: RecommendedAppResponse) => {
    if (canCreateTemplate(app.app?.mode))
      createHandle.openWithPayload({ app, source: 'explore_template_list' })
  }

  return (
    <HomeShell>
      <div className="flex flex-1 flex-col overflow-y-auto">
        <HomeIntro />
        {systemFeatures.enable_explore_banner && <HomeBanner />}
        <HomeRecommendations
          canCreate={canCreateApp}
          continueWorkApps={continueWorkApps}
          forceShowLearnDify={shouldForceShowLearnDifyForTour}
          onCreate={(app) => createHandle.openWithPayload({ app })}
          onTry={handleTryAppFromLearnDify}
        />

        <HomeTemplatesHeader
          allCategoriesEn={allCategoriesEn}
          categories={visibleCategories}
          currCategory={activeCategory}
          keywords={keywords}
          onCategoryChange={setCurrCategory}
          onKeywordsChange={setKeywords}
        />

        <div className={cn('relative flex flex-1 shrink-0 grow flex-col pb-6')}>
          <section aria-labelledby="home-templates-title" className="shrink-0 px-8">
            {searchFilteredList.length > 0 ? (
              <ul
                // Safari drops list semantics from grid lists after preflight removes markers.
                role="list"
                className={cn('content-start gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME)}
              >
                {searchFilteredList.map((app) => (
                  <TemplateCard
                    key={app.app_id}
                    app={app}
                    canCreate={canCreateTemplate(app.app?.mode)}
                    onCreate={() => createFromTemplate(app)}
                    onTry={handleTryApp}
                  />
                ))}
              </ul>
            ) : (
              <div role="status" className="rounded-lg bg-workflow-process-bg p-4">
                <p className="title-md-semi-bold text-text-primary">
                  {t(($) => $['newApp.noTemplateFound'], { ns: 'app' })}
                </p>
                {keywords.trim() && (
                  <p className="mt-2 system-sm-regular text-text-tertiary">
                    {t(($) => $['newApp.noTemplateFoundTip'], { ns: 'app' })}
                  </p>
                )}
              </div>
            )}
          </section>
        </div>
      </div>
      <TemplateCreateDialog
        handle={createHandle}
        canCreateMode={canCreateTemplate}
        prefillDescription
        open={isCreateOpen}
        onOpenChange={setIsCreateOpen}
        onSubmit={() => {
          isSubmittingHomeTourCreateRef.current = shouldCompleteHomeTourOnCreateRef.current
          setIsPreviewOpen(false)
        }}
        onCompleted={completeHomeTourAfterCreate}
        onAbandoned={() => {
          isSubmittingHomeTourCreateRef.current = false
          abandonHomeTourCreate()
        }}
      />
      <TryApp
        handle={previewHandle}
        canCreate={(app) => canCreateTemplate(app.app?.mode)}
        createButtonStepByStepTourTarget={
          canCreateApp && showLearnDifyCreateTarget && !isCreateOpen
            ? STEP_BY_STEP_TOUR_TARGETS.homeTryAppCreate
            : undefined
        }
        open={isPreviewOpen}
        onOpenChange={(open) => {
          setIsPreviewOpen(open)
          if (!open) abandonHomeTourCreate()
        }}
        onCreate={createFromPreview}
      />
    </HomeShell>
  )
}
