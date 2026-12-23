import type { ReactElement } from 'react'
import type { NodeProps } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { cloneElement, memo, useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useNodePlanLimitMessage } from '@/app/components/billing/plan-limit/use-node-plan-limit-message'
import BlockIcon from '@/app/components/workflow/block-icon'
import { ToolType } from '@/app/components/workflow/block-selector/types'
import { NodeEditorAvatars } from '@/app/components/workflow/collaboration/components/node-editors'
import { useCollaboration } from '@/app/components/workflow/collaboration/hooks/use-collaboration'
import { getNodeEditors } from '@/app/components/workflow/collaboration/utils/node-editors'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { hasAgentV2OutputRoutes } from '@/app/components/workflow/nodes/agent-v2/types'
import { useNodeIterationInteractions } from '@/app/components/workflow/nodes/iteration/use-interactions'
import { useNodeLoopInteractions } from '@/app/components/workflow/nodes/loop/use-interactions'
import CopyID from '@/app/components/workflow/nodes/tool/components/copy-id'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum, ControlMode, NodeRunningStatus } from '@/app/components/workflow/types'
import { hasRetryNode } from '@/app/components/workflow/utils/node'
import { hasErrorHandleNode } from '@/app/components/workflow/utils/workflow'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import useInspectVarsCrud from '../../hooks/use-inspect-vars-crud'
import { useNodePlanDisabled } from '../../hooks/use-node-plan-disabled'
import { useNodePluginInstallation } from '../../hooks/use-node-plugin-installation'
import { useToolIconSources } from '../../hooks/use-tool-icon'
import { useNodesReadOnly } from '../../hooks/use-workflow'
import AddVariablePopupWithPosition from './components/add-variable-popup-with-position'
import EntryNodeContainer from './components/entry-node-container'
import { StartNodeTypeEnum } from './components/entry-node-container.types'
import ErrorHandleOnNode from './components/error-handle/error-handle-on-node'
import NodeControl from './components/node-control'
import { NodeSourceHandle, NodeTargetHandle } from './components/node-handle'
import NodeResizer from './components/node-resizer'
import RetryOnNode from './components/retry/retry-on-node'
import { NodeBody, NodeDescription, NodeHeaderMeta } from './node-sections'
import {
  getLoopIndexTextKey,
  getNodeStatusBorders,
  isContainerNode,
  isEntryWorkflowNode,
} from './node.helpers'
import useNodeResizeObserver from './use-node-resize-observer'

type NodeChildProps = {
  id: string
  data: NodeProps['data']
}

type BaseNodeProps = {
  children: ReactElement<Partial<NodeChildProps>>
  id: NodeProps['id']
  data: NodeProps['data']
}

const unavailableOverlayClassName =
  'pointer-events-auto absolute inset-0 z-30 rounded-2xl border-0 bg-workflow-block-parma-bg opacity-80 backdrop-blur-[2px]'

function PlanDisabledOverlay({ title }: { title: string }) {
  const message = useNodePlanLimitMessage()
  const descriptionId = useId()

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={title}
            aria-describedby={descriptionId}
            aria-disabled
            className={cn(
              unavailableOverlayClassName,
              'focus-visible:outline-2 focus-visible:outline-state-accent-solid',
            )}
          />
        }
      />
      <span id={descriptionId} className="sr-only">
        {message}
      </span>
      <TooltipContent role="tooltip">{message}</TooltipContent>
    </Tooltip>
  )
}

const BaseNode = ({ id, data, children }: BaseNodeProps) => {
  const { t } = useTranslation(['workflow', 'plugin', 'workflowLogic'])
  const nodeRef = useRef<HTMLDivElement>(null)
  const { nodesReadOnly } = useNodesReadOnly()
  const isPlanDisabled = useNodePlanDisabled(data)

  const { handleNodeIterationChildSizeChange } = useNodeIterationInteractions()
  const { handleNodeLoopChildSizeChange } = useNodeLoopInteractions()
  const toolIcons = useToolIconSources(data)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const appId = useAtomValue(editorAppIdAtom)
  const canEdit = useHooksStore((s) => s.accessControl.canEdit)
  const { nodePanelPresence } = useCollaboration(appId, canEdit)
  const controlMode = useStore((s) => s.controlMode)
  const renderNodeDecoration = useHooksStore((s) => s.renderNodeDecoration)
  const isContextMenuTarget = useStore(
    (s) => s.contextMenuTarget?.type === 'node' && s.contextMenuTarget.nodeId === id,
  )

  const editors = useMemo(
    () => getNodeEditors(nodePanelPresence, id, currentUserId),
    [currentUserId, id, nodePanelPresence],
  )
  const {
    shouldDim: pluginDimmed,
    isChecking: pluginIsChecking,
    isMissing: pluginIsMissing,
    canInstall: pluginCanInstall,
    uniqueIdentifier: pluginUniqueIdentifier,
  } = useNodePluginInstallation(data)
  const pluginInstallLocked =
    !pluginIsChecking && pluginIsMissing && pluginCanInstall && Boolean(pluginUniqueIdentifier)

  useNodeResizeObserver({
    enabled: Boolean(data.selected && data.isInIteration),
    nodeRef,
    onResize: () => handleNodeIterationChildSizeChange(id),
  })

  useNodeResizeObserver({
    enabled: Boolean(data.selected && data.isInLoop),
    nodeRef,
    onResize: () => handleNodeLoopChildSizeChange(id),
  })

  const { hasNodeInspectVars } = useInspectVarsCrud()
  const isLoading =
    data._runningStatus === NodeRunningStatus.Running ||
    data._singleRunningStatus === NodeRunningStatus.Running
  const hasVarValue = hasNodeInspectVars(id)
  const showSelectedBorder = Boolean(
    data.selected || isContextMenuTarget || data._isBundled || data._isEntering,
  )
  const { showRunningBorder, showSuccessBorder, showFailedBorder, showExceptionBorder } = useMemo(
    () => getNodeStatusBorders(data._runningStatus, hasVarValue, showSelectedBorder),
    [data._runningStatus, hasVarValue, showSelectedBorder],
  )

  const LoopIndex = useMemo(() => {
    const translationKey = getLoopIndexTextKey(data._runningStatus)
    const text =
      translationKey && data._loopIndex !== undefined
        ? t(($) => $[translationKey], { ns: 'workflowLogic', count: data._loopIndex })
        : ''

    if (text) {
      return (
        <div
          className={cn(
            'me-2 system-xs-medium text-text-tertiary',
            data._runningStatus === NodeRunningStatus.Running && 'text-text-accent',
          )}
        >
          {text}
        </div>
      )
    }

    return null
  }, [data._loopIndex, data._runningStatus, t])

  const nodeContent = (
    <div
      className={cn(
        'relative flex rounded-2xl border',
        showSelectedBorder
          ? 'border-components-option-card-option-selected-border'
          : 'border-transparent',
        data._waitingRun && 'opacity-70',
        (pluginInstallLocked || isPlanDisabled) &&
          'cursor-not-allowed [--workflow-node-handle-z:40]',
      )}
      ref={nodeRef}
      style={{
        width: isContainerNode(data.type) ? data.width : 'auto',
        height: isContainerNode(data.type) ? data.height : 'auto',
      }}
    >
      {renderNodeDecoration?.(id)}
      {isPlanDisabled && <PlanDisabledOverlay title={data.title} />}
      {pluginInstallLocked && (
        <button
          type="button"
          disabled
          aria-label={t(($) => $.installPlugin, { ns: 'plugin' })}
          className={unavailableOverlayClassName}
        />
      )}
      {!isPlanDisabled && !pluginInstallLocked && (data._dimmed || pluginDimmed) && (
        <div
          className="pointer-events-none absolute inset-0 z-20 rounded-2xl bg-workflow-block-parma-bg opacity-50 transition-opacity"
          data-testid="workflow-node-install-overlay"
        />
      )}
      {data.type === BlockEnum.DataSource && (
        <div className="absolute -inset-0.5 -top-5.5 z-[-1] rounded-[18px] bg-node-data-source-bg p-0.5 backdrop-blur-[6px]">
          <div className="flex h-5 items-center px-2.5 system-2xs-semibold-uppercase text-text-tertiary">
            {t(($) => $['blocks.datasource'], { ns: 'workflow' })}
          </div>
        </div>
      )}
      <div
        className={cn(
          'group relative pb-1 shadow-xs',
          'rounded-[15px] border border-transparent',
          controlMode === ControlMode.Comment && 'hover:cursor-none',
          !isContainerNode(data.type) && 'w-60 bg-workflow-block-bg',
          isContainerNode(data.type) &&
            'flex size-full flex-col border-workflow-block-border bg-workflow-block-bg-transparent',
          !data._runningStatus && 'hover:shadow-lg',
          showRunningBorder && 'border-state-accent-solid!',
          showSuccessBorder && 'border-state-success-solid!',
          showFailedBorder && 'border-state-destructive-solid!',
          showExceptionBorder && 'border-state-warning-solid!',
          data._isBundled && 'shadow-lg!',
        )}
      >
        {data._showAddVariablePopup && <AddVariablePopupWithPosition nodeId={id} />}
        {data.type === BlockEnum.Iteration && <NodeResizer nodeId={id} nodeData={data} />}
        {data.type === BlockEnum.Loop && <NodeResizer nodeId={id} nodeData={data} />}
        {!data._runningStatus && !nodesReadOnly && !data._isCandidate && (
          <NodeControl id={id} data={data} pluginInstallLocked={pluginInstallLocked} />
        )}
        {data.type !== BlockEnum.StartPlaceholder && !data._isCandidate && (
          <NodeTargetHandle
            id={id}
            data={data}
            handleClassName="top-4! -left-[9px]! translate-y-0!"
            handleId="target"
          />
        )}
        {data.type !== BlockEnum.StartPlaceholder &&
          data.type !== BlockEnum.IfElse &&
          data.type !== BlockEnum.QuestionClassifier &&
          !hasAgentV2OutputRoutes(data) &&
          data.type !== BlockEnum.HumanInput &&
          !data._isCandidate && (
            <NodeSourceHandle
              id={id}
              data={data}
              handleClassName="top-4! -right-[9px]! translate-y-0!"
              handleId="source"
            />
          )}
        <div
          className={cn(
            'flex items-center rounded-t-2xl px-3 pt-3 pb-2',
            isContainerNode(data.type) && 'bg-transparent',
          )}
        >
          <div className="me-1 flex min-w-0 grow items-center">
            <BlockIcon className="me-2 shrink-0" type={data.type} size="md" {...toolIcons} />
            <div className="flex min-w-0 grow items-center system-sm-semibold-uppercase text-text-primary">
              <div title={data.title} className="min-w-0 grow truncate">
                {data.title}
              </div>
              {editors.length > 0 && (
                <div className="ms-3 flex shrink-0">
                  <NodeEditorAvatars editors={editors} />
                </div>
              )}
            </div>
          </div>
          <div className="flex shrink-0 items-center">
            <NodeHeaderMeta
              data={data}
              hasVarValue={hasVarValue}
              isLoading={isLoading}
              loopIndex={LoopIndex}
              t={t}
            />
          </div>
        </div>
        <NodeBody
          data={data}
          child={cloneElement(children, { id, data } satisfies Partial<NodeChildProps>)}
        />
        {hasRetryNode(data.type) && <RetryOnNode id={id} data={data} />}
        {hasErrorHandleNode(data.type) && <ErrorHandleOnNode id={id} data={data} />}
        <NodeDescription data={data} />
        {data.type === BlockEnum.Tool && data.provider_type === ToolType.MCP && (
          <div className="px-3 pb-2">
            <CopyID content={data.provider_id || ''} />
          </div>
        )}
      </div>
    </div>
  )

  const isStartNode = data.type === BlockEnum.Start || data.type === BlockEnum.StartPlaceholder
  const isEntryNode = isEntryWorkflowNode(data.type)

  return isEntryNode ? (
    <EntryNodeContainer
      nodeType={isStartNode ? StartNodeTypeEnum.Start : StartNodeTypeEnum.Trigger}
    >
      {nodeContent}
    </EntryNodeContainer>
  ) : (
    nodeContent
  )
}

export default memo(BaseNode)
