import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentOrchestrateHeader } from './configuration/header'
import { AgentConfigurePreviewBody, AgentConfigurePreviewSurface } from './preview/surface'

export const AGENT_CONFIGURE_WORKSPACE_CLASS_NAME =
  'flex h-full min-w-0 flex-1 gap-1 overflow-hidden bg-background-body p-1 max-xl:flex-col max-xl:overflow-y-auto'

export const AGENT_CONFIGURE_LEFT_PANEL_CLASS_NAME =
  'max-w-140 min-w-90 flex-[0_0_min(41.08280255%,560px)] max-xl:h-100 max-xl:w-full max-xl:max-w-none max-xl:min-w-0 max-xl:flex-none'

type AgentConfigurePageLoadingProps = {
  label: string
}

function AgentConfigureSectionSkeleton({ label }: { label: string }) {
  return (
    <div className="flex flex-col gap-1 py-3">
      <div className="flex h-6 items-center">
        <span className="truncate system-sm-semibold-uppercase text-text-secondary">{label}</span>
      </div>
      <div className="flex h-8 w-full items-center gap-1.5 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg px-2 py-1">
        <Skeleton className="size-4 rounded-xs" />
        <SkeletonText className="w-36 system-sm-medium" />
      </div>
    </div>
  )
}

export function AgentConfigurePageLoading({ label }: AgentConfigurePageLoadingProps) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const orchestrateHeadingId = useId()

  return (
    <section aria-label={label} className="flex h-full min-w-0 flex-1 overflow-hidden">
      <div
        role="status"
        aria-label={tCommon(($) => $.loading)}
        className={AGENT_CONFIGURE_WORKSPACE_CLASS_NAME}
      >
        <div
          className={cn(
            'relative flex flex-col overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg',
            AGENT_CONFIGURE_LEFT_PANEL_CLASS_NAME,
          )}
        >
          <AgentOrchestrateHeader headingId={orchestrateHeadingId} />
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="flex-1 overflow-hidden px-4">
              <div className="grid gap-1 py-3">
                <div className="py-1 system-sm-semibold-uppercase text-text-secondary">
                  {t(($) => $['agentDetail.configure.model.label'])}
                </div>
                <Skeleton className="h-8 w-full rounded-lg" />
              </div>

              <div className="flex flex-col gap-1 py-3">
                <div className="flex min-h-6 items-center">
                  <span className="truncate system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['agentDetail.configure.prompt.label'])}
                  </span>
                </div>
                <div className="min-h-35 rounded-[10px] border-[1.5px] border-transparent bg-components-input-bg-normal p-3">
                  <div className="flex flex-col gap-2">
                    <SkeletonText className="w-11/12 system-sm-regular" />
                    <SkeletonText className="w-5/6 system-sm-regular" />
                    <SkeletonText className="w-2/3 system-sm-regular" />
                  </div>
                </div>
              </div>

              <AgentConfigureSectionSkeleton
                label={t(($) => $['agentDetail.configure.skills.label'])}
              />
              <AgentConfigureSectionSkeleton
                label={t(($) => $['agentDetail.configure.files.label'])}
              />
              <AgentConfigureSectionSkeleton
                label={t(($) => $['agentDetail.configure.tools.label'])}
              />
            </div>

            <div className="flex shrink-0 flex-col items-center px-4 pt-4 pb-2">
              <div className="flex h-12 w-full max-w-126.5 items-center justify-between gap-2 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-2 shadow-lg shadow-shadow-shadow-5">
                <div className="flex min-w-0 flex-1 items-center gap-1.5 px-2">
                  <Skeleton className="size-2 rounded-full" />
                  <SkeletonText className="w-32 system-xs-regular" />
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Skeleton className="size-8 rounded-lg" />
                  <Skeleton className="h-8 w-24 rounded-lg" />
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="flex min-w-105 flex-1 gap-1 overflow-hidden max-xl:w-full max-xl:min-w-0 max-xl:flex-none max-xl:flex-col max-xl:overflow-visible">
          <AgentConfigurePreviewSurface className="min-w-105 flex-1 max-xl:h-100 max-xl:w-full max-xl:min-w-0 max-xl:flex-none">
            <div className="relative z-1 flex h-12 shrink-0 items-center justify-between gap-3 px-4 py-2">
              <Skeleton className="h-8 w-44 rounded-lg" />
              <div className="flex shrink-0 items-center gap-2">
                <Skeleton className="size-8 rounded-lg" />
                <Skeleton className="h-8 w-20 rounded-lg" />
              </div>
            </div>
            <AgentConfigurePreviewBody>{null}</AgentConfigurePreviewBody>
          </AgentConfigurePreviewSurface>
        </div>
      </div>
    </section>
  )
}
