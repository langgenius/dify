import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { NodeDefault, OnSelectBlock } from '../types'
import type { BlockClassification } from './types'
import {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { groupBy } from 'es-toolkit/compat'
import { Fragment, memo, useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStoreApi } from 'reactflow'
import Badge from '@/app/components/base/badge'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import BlockIcon from '../block-icon'
import { useHumanInputMigration } from '../nodes/human-input-v2/migration/context'
import { HumanInputMigrationConfirmation } from '../nodes/human-input-v2/migration/migration-dialog'
import { getHumanInputCreationPolicy } from '../nodes/human-input-v2/migration/policy'
import { BlockEnum } from '../types'
import { AgentBlockItem } from './agent-selector'
import { BLOCK_CLASSIFICATIONS } from './constants'
import { useBlocks } from './hooks'
import { HumanInputMigrationItem } from './human-input-migration-item'
import { BlockSelectorPreviewCardContent } from './preview-card'

type BlocksProps = {
  searchText: string
  onSelect: OnSelectBlock
  availableBlocksTypes?: BlockEnum[]
  blocks?: NodeDefault[]
}

const Blocks = ({
  searchText,
  onSelect,
  availableBlocksTypes = [],
  blocks: blocksFromProps,
}: BlocksProps) => {
  const { t } = useTranslation(['workflow', 'workflowLogic', 'navigation'])
  const store = useStoreApi()
  const migration = useHumanInputMigration()
  const blocksFromHooks = useBlocks()
  const [previewCardHandle] = useState(() => createPreviewCardHandle<NodeDefault>())
  const migrationCardActionsRef = useRef<PopoverActions>(null)
  const selectorId = useId()

  const closeMigrationCardOnOpen = useCallback((open: boolean) => {
    if (open) migrationCardActionsRef.current?.close()
  }, [])

  // Use external blocks if provided, otherwise fallback to hook-based blocks
  const blocks =
    blocksFromProps ||
    blocksFromHooks.map(
      (block) =>
        ({
          metaData: {
            classification: block.classification,
            sort: 0, // Default sort order
            type: block.type,
            title: block.title,
            author: 'Dify',
            // @ts-expect-error Fix this missing field later
            description: block.description,
          },
          defaultValue: {},
          checkValid: () => ({ isValid: true }),
        }) as NodeDefault,
    )

  const groups = useMemo(() => {
    return BLOCK_CLASSIFICATIONS.reduce(
      (acc, classification) => {
        const grouped = groupBy(blocks, 'metaData.classification')
        const list = (grouped[classification] || []).filter((block) => {
          // Filter out trigger types from Blocks tab
          if (
            block.metaData.type === BlockEnum.TriggerWebhook ||
            block.metaData.type === BlockEnum.TriggerSchedule ||
            block.metaData.type === BlockEnum.TriggerPlugin
          ) {
            return false
          }

          return (
            block.metaData.title.toLowerCase().includes(searchText.toLowerCase()) &&
            availableBlocksTypes.includes(block.metaData.type)
          )
        })

        return {
          ...acc,
          [classification]: list,
        }
      },
      {} as Record<string, typeof blocks>,
    )
  }, [blocks, availableBlocksTypes, searchText])
  const isEmpty = Object.values(groups).every((list) => !list.length)

  const renderGroup = useCallback(
    (classification: BlockClassification) => {
      const list = [...groups[classification]!].sort((a, b) => {
        if (a.metaData.type === BlockEnum.AgentV2) return -1
        if (b.metaData.type === BlockEnum.AgentV2) return 1
        return (a.metaData.sort || 0) - (b.metaData.sort || 0)
      })
      const { getNodes } = store.getState()
      const nodes = getNodes()
      const humanInputPolicy = getHumanInputCreationPolicy(nodes, true)
      const hasKnowledgeBaseNode = nodes.some((node) => node.data.type === BlockEnum.KnowledgeBase)
      const filteredList = list.filter((block) => {
        if (hasKnowledgeBaseNode) return block.metaData.type !== BlockEnum.KnowledgeBase
        return true
      })

      return (
        <div key={classification} className="mb-1 last-of-type:mb-0">
          {classification !== '-' && !!filteredList.length && (
            <div className="flex h-5.5 items-start px-3 text-xs font-medium text-text-tertiary">
              {t(($) => $[`tabs.${classification}`], { ns: 'workflow' })}
            </div>
          )}
          {filteredList.map((block) => {
            if (block.metaData.type === BlockEnum.AgentV2) {
              return (
                <AgentBlockItem
                  key={block.metaData.type}
                  block={block}
                  onOpenChange={closeMigrationCardOnOpen}
                  onSelect={(agent) =>
                    onSelect(BlockEnum.AgentV2, {
                      agent_binding: {
                        binding_type: 'roster_agent',
                        agent_id: agent.id,
                      },
                      agent_node_kind: 'dify_agent',
                      version: '2',
                    })
                  }
                  onStartFromScratch={() =>
                    onSelect(BlockEnum.AgentV2, {
                      agent_binding: {
                        binding_type: 'inline_agent',
                      },
                      agent_node_kind: 'dify_agent',
                      version: '2',
                    })
                  }
                  onSelectExternal={(agent) =>
                    onSelect(BlockEnum.AgentV2, createExternalAgentWorkflowPreviewData(agent))
                  }
                />
              )
            }

            if (
              block.metaData.type === BlockEnum.HumanInputV2 &&
              humanInputPolicy.hasLegacyHumanInput
            ) {
              return (
                <HumanInputMigrationItem
                  key={block.metaData.type}
                  block={block}
                  actionsRef={migrationCardActionsRef}
                  onOpen={() => previewCardHandle.close()}
                  onMigrate={
                    migration?.canEdit ? () => migration.openMigrationDialog(selectorId) : undefined
                  }
                />
              )
            }

            const previewDescriptionId = block.metaData.description
              ? `${selectorId}-${block.metaData.type}`
              : undefined

            return (
              <Fragment key={block.metaData.type}>
                <PreviewCardTrigger
                  delay={150}
                  closeDelay={150}
                  handle={previewCardHandle}
                  payload={block}
                  render={
                    <button
                      type="button"
                      aria-describedby={previewDescriptionId}
                      className="flex h-8 w-full items-center rounded-lg px-3 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:inset-ring-2 focus-visible:inset-ring-state-accent-solid focus-visible:outline-hidden"
                      onClick={() => onSelect(block.metaData.type)}
                    >
                      <BlockIcon className="me-2 shrink-0" type={block.metaData.type} />
                      <span className="min-w-0 grow truncate text-sm text-text-secondary">
                        {block.metaData.title}
                      </span>
                      {block.metaData.type === BlockEnum.KnowledgeRetrievalV2 && (
                        <Badge
                          size="xs"
                          variant="dimm"
                          text={t(($) => $['menus.status'], { ns: 'navigation' })}
                          className="ms-2 shrink-0"
                        />
                      )}
                      {block.metaData.type === BlockEnum.LoopEnd && (
                        <Badge
                          text={t(($) => $['nodes.loop.loopNode'], { ns: 'workflowLogic' })}
                          className="ms-2 shrink-0"
                        />
                      )}
                    </button>
                  }
                />
                {previewDescriptionId && (
                  <span id={previewDescriptionId} className="sr-only">
                    {block.metaData.description}
                  </span>
                )}
              </Fragment>
            )
          })}
        </div>
      )
    },
    [
      groups,
      onSelect,
      previewCardHandle,
      selectorId,
      t,
      store,
      migration,
      closeMigrationCardOnOpen,
    ],
  )

  return (
    <div className="max-h-120 max-w-125 overflow-y-auto p-1">
      {isEmpty && (
        <div className="flex h-5.5 items-center px-3 text-xs font-medium text-text-tertiary">
          {t(($) => $['tabs.noResult'], { ns: 'workflow' })}
        </div>
      )}
      {!isEmpty && BLOCK_CLASSIFICATIONS.map(renderGroup)}
      <PreviewCard handle={previewCardHandle} onOpenChange={closeMigrationCardOnOpen}>
        {({ payload: block }) => block && <BlockPreviewCard block={block} />}
      </PreviewCard>
      <HumanInputMigrationConfirmation ownerId={selectorId} />
    </div>
  )
}

function BlockPreviewCard({ block }: { block: NodeDefault }) {
  return (
    <BlockSelectorPreviewCardContent>
      <BlockIcon size="md" className="mb-2" type={block.metaData.type} />
      <div className="mb-1 system-md-medium text-text-primary">{block.metaData.title}</div>
      <div className="system-xs-regular wrap-break-word text-text-tertiary">
        {block.metaData.description}
      </div>
    </BlockSelectorPreviewCardContent>
  )
}

export default memo(Blocks)
