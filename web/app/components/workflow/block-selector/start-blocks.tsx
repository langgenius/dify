import type { BlockEnum, CommonNodeType } from '../types'
import type { TriggerDefaultValue } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import BlockIcon from '../block-icon'
import { BlockEnum as BlockEnumValues } from '../types'
import { BlockSelectorRow } from './block-selector-row'
import { START_BLOCKS } from './constants'
import { BlockSelectorPreviewCardContent } from './preview-card'

type StartBlocksProps = {
  searchText: string
  onSelect: (type: BlockEnum, triggerDefaultValue?: TriggerDefaultValue) => void
  availableBlocksTypes?: BlockEnum[]
  onContentStateChange?: (hasContent: boolean) => void
  hideUserInput?: boolean
  showMostCommonBadge?: boolean
  showUserInputAdded?: boolean
  showUserInputDisabled?: boolean
  disabled?: boolean
}
type StartBlockPreviewPayload = {
  block: (typeof START_BLOCKS)[number]
  label: string
  description: string
}

type StartBlockRowProps = {
  block: (typeof START_BLOCKS)[number]
  disabled: boolean
  showUserInputAdded: boolean
  showMostCommonBadge: boolean
  showUserInputDisabled: boolean
  previewCardHandle: ReturnType<typeof createPreviewCardHandle<StartBlockPreviewPayload>>
  previewDescriptionBaseId: string
  onSelect: (type: BlockEnum, triggerDefaultValue?: TriggerDefaultValue) => void
}

function StartBlockRow({
  block,
  disabled,
  showUserInputAdded,
  showMostCommonBadge,
  showUserInputDisabled,
  previewCardHandle,
  previewDescriptionBaseId,
  onSelect,
}: StartBlockRowProps) {
  const { t } = useTranslation(['common', 'tools', 'workflow'])
  const isUserInput = block.type === BlockEnumValues.Start
  const isUserInputDisabled = isUserInput && showUserInputDisabled
  const isRowDisabled = disabled || (isUserInput && showUserInputAdded) || isUserInputDisabled
  const label = t(($) => $[`blocks.${block.type}`], { ns: 'workflow' })
  const description =
    block.type === BlockEnumValues.Start
      ? t(($) => $['nodes.start.userInputTipDescription'], { ns: 'workflow' })
      : t(($) => $[`blocksAbout.${block.type}`], { ns: 'workflow' })
  const previewDescriptionId = `${previewDescriptionBaseId}-${block.type}`
  const disabledReason = t(($) => $['nodes.startPlaceholder.userInputConflictTip'], {
    ns: 'workflow',
  })
  const row = (
    <BlockSelectorRow
      aria-disabled={isRowDisabled}
      aria-describedby={previewDescriptionId}
      aria-label={isUserInputDisabled ? `${label}. ${disabledReason}` : label}
      disabled={isRowDisabled}
      onClick={() => {
        if (isRowDisabled) return
        onSelect(block.type)
      }}
    >
      <div className={cn('flex min-w-0 flex-1 items-center', isUserInputDisabled && 'opacity-30')}>
        <BlockIcon className="me-2 shrink-0" type={block.type} size="sm" />
        <div className="flex w-0 grow items-center justify-between text-sm text-text-secondary">
          <span className="truncate system-sm-medium">{label}</span>
          {isUserInput && showUserInputAdded && (
            <span className="ms-2 shrink-0 system-xs-regular text-text-tertiary">
              {t(($) => $['operation.added'], { ns: 'common' })}
            </span>
          )}
          {isUserInput && showMostCommonBadge && !showUserInputAdded && (
            <Badge size="xs" className="ms-2">
              {t(($) => $['blocks.mostCommon'], { ns: 'workflow' })}
            </Badge>
          )}
          {isUserInput && !showMostCommonBadge && !showUserInputAdded && !showUserInputDisabled && (
            <span className="ms-2 shrink-0 system-xs-regular text-text-quaternary">
              {t(($) => $['blocks.originalStartNode'], { ns: 'workflow' })}
            </span>
          )}
        </div>
      </div>
    </BlockSelectorRow>
  )

  if (isUserInputDisabled) {
    return (
      <>
        <Tooltip>
          <TooltipTrigger render={row} />
          <TooltipContent>{disabledReason}</TooltipContent>
        </Tooltip>
        <span id={previewDescriptionId} className="sr-only">
          {description}
        </span>
      </>
    )
  }

  return (
    <>
      <PreviewCardTrigger
        delay={150}
        closeDelay={150}
        handle={previewCardHandle}
        payload={{ block, label, description }}
        render={row}
      />
      <span id={previewDescriptionId} className="sr-only">
        {description}
      </span>
    </>
  )
}

const StartBlocks = ({
  searchText,
  onSelect,
  availableBlocksTypes = [],
  onContentStateChange,
  hideUserInput = false, // Allow parent to explicitly hide Start node option (e.g. when one already exists).
  showMostCommonBadge = false,
  showUserInputAdded = false,
  showUserInputDisabled = false,
  disabled = false,
}: StartBlocksProps) => {
  const { t } = useTranslation(['common', 'tools', 'workflow'])
  const nodes = useNodes()
  const [previewCardHandle] = useState(() => createPreviewCardHandle<StartBlockPreviewPayload>())
  const previewDescriptionBaseId = useId()

  const filteredBlocks = useMemo(() => {
    // Check if Start node already exists in workflow
    const hasStartNode = nodes.some(
      (node) => (node.data as CommonNodeType)?.type === BlockEnumValues.Start,
    )
    const normalizedSearch = searchText.toLowerCase()
    const getDisplayName = (blockType: BlockEnum) => {
      if (blockType === BlockEnumValues.TriggerWebhook)
        return t(($) => $.customWebhook, { ns: 'workflow' })

      return t(($) => $[`blocks.${blockType}`], { ns: 'workflow' })
    }

    return START_BLOCKS.filter((block) => {
      // Hide User Input (Start) if it already exists in workflow or if hideUserInput is true.
      // In read-only conflict modes, keep it visible so the row can show Added or disabled tooltip state.
      if (
        block.type === BlockEnumValues.Start &&
        (hasStartNode || hideUserInput) &&
        !showUserInputAdded &&
        !showUserInputDisabled
      )
        return false

      // Filter by search text
      const displayName = getDisplayName(block.type).toLowerCase()
      if (
        !displayName.includes(normalizedSearch) &&
        !block.title.toLowerCase().includes(normalizedSearch)
      )
        return false

      // availableBlocksTypes now contains properly filtered entry node types from parent
      return availableBlocksTypes.includes(block.type)
    })
  }, [
    searchText,
    availableBlocksTypes,
    nodes,
    t,
    hideUserInput,
    showUserInputAdded,
    showUserInputDisabled,
  ])

  const isEmpty = filteredBlocks.length === 0

  useEffect(() => {
    onContentStateChange?.(!isEmpty)
  }, [isEmpty, onContentStateChange])

  if (isEmpty) return null

  return (
    <div className="p-1">
      <div>
        {filteredBlocks.map((block, index) => (
          <div key={block.type}>
            <StartBlockRow
              block={block}
              disabled={disabled}
              showUserInputAdded={showUserInputAdded}
              showMostCommonBadge={showMostCommonBadge}
              showUserInputDisabled={showUserInputDisabled}
              previewCardHandle={previewCardHandle}
              previewDescriptionBaseId={previewDescriptionBaseId}
              onSelect={onSelect}
            />
            {block.type === BlockEnumValues.Start &&
              !showMostCommonBadge &&
              index < filteredBlocks.length - 1 && (
                <div className="my-1 px-3">
                  <div className="border-t border-divider-subtle" />
                </div>
              )}
          </div>
        ))}
      </div>
      <PreviewCard handle={previewCardHandle}>
        {({ payload }) => <StartBlockPreviewCard payload={payload} t={t} />}
      </PreviewCard>
    </div>
  )
}

type StartBlockPreviewCardProps = {
  payload?: StartBlockPreviewPayload
  t: ReturnType<typeof useTranslation>['t']
}

function StartBlockPreviewCard({ payload, t }: StartBlockPreviewCardProps) {
  if (!payload) return null

  const { block, label, description } = payload
  const showDifyTeamAuthor = [
    BlockEnumValues.Start,
    BlockEnumValues.TriggerWebhook,
    BlockEnumValues.TriggerSchedule,
  ].includes(block.type)

  return (
    <BlockSelectorPreviewCardContent>
      <BlockIcon size="md" className="mb-2" type={block.type} />
      <div className="mb-1 system-md-medium text-text-primary">{label}</div>
      <div className="system-xs-regular wrap-break-word text-text-secondary">{description}</div>
      {showDifyTeamAuthor && (
        <div className="mt-1 system-xs-regular text-text-tertiary">
          {t(($) => $.author, { ns: 'tools' })} {t(($) => $.difyTeam, { ns: 'workflow' })}
        </div>
      )}
    </BlockSelectorPreviewCardContent>
  )
}

export default memo(StartBlocks)
