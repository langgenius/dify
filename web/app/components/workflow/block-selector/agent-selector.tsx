import type { NodeDefault } from '../types'
import type { AgentRosterNodeData } from './types'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import { editorResourceKindAtom } from '@/app/components/workflow/editor-resource/state'
import BlockIcon from '../block-icon'
import { WorkflowAgentSelectorContent } from './workflow-agent-selector'

export function AgentBlockItem({
  block,
  onSelect,
  onSelectExternal,
  onStartFromScratch,
}: {
  block: NodeDefault
  onSelect: (agent: AgentRosterNodeData) => void
  onSelectExternal?: (agent: ExternalAgentWorkflowPreviewAgent) => void
  onStartFromScratch: () => void
}) {
  const { t } = useTranslation(['navigation'])
  const { t: tAgentRoster } = useTranslation(['agentRoster'])
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const [open, setOpen] = useState(false)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        openOnHover
        render={
          <Button
            variant="ghost"
            size="medium"
            className="w-full justify-start gap-0 px-3 text-start data-popup-open:bg-state-base-hover"
          />
        }
      >
        <BlockIcon className="me-2 shrink-0" type={block.metaData.type} />
        <span className="min-w-0 grow truncate system-sm-medium text-text-secondary">
          {block.metaData.title}
        </span>
        <Badge
          size="xs"
          variant="dimm"
          text={t(($) => $['menus.status'], { ns: 'navigation' })}
          className="ms-2 shrink-0"
        />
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
          {tAgentRoster(($) => $['roster.nodeSelector.dialogLabel'])}
        </PopoverTitle>
        <WorkflowAgentSelectorContent
          onSelect={onSelect}
          onSelectExternal={resourceKind === 'app' ? onSelectExternal : undefined}
          onStartFromScratch={onStartFromScratch}
          onRequestClose={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  )
}
