import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { ExternalAgentOverview } from '../model'
import type { ExternalAgentWorkflowBinding, ExternalAgentWorkflowPreviewAgent } from './types'
import type { AgentRosterNodeData } from '@/app/components/workflow/block-selector/types'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { WorkflowAgentSelectorContent } from '@/app/components/workflow/block-selector/workflow-agent-selector'
import { ExternalAgentDetailsDialogContent } from './details-dialog'
import { ExternalAgentBadge } from './external-badge'

export function ExternalAgentField({
  binding,
  overview,
  isAgentMissing,
  matchingNodeCount,
  isChanging,
  hasError,
  readOnly,
  onChange,
  onSelectDify,
  onStartFromScratch,
}: {
  binding?: ExternalAgentWorkflowBinding
  overview?: ExternalAgentOverview
  isAgentMissing: boolean
  matchingNodeCount: number
  isChanging: boolean
  hasError: boolean
  readOnly: boolean
  onChange: (agent: ExternalAgentWorkflowPreviewAgent, includeMatching: boolean) => Promise<boolean>
  onSelectDify: (agent: AgentRosterNodeData) => void
  onStartFromScratch: () => void
}) {
  const { t } = useTranslation(['workflow', 'workflowAgent', 'agentRoster'])
  const labelId = useId()
  const pickerActionsRef = useRef<PopoverActions>(null)
  const originalDisplayName = binding?.original_reference?.display_name
  const originalName = typeof originalDisplayName === 'string' ? originalDisplayName : undefined
  const agentId = isAgentMissing ? undefined : binding?.agent_id
  const name = overview?.agent.name ?? originalName
  const unconnected = t(($) => $['external.workflow.unconnected'], { ns: 'agentRoster' })
  const icon = (
    <span className="flex size-6 shrink-0 items-center justify-center">
      <AppIcon
        size="tiny"
        shape="circle"
        className="size-5"
        icon={overview?.agent.icon}
        fallback={{
          content: '🔗',
          background: 'var(--color-components-icon-bg-midnight-soft)',
        }}
      />
    </span>
  )
  return (
    <Popover actionsRef={pickerActionsRef}>
      <div role="group" aria-labelledby={labelId} className="px-4 pt-4 pb-2">
        <div className="mb-1 flex h-6 items-center justify-between gap-2">
          <span id={labelId} className="system-sm-semibold-uppercase text-text-secondary">
            {t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' })}
          </span>
          <PopoverTrigger
            render={
              <Button
                variant="ghost"
                size="small"
                disabled={isChanging || readOnly}
                className="text-text-tertiary"
              />
            }
          >
            {t(($) => $['nodes.agent.roster.change'], { ns: 'workflowAgent' })}
          </PopoverTrigger>
        </div>
        {agentId ? (
          <Dialog>
            <DialogTrigger
              render={
                <Button
                  variant="ghost"
                  className="h-8 w-full justify-start gap-1 rounded-lg bg-components-input-bg-normal p-1 text-start hover:bg-state-base-hover-alt"
                />
              }
            >
              {icon}
              <span className="truncate system-sm-regular text-components-input-text-filled">
                {name ?? unconnected}
              </span>
              <ExternalAgentBadge />
              <span
                aria-hidden
                className="ms-auto me-1 i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary"
              />
            </DialogTrigger>
            <ExternalAgentDetailsDialogContent agentId={agentId} />
          </Dialog>
        ) : (
          <div className="rounded-lg bg-components-input-bg-normal p-1">
            {name && (
              <div className="flex items-center gap-1">
                {icon}
                <span className="min-w-0 system-sm-regular wrap-break-word text-components-input-text-filled">
                  {name}
                </span>
                <ExternalAgentBadge />
              </div>
            )}
            <p role="status" className="px-1 py-0.5 system-xs-regular text-text-warning">
              {unconnected}
            </p>
          </div>
        )}
        {hasError && (
          <p role="alert" className="mt-1 system-xs-regular text-text-destructive">
            {t(($) => $['external.workflow.rebindError'], { ns: 'agentRoster' })}
          </p>
        )}
      </div>
      <PopoverContent align="start" className="w-92 max-w-[calc(100vw-2rem)] overflow-hidden">
        <PopoverTitle className="sr-only">
          {t(($) => $['roster.nodeSelector.dialogLabel'], { ns: 'agentRoster' })}
        </PopoverTitle>
        <WorkflowAgentSelectorContent
          onSelect={onSelectDify}
          matchingExternalNodes={
            matchingNodeCount > 0
              ? {
                  count: matchingNodeCount,
                  previousAgentName: originalName,
                }
              : undefined
          }
          onSelectExternal={(agent, includeMatching = false) => {
            pickerActionsRef.current?.close()
            return onChange(agent, includeMatching)
          }}
          onStartFromScratch={onStartFromScratch}
          onRequestClose={() => pickerActionsRef.current?.close()}
        />
      </PopoverContent>
    </Popover>
  )
}
