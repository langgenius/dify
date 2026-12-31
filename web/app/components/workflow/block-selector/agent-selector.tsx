import type { PopoverActions, PopoverProps } from '@langgenius/dify-ui/popover'
import type { NodeDefault } from '../types'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { editorResourceKindAtom } from '@/app/components/workflow/editor-resource/state'
import { consoleQuery } from '@/service/console'
import BlockIcon from '../block-icon'
import { WorkflowAgentSelectorContent } from './workflow-agent-selector'

export function AgentBlockItem({
  block,
  onOpenChange,
  onSelectExternal,
}: Pick<PopoverProps, 'onOpenChange'> & {
  block: NodeDefault
  onSelectExternal?: (agent: ExternalAgentWorkflowPreviewAgent) => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const actionsRef = useRef<PopoverActions>(null)
  const capabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({
      enabled: resourceKind === 'app' && Boolean(onSelectExternal),
    }),
  )

  if (resourceKind !== 'app' || !onSelectExternal || !capabilities.data?.enabled) return null

  return (
    <Popover actionsRef={actionsRef} onOpenChange={onOpenChange}>
      <PopoverTrigger
        openOnHover
        render={
          <Button
            variant="ghost"
            size="md"
            className="w-full justify-start gap-0 px-3 text-start data-popup-open:bg-state-base-hover"
          />
        }
      >
        <BlockIcon className="me-2 shrink-0" type={block.metaData.type} />
        <span className="min-w-0 grow truncate system-sm-medium text-text-secondary">
          {t(($) => $['roster.tabs.external'])}
        </span>
        <span
          aria-hidden
          className="i-custom-vender-solid-general-arrow-down-round-fill size-4 shrink-0 -rotate-90 text-text-tertiary"
        />
      </PopoverTrigger>
      <PopoverContent
        side="right"
        align="start"
        className="w-92 max-w-[calc(100vw-1rem)] overflow-visible"
      >
        <PopoverTitle className="sr-only">
          {t(($) => $['roster.nodeSelector.dialogLabel'])}
        </PopoverTitle>
        <WorkflowAgentSelectorContent
          onSelectExternal={onSelectExternal}
          onRequestClose={() => actionsRef.current?.close()}
        />
      </PopoverContent>
    </Popover>
  )
}
