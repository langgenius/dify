import type { RagPipelineDatasourceProviderResponse } from '@dify/contracts/api/console/rag/types.gen'
import type {
  PopoverChangeEventDetails,
  PopoverPopupProps,
  PopoverPositionerProps,
  PopoverProps,
  PopoverTriggerProps,
} from '@langgenius/dify-ui/popover'
import type { CSSProperties, KeyboardEvent, MouseEventHandler, Ref } from 'react'
import type { CommonNodeType, NodeDefault, OnNodeAdd, OnSelectBlock } from '../types'
import type { TabType } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Popover,
  PopoverClose,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  editorAppIdAtom,
  editorResourceKindAtom,
} from '@/app/components/workflow/editor-resource/state'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { collaborationManager } from '../collaboration/core/collaboration-manager'
import TipPopup from '../operator/tip-popup'
import { useStore } from '../store/workflow'
import { BlockEnum, isTriggerNode } from '../types'
import { useTabs } from './hooks'
import { BlockSelectorPanels } from './tabs'

export type BlockSelectorProps = Pick<
  PopoverPositionerProps,
  'alignOffset' | 'side' | 'align' | 'sideOffset'
> & {
  modal?: PopoverProps['modal']
  finalFocus?: PopoverPopupProps['finalFocus']
  triggerRef?: Ref<HTMLButtonElement>
  open?: boolean
  onOpenChange?: (open: boolean, details?: PopoverChangeEventDetails) => void
  onSelect: OnSelectBlock
  trigger?: NonNullable<PopoverTriggerProps['render']>
  triggerTooltip?: string
  triggerStyle?: CSSProperties
  triggerClassName?: string
  triggerAriaLabel?: string
  popupClassName?: string
  availableBlocksTypes?: BlockEnum[]
  disabled?: boolean
  blocks?: NodeDefault[]
  dataSources?: RagPipelineDatasourceProviderResponse[]
  noBlocks?: boolean
  noTools?: boolean
  standalonePanel?: TabType
  showStartTab?: boolean
  defaultActiveTab?: TabType
  ignoreNodeIds?: string[]
  forceEnableStartTab?: boolean // Force enabling Start tab regardless of existing trigger/user input nodes (e.g., when changing Start node type).
  allowUserInputSelection?: boolean // Override user-input availability; default logic blocks it when triggers exist.
  snippetInsertPayload?: Parameters<OnNodeAdd>[1]
  isolateKeyboardEvents?: boolean
}
const EMPTY_IGNORE_NODE_IDS: string[] = []

function BlockSelector({
  open: openFromProps,
  onOpenChange,
  onSelect,
  trigger,
  triggerTooltip,
  triggerRef,
  modal = 'trap-focus',
  finalFocus,
  side = 'right',
  align,
  sideOffset,
  alignOffset,
  triggerClassName,
  triggerAriaLabel,
  triggerStyle,
  popupClassName,
  availableBlocksTypes,
  disabled,
  blocks,
  dataSources,
  noBlocks = false,
  noTools = false,
  standalonePanel,
  showStartTab = false,
  defaultActiveTab,
  ignoreNodeIds = EMPTY_IGNORE_NODE_IDS,
  forceEnableStartTab = false,
  allowUserInputSelection,
  snippetInsertPayload,
  isolateKeyboardEvents = false,
}: BlockSelectorProps) {
  const { t } = useTranslation(['common', 'workflow'])
  const [localOpen, setLocalOpen] = useState(false)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const appId = useAtomValue(editorAppIdAtom)
  const [isGraphReady, setIsGraphReady] = useState(() =>
    collaborationManager.canApplyLocalGraphMutation(),
  )
  const selectorDisabled = disabled || (appId !== undefined && !isGraphReady)
  useEffect(() => collaborationManager.onGraphReadyChange(setIsGraphReady), [])
  const open = openFromProps === undefined ? localOpen : openFromProps
  const handleOpenChange = useCallback(
    (newOpen: boolean, details?: PopoverChangeEventDetails) => {
      if (newOpen && selectorDisabled) return

      setLocalOpen(newOpen)
      if (onOpenChange) onOpenChange(newOpen, details)
    },
    [selectorDisabled, onOpenChange],
  )

  const handleTrigger = useCallback<MouseEventHandler<HTMLElement>>((e) => {
    e.stopPropagation()
  }, [])
  const handlePopupClick = useCallback<MouseEventHandler<HTMLDivElement>>((event) => {
    event.stopPropagation()
  }, [])

  const handleSelect = useCallback<OnSelectBlock>(
    (type, pluginDefaultValue) => {
      if (selectorDisabled) return
      handleOpenChange(false)
      onSelect(type, pluginDefaultValue)
    },
    [selectorDisabled, handleOpenChange, onSelect],
  )

  const handlePopupKeyDown = useCallback(
    (event: KeyboardEvent) => {
      if (isolateKeyboardEvents) event.stopPropagation()
    },
    [isolateKeyboardEvents],
  )

  const triggerControl = trigger ? (
    <PopoverTrigger
      ref={triggerRef}
      aria-label={triggerAriaLabel}
      disabled={selectorDisabled}
      className={triggerClassName}
      render={trigger}
      onClick={handleTrigger}
    />
  ) : (
    <PopoverTrigger
      ref={triggerRef}
      disabled={selectorDisabled}
      render={
        <IconButton
          aria-label={t(($) => $['common.addBlock'], { ns: 'workflow' })}
          variant="primary"
          size="md"
          className={cn('z-10 rounded-full', triggerClassName)}
          style={triggerStyle}
        >
          <span aria-hidden className="i-custom-vender-line-general-plus-02 size-2.5" />
        </IconButton>
      }
      onClick={handleTrigger}
    />
  )
  const triggerWithTooltip = triggerTooltip ? (
    <TipPopup title={triggerTooltip}>{triggerControl}</TipPopup>
  ) : (
    triggerControl
  )

  return (
    <Popover modal={modal} open={open} onOpenChange={handleOpenChange}>
      {triggerWithTooltip}
      <PopoverPortal>
        <PopoverPositioner
          side={side}
          align={align}
          sideOffset={sideOffset}
          alignOffset={alignOffset}
          positionMethod="fixed"
        >
          <PopoverPopup
            initialFocus={searchInputRef}
            finalFocus={finalFocus}
            className="border-none bg-transparent shadow-none"
            onClick={handlePopupClick}
            onKeyDown={isolateKeyboardEvents ? handlePopupKeyDown : undefined}
          >
            <PopoverTitle className="sr-only">
              {t(($) => $['common.addBlock'], { ns: 'workflow' })}
            </PopoverTitle>
            <div
              className={cn(
                'w-100 min-w-0 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg',
                popupClassName,
              )}
            >
              <BlockSelectorContent
                standalonePanel={standalonePanel}
                searchInputRef={searchInputRef}
                blocks={blocks}
                onSelect={handleSelect}
                onRequestClose={() => handleOpenChange(false)}
                availableBlocksTypes={availableBlocksTypes}
                dataSources={dataSources}
                noBlocks={noBlocks}
                noTools={noTools}
                showStartTab={showStartTab}
                defaultActiveTab={defaultActiveTab}
                ignoreNodeIds={ignoreNodeIds}
                forceEnableStartTab={forceEnableStartTab}
                allowUserInputSelection={allowUserInputSelection}
                snippetInsertPayload={snippetInsertPayload}
              />
            </div>
            <PopoverClose className="sr-only" tabIndex={-1}>
              {t(($) => $['operation.close'], { ns: 'common' })}
            </PopoverClose>
          </PopoverPopup>
        </PopoverPositioner>
      </PopoverPortal>
    </Popover>
  )
}

type BlockSelectorContentProps = Pick<
  BlockSelectorProps,
  | 'allowUserInputSelection'
  | 'availableBlocksTypes'
  | 'blocks'
  | 'dataSources'
  | 'defaultActiveTab'
  | 'forceEnableStartTab'
  | 'ignoreNodeIds'
  | 'noBlocks'
  | 'noTools'
  | 'showStartTab'
  | 'snippetInsertPayload'
  | 'standalonePanel'
> & {
  onSelect: OnSelectBlock
  onRequestClose: () => void
  searchInputRef: React.RefObject<HTMLInputElement | null>
}

export function BlockSelectorContent({
  allowUserInputSelection,
  availableBlocksTypes,
  blocks: blocksFromProps,
  dataSources: dataSourcesFromProps,
  defaultActiveTab,
  forceEnableStartTab = false,
  ignoreNodeIds = EMPTY_IGNORE_NODE_IDS,
  noBlocks = false,
  noTools = false,
  onRequestClose,
  onSelect,
  searchInputRef,
  showStartTab = false,
  snippetInsertPayload,
  standalonePanel,
}: BlockSelectorContentProps) {
  const nodes = useNodes()
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const availableNodesMetaData = useHooksStore((state) => state.availableNodesMetaData)
  const fallbackDataSources = useStore((state) => state.dataSourceList)
  const blocks = useMemo(() => {
    if (blocksFromProps) return blocksFromProps

    return (availableNodesMetaData?.nodes ?? []).filter((block) => {
      const excludedBlockTypes: readonly BlockEnum[] = [
        BlockEnum.Start,
        BlockEnum.StartPlaceholder,
        BlockEnum.DataSource,
        BlockEnum.Tool,
        BlockEnum.IterationStart,
        BlockEnum.LoopStart,
        BlockEnum.DataSourceEmpty,
      ]

      return !excludedBlockTypes.includes(block.metaData.type)
    })
  }, [availableNodesMetaData?.nodes, blocksFromProps])
  const dataSources = dataSourcesFromProps ?? fallbackDataSources ?? []
  const filteredNodes = useMemo(() => {
    if (!ignoreNodeIds.length) return nodes
    const ignoredNodeIds = new Set(ignoreNodeIds)
    return nodes.filter((node) => !ignoredNodeIds.has(node.id))
  }, [ignoreNodeIds, nodes])
  const { hasTriggerNode, hasUserInputNode, hasStartPlaceholderNode } = useMemo(() => {
    const result = {
      hasTriggerNode: false,
      hasUserInputNode: false,
      hasStartPlaceholderNode: false,
    }

    for (const node of filteredNodes) {
      const nodeType = (node.data as CommonNodeType | undefined)?.type
      if (!nodeType) continue
      if (nodeType === BlockEnum.Start) result.hasUserInputNode = true
      if (nodeType === BlockEnum.StartPlaceholder) result.hasStartPlaceholderNode = true
      if (isTriggerNode(nodeType)) result.hasTriggerNode = true
      if (result.hasTriggerNode && result.hasUserInputNode && result.hasStartPlaceholderNode) break
    }

    return result
  }, [filteredNodes])
  const disableStartTab = resourceKind === 'snippet'
  const { initialTab, tabs } = useTabs({
    noBlocks,
    noSources: !dataSources.length,
    noTools,
    noSnippets: resourceKind === 'snippet',
    noStart: !showStartTab,
    defaultActiveTab,
    hasStartPlaceholderNode,
    disableStartTab,
    forceEnableStartTab,
  })
  const allowStartNodeSelection = allowUserInputSelection ?? (!hasUserInputNode && !hasTriggerNode)

  return (
    <BlockSelectorPanels
      tabs={tabs}
      defaultTab={initialTab}
      standalonePanel={standalonePanel}
      searchInputRef={searchInputRef}
      blocks={blocks}
      allowStartNodeSelection={allowStartNodeSelection}
      hasUserInputNode={hasUserInputNode}
      hasTriggerNode={hasTriggerNode}
      onSelect={onSelect}
      onRequestClose={onRequestClose}
      availableBlocksTypes={availableBlocksTypes}
      dataSources={dataSources}
      snippetInsertPayload={snippetInsertPayload}
    />
  )
}

export default memo(BlockSelector)
