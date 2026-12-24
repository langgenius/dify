import type { ReactNode } from 'react'
import type { ToolCategory } from './routes'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createSheetHandle, Sheet, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import {
  toolsContentInsetClassNames,
  toolsUnifiedContentFrameClassName,
} from '@/app/components/tools/content-inset'
import { CreateCustomToolSheetContent } from '@/app/components/tools/edit-custom-collection-modal/create-sheet-content'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import { ToolsLoadError } from '@/app/components/tools/load-error'
import {
  CreateEntryCard,
  CreateEntryCardButton,
} from '@/app/components/tools/provider/create-entry-card'
import ProviderDetail from '@/app/components/tools/provider/detail'
import WorkflowToolEmpty from '@/app/components/tools/provider/empty'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { ToolType } from '@/app/components/workflow/block-selector/types'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import IntegrationsToolProviderCard, { LabeledToolProviderCardSkeleton } from './tool-provider-card'
import { ToolProviderScrollArea } from './tool-provider-scroll-area'
import { ToolProviderToolbar } from './tool-provider-toolbar'

type ToolProviderListProps = {
  category: Extract<ToolCategory, 'api' | 'workflow'>
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

export function ToolProviderList({ category, layout }: ToolProviderListProps) {
  const { t } = useTranslation(['tools'])
  const docLink = useDocLink()
  const canManageTools = useCanManageTools()
  const canCreate = category === 'api' && canManageTools
  const [keywords, setKeywords] = useState('')
  const [currentProviderId, setCurrentProviderId] = useState<string>()
  const [createSheet] = useState(() => createSheetHandle())

  const providersQuery = useQuery(
    consoleQuery.workspaces.current.tools[category].get.queryOptions({
      select: selectToolsWithProvider,
      meta: { errorToast: false },
    }),
  )
  const isEmpty = providersQuery.data?.length === 0
  const filteredProviders = providersQuery.data?.filter(({ label }) =>
    Object.values(label).some((value) => value.toLowerCase().includes(keywords.toLowerCase())),
  )
  const tourTarget =
    category === 'workflow'
      ? STEP_BY_STEP_TOUR_TARGETS.integrationWorkflowToolGrid
      : STEP_BY_STEP_TOUR_TARGETS.integrationSwaggerToolGrid

  return (
    <>
      {layout({
        toolbar: (
          <ToolProviderToolbar
            className={currentProviderId && 'pe-6'}
            keywords={keywords}
            onKeywordsChange={setKeywords}
          >
            {canCreate && !providersQuery.isPending && !isEmpty && (
              <SheetTrigger
                handle={createSheet}
                render={
                  <Button
                    variant="secondary"
                    className="px-3!"
                    title={t(($) => $.addSwaggerAPIAsTool, { ns: 'tools' })}
                  />
                }
              >
                <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
                {t(($) => $.addSwaggerAPIAsTool, { ns: 'tools' })}
              </SheetTrigger>
            )}
          </ToolProviderToolbar>
        ),
        body: (
          <ToolProviderScrollArea isLoading={providersQuery.isPending}>
            {providersQuery.isLoadingError ? (
              <ToolsLoadError
                isRetrying={providersQuery.isFetching}
                onRetry={() => void providersQuery.refetch()}
              />
            ) : (
              <div
                className={cn(
                  'relative grid w-full shrink-0 grid-cols-1 content-start pt-1 pb-4',
                  category === 'api'
                    ? 'gap-2.5 md:grid-cols-2 xl:grid-cols-3'
                    : 'gap-2 sm:grid-cols-2 md:grid-cols-3',
                  toolsContentInsetClassNames.compact,
                  toolsUnifiedContentFrameClassName,
                  isEmpty && category === 'workflow' && 'grow',
                )}
              >
                {providersQuery.isPending &&
                  Array.from({ length: 6 }, (_, index) => (
                    <LabeledToolProviderCardSkeleton key={index} />
                  ))}
                {filteredProviders?.map((provider, index) => (
                  <button
                    key={provider.id}
                    type="button"
                    aria-current={currentProviderId === provider.id ? 'true' : undefined}
                    data-step-by-step-tour-target={index === 0 ? tourTarget : undefined}
                    className="block w-full min-w-0 appearance-none border-0 bg-transparent p-0 text-start"
                    onClick={() => setCurrentProviderId(provider.id)}
                  >
                    <IntegrationsToolProviderCard
                      collection={provider}
                      current={currentProviderId === provider.id}
                      variant="labeled"
                    />
                  </button>
                ))}
                {isEmpty && canCreate && (
                  <CreateEntryCard
                    className="min-w-0"
                    linkText={t(($) => $.swaggerAPIAsToolTip, { ns: 'tools' })}
                    linkUrl={docLink('/use-dify/workspace/tools#swagger-api')}
                    stepByStepTourTarget={tourTarget}
                  >
                    <SheetTrigger
                      handle={createSheet}
                      render={
                        <CreateEntryCardButton
                          title={t(($) => $.createSwaggerAPIAsTool, { ns: 'tools' })}
                        />
                      }
                    />
                  </CreateEntryCard>
                )}
                {isEmpty && category === 'workflow' && (
                  <div
                    className="absolute top-1/2 left-1/2 w-full max-w-265 -translate-x-1/2 -translate-y-1/2 px-6"
                    data-step-by-step-tour-target={tourTarget}
                  >
                    <WorkflowToolEmpty type={ToolType.Workflow} />
                  </div>
                )}
              </div>
            )}
          </ToolProviderScrollArea>
        ),
      })}
      <ProviderDetail
        collection={filteredProviders?.find(({ id }) => id === currentProviderId)}
        onHide={() => setCurrentProviderId(undefined)}
      />
      {canCreate && (
        <Sheet handle={createSheet} disablePointerDismissal>
          <CreateCustomToolSheetContent onCreated={() => createSheet.close()} />
        </Sheet>
      )}
    </>
  )
}
