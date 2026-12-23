'use client'
import type { WorkflowGeneratePlanEventResponse } from '@dify/contracts/api/console/workflow-generate/types.gen'
import type { BlockEnum } from '@/app/components/workflow/types'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import BlockIcon from '@/app/components/workflow/block-icon'

type Props = {
  /**
   * The planner result once it has streamed in, or ``null`` while the planner
   * is still running. Drives the two honest phases of the generation:
   * "Planning…" (skeleton outline) → plan outline + "Building…".
   */
  plan: WorkflowGeneratePlanEventResponse | null
}

/**
 * Plan-first loading view for the generator's right pane.
 *
 * Replaces the old guessed phase timer (``generation-phases``): the backend now
 * streams the real planner result, so we show a skeleton outline until it
 * arrives, then the actual node outline — rendered with the shared workflow
 * ``BlockIcon`` so each step shows the same icon the user will see on the
 * canvas — while the builder fills in the graph.
 */
const GenerationPlan = ({ plan }: Props) => {
  const { t } = useTranslation(['workflowGenerator'])

  return (
    <div
      aria-busy="true"
      className="flex min-h-0 w-full grow flex-col bg-background-default-subtle p-6 md:w-0"
    >
      {!plan && (
        <div className="mb-3 flex items-center gap-2">
          <Skeleton className="size-5 rounded-md" />
          <div className="min-w-0">
            <SkeletonText className="w-40 text-sm" />
            <SkeletonText className="w-60 system-xs-regular" />
          </div>
        </div>
      )}
      {plan && (plan.icon || plan.app_name || plan.title) && (
        <div className="mb-3 flex items-center gap-2">
          {plan.icon && (
            <span aria-hidden="true" className="text-xl leading-none">
              {plan.icon}
            </span>
          )}
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-text-primary">
              {plan.app_name || plan.title}
            </div>
            {plan.description && (
              <div className="truncate system-xs-regular text-text-tertiary">
                {plan.description}
              </div>
            )}
          </div>
        </div>
      )}

      <div className="grow overflow-y-auto rounded-2xl border border-divider-subtle bg-background-default p-4">
        {plan ? (
          <ol className="space-y-2.5">
            {plan.nodes.map((node) => (
              <li
                key={`${node.node_type}-${node.label}-${node.purpose ?? ''}`}
                className="flex items-start gap-2.5"
              >
                <BlockIcon
                  type={node.node_type as BlockEnum}
                  size="md"
                  className="mt-px shrink-0"
                />
                <div className="min-w-0">
                  <div className="system-sm-medium text-text-secondary">
                    {node.label}
                    <span className="ms-1 system-xs-regular text-text-quaternary">
                      ·{node.node_type}
                    </span>
                  </div>
                  {node.purpose && (
                    <div className="system-xs-regular text-text-tertiary">{node.purpose}</div>
                  )}
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <div className="space-y-2.5">
            {Array.from({ length: 5 }, (_, index) => (
              <div key={index} className="flex items-start gap-2.5">
                <Skeleton className="mt-px size-6 rounded-lg" />
                <div className="min-w-0 grow pb-px">
                  <SkeletonText className="w-1/3 system-sm-medium" />
                  <SkeletonText className="w-2/3 system-xs-regular" />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div
        aria-live="polite"
        className="mt-3 flex items-center gap-1.5 text-[13px] text-text-tertiary"
        role="status"
      >
        <span aria-hidden="true" className="i-ri-loader-4-line size-4 animate-spin" />
        <span>
          {plan
            ? t(($) => $['workflowGenerator.phases.building'], { ns: 'workflowGenerator' })
            : t(($) => $['workflowGenerator.phases.planning'], { ns: 'workflowGenerator' })}
        </span>
      </div>
    </div>
  )
}

export default memo(GenerationPlan)
