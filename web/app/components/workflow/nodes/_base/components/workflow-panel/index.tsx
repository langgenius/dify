import type { CSSProperties, KeyboardEvent, ReactNode } from 'react'
import type { UseLastRun } from './last-run/use-last-run'
import type { SimpleSubscription } from '@/app/components/plugins/plugin-detail-panel/subscription-list/types'
import type { TracingPanelProps } from '@/app/components/workflow/run/tracing-panel'
import type { Node } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { debounce } from 'es-toolkit/compat'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import {
  cloneElement,
  memo,
  Suspense,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import ResizeHandle from '@/app/components/base/resize-handle'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import AuthorizedInDataSourceNode from '@/app/components/plugins/plugin-auth/authorized-in-data-source-node'
import PluginAuthInDataSourceNode from '@/app/components/plugins/plugin-auth/plugin-auth-in-datasource-node'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import { ReadmeEntrance } from '@/app/components/plugins/readme-panel/entrance'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import BlockIcon from '@/app/components/workflow/block-icon'
import {
  NodeEditorAvatars,
  NodePanelEditingFrame,
} from '@/app/components/workflow/collaboration/components/node-editors'
import { collaborationManager } from '@/app/components/workflow/collaboration/core/collaboration-manager'
import { useCollaboration } from '@/app/components/workflow/collaboration/hooks/use-collaboration'
import { getNodeEditors } from '@/app/components/workflow/collaboration/utils/node-editors'
import {
  editorAppIdAtom,
  editorResourceAtom,
} from '@/app/components/workflow/editor-resource/state'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { NodeActionsMenu } from '@/app/components/workflow/node-actions-menu'
import Split from '@/app/components/workflow/nodes/_base/components/split'
import { isAgentV2NodeData } from '@/app/components/workflow/nodes/agent-v2/types'
import { OldVersionLabel } from '@/app/components/workflow/nodes/human-input/old-version-label'
import { useSetWorkflowNodePanelWidth } from '@/app/components/workflow/persistence/local-storage-options'
import { AgentInputTruncationCanvasScope } from '@/app/components/workflow/run/agent-input-truncation-canvas-scope'
import { useLogs } from '@/app/components/workflow/run/hooks'
import SpecialResultPanel from '@/app/components/workflow/run/special-result-panel'
import TracingPanel from '@/app/components/workflow/run/tracing-panel'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { getNodeCatalogType, hasRetryNode } from '@/app/components/workflow/utils/node'
import {
  canRunBySingle,
  hasErrorHandleNode,
  isSupportCustomRunForm,
} from '@/app/components/workflow/utils/workflow'
import { useDocLink } from '@/context/i18n'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { useExternalAgentSingleRunCompletion } from '@/features/agent-v2/external-agent/workflow-preview/use-single-run-completion'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { useAvailableBlocks } from '../../../../hooks/use-available-blocks'
import useInspectVarsCrud from '../../../../hooks/use-inspect-vars-crud'
import { useNodeDataUpdate } from '../../../../hooks/use-node-data-update'
import { useNodesInteractions } from '../../../../hooks/use-nodes-interactions'
import { useNodesMetaData } from '../../../../hooks/use-nodes-meta-data'
import { useToolIconSources } from '../../../../hooks/use-tool-icon'
import { useNodesReadOnly } from '../../../../hooks/use-workflow'
import { useWorkflowHistory, WorkflowHistoryEvent } from '../../../../hooks/use-workflow-history'
import { useResizePanel } from '../../hooks/use-resize-panel'
import BeforeRunForm from '../before-run-form'
import PanelWrap from '../before-run-form/panel-wrap'
import ErrorHandleOnPanel from '../error-handle/error-handle-on-panel'
import HelpLink from '../help-link'
import NextStep from '../next-step'
import RetryOnPanel from '../retry/retry-on-panel'
import SingleRunButton from '../single-run-button'
import { DescriptionInput, TitleInput } from '../title-description-input'
import {
  clampNodePanelWidth,
  getCompressedNodePanelWidth,
  getCurrentDataSource,
  getCurrentToolCollection,
  getCurrentTriggerPlugin,
  getCustomRunForm,
  getMaxNodePanelWidth,
} from './helpers'
import LastRun from './last-run'
import { defaultUseLastRun, lastRunHooks } from './last-run/use-last-run'
import {
  StartPlaceholderPanelBody,
  StartPlaceholderPanelDescription,
  StartPlaceholderPanelTitle,
} from './start-placeholder-panel'
import ToolAuthorization from './tool-authorization'
import { TriggerSubscription } from './trigger-subscription'
import { TabType } from './types'

const renderTracingPanel = (props: TracingPanelProps) => <TracingPanel {...props} />

type BasePanelProps = {
  children: ReactNode
  id: Node['id']
  data: Node['data']
}

const createBasePanel = (useLastRun: UseLastRun) =>
  memo(({ id, data, children }: BasePanelProps) => {
    const { t } = useTranslation(['common', 'workflow', 'workflowDebug', 'agentRoster'])
    const panelId = useId()
    const language = useLanguage()
    const appId = useAtomValue(editorAppIdAtom)
    const { data: userProfile } = useSuspenseQuery({
      ...userProfileQueryOptions(),
      select: (data) => data.profile,
    })
    const canEdit = useHooksStore((s) => s.accessControl.canEdit)
    const { isConnected, nodePanelPresence } = useCollaboration(appId, canEdit)
    const messageLogItem = useStore((state) => state.messageLogItem)
    const isSingleRunning = data._singleRunningStatus === NodeRunningStatus.Running
    const isExternalSingleWaiting =
      isExternalAgentWorkflowPreviewData(data) &&
      (isSingleRunning || data._singleRunningStatus === NodeRunningStatus.Paused)

    const currentUserPresence = useMemo(() => {
      const userId = userProfile?.id || ''
      const username = userProfile?.name || userProfile?.email || 'User'
      const avatar = userProfile?.avatar_url || userProfile?.avatar || null

      return {
        userId,
        username,
        avatar,
      }
    }, [
      userProfile?.avatar,
      userProfile?.avatar_url,
      userProfile?.email,
      userProfile?.id,
      userProfile?.name,
    ])

    useEffect(() => {
      if (!isConnected || !currentUserPresence.userId) return

      collaborationManager.emitNodePanelPresence(id, true, currentUserPresence)

      return () => {
        collaborationManager.emitNodePanelPresence(id, false, currentUserPresence)
      }
    }, [id, isConnected, currentUserPresence])

    const [latestEditor, ...otherEditors] = useMemo(
      () => getNodeEditors(nodePanelPresence, id, currentUserPresence.userId),
      [currentUserPresence.userId, id, nodePanelPresence],
    )

    const showSingleRunPanel = useStore((s) => s.showSingleRunPanel)
    const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
    const nodePanelWidth = useStore((s) => s.nodePanelWidth)
    const otherPanelWidth = useStore((s) => s.otherPanelWidth)
    const setNodePanelWidth = useStore((s) => s.setNodePanelWidth)
    const pendingSingleRun = useStore((s) => s.pendingSingleRun)
    const setPendingSingleRun = useStore((s) => s.setPendingSingleRun)
    const pendingNodePanelFocusId = useStore((s) => s.pendingNodePanelFocusId)
    const setPendingNodePanelFocusId = useStore((s) => s.setPendingNodePanelFocusId)
    const descriptionInputRef = useRef<HTMLTextAreaElement>(null)
    const setNodePanelWidthStorage = useSetWorkflowNodePanelWidth()

    const reservedCanvasWidth = 400 // Reserve the minimum visible width for the canvas

    const maxNodePanelWidth = getMaxNodePanelWidth(
      workflowCanvasWidth,
      otherPanelWidth,
      reservedCanvasWidth,
    )

    const updateNodePanelWidth = useCallback(
      (width: number, source: 'user' | 'system' = 'user') => {
        const newValue = clampNodePanelWidth(width, maxNodePanelWidth)

        if (source === 'user') setNodePanelWidthStorage(newValue)

        setNodePanelWidth(newValue)
      },
      [maxNodePanelWidth, setNodePanelWidth, setNodePanelWidthStorage],
    )

    const handleResize = (width: number) => {
      updateNodePanelWidth(width, 'user')
    }

    const { triggerRef, containerRef } = useResizePanel({
      direction: 'horizontal',
      triggerDirection: 'left',
      minWidth: 400,
      maxWidth: maxNodePanelWidth,
      onResize: debounce(handleResize),
    })

    const debounceUpdate = debounce((width: number) => {
      updateNodePanelWidth(width, 'system')
    })

    useEffect(() => {
      const compressedWidth = getCompressedNodePanelWidth(
        nodePanelWidth,
        workflowCanvasWidth,
        otherPanelWidth,
        reservedCanvasWidth,
      )
      if (compressedWidth !== undefined) debounceUpdate(compressedWidth)
    }, [nodePanelWidth, otherPanelWidth, workflowCanvasWidth, debounceUpdate])

    const { handleNodeSelect } = useNodesInteractions()
    const handlePanelKeyDown = (event: KeyboardEvent<HTMLElement>) => {
      if (
        event.key !== 'Escape' ||
        event.defaultPrevented ||
        event.nativeEvent.isComposing ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        !event.currentTarget.contains(event.target as globalThis.Node)
      )
        return

      event.preventDefault()
      event.stopPropagation()
      const workflow = event.currentTarget.closest('#workflow-container')
      const node = Array.from(
        workflow?.querySelectorAll<HTMLElement>('.react-flow__node') ?? [],
      ).find((element) => element.dataset.id === id)
      node?.focus({ preventScroll: true })
      handleNodeSelect(id, true)
    }
    const { nodesReadOnly } = useNodesReadOnly()
    const { availableNextBlocks } = useAvailableBlocks(
      getNodeCatalogType(data),
      data.isInIteration || data.isInLoop,
    )
    const toolIcons = useToolIconSources(data)
    const theme = useResolvedTheme()
    const toolIcon = (theme === 'dark' && toolIcons.toolIconDark) || toolIcons.toolIcon || ''

    const { saveStateToHistory } = useWorkflowHistory()

    const { handleNodeDataUpdate, handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()

    const handleTitleBlur = (title: string) => {
      handleNodeDataUpdateWithSyncDraft({ id, data: { title } })
      saveStateToHistory(WorkflowHistoryEvent.NodeTitleChange, { nodeId: id })
    }
    const handleDescriptionChange = (desc: string) => {
      handleNodeDataUpdateWithSyncDraft({ id, data: { desc } })
      saveStateToHistory(WorkflowHistoryEvent.NodeDescriptionChange, { nodeId: id })
    }

    const isChildNode = !!(data.isInIteration || data.isInLoop)
    const nodeMetaType = getNodeCatalogType(data)
    const isSupportSingleRun = canRunBySingle(data.type, isChildNode)

    const [hasClickRunning, setHasClickRunning] = useState(
      () => data._singleRunningStatus === NodeRunningStatus.Running,
    )
    const [isPaused, setIsPaused] = useState(false)
    const [prevId, setPrevId] = useState(id)
    const [prevData, setPrevData] = useState(data)

    let nextHasClickRunning = hasClickRunning
    let nextIsPaused = isPaused

    if (prevId !== id) {
      setPrevId(id)
      nextHasClickRunning = false
      nextIsPaused = false
    }

    if (prevId !== id || prevData !== data) {
      setPrevData(data)
      if (data._singleRunningStatus === NodeRunningStatus.Running) {
        nextHasClickRunning = true
        nextIsPaused = false
      } else if (
        data._isSingleRun &&
        data._singleRunningStatus === undefined &&
        nextHasClickRunning
      ) {
        nextIsPaused = true
        nextHasClickRunning = false
      }
    }

    if (nextHasClickRunning !== hasClickRunning) setHasClickRunning(nextHasClickRunning)
    if (nextIsPaused !== isPaused) setIsPaused(nextIsPaused)

    const updateNodeRunningStatus = (status: NodeRunningStatus) => {
      handleNodeDataUpdate({
        id,
        data: {
          ...data,
          _singleRunningStatus: status,
        },
      })
    }

    const { nodesMap } = useNodesMetaData()

    const resource = useAtomValue(editorResourceAtom)
    const canRun = useHooksStore((s) => s.accessControl.canRun)
    const {
      isShowSingleRun,
      hideSingleRun,
      runningStatus,
      runInputData,
      runInputDataRef,
      runResult,
      setRunResult,
      completeExternalRun,
      getInputVars,
      toVarInputs,
      tabType,
      isRunAfterSingleRun,
      setIsRunAfterSingleRun,
      setTabType,
      handleAfterCustomSingleRun,
      singleRunParams,
      nodeInfo,
      setRunInputData,
      handleStop,
      handleSingleRun,
      singleRunDisabledReason,
      handleRunWithParams,
      getExistVarValuesInForms,
      getFilteredExistVarForms,
    } = useLastRun<typeof data>({
      id,
      resource,
      data,
      defaultRunInputData: nodesMap?.[nodeMetaType]?.defaultRunInputData || {},
      isPaused,
    })
    const externalRun = isExternalAgentWorkflowPreviewData(data) ? data : undefined
    const docLink = useDocLink()
    const externalBindingEpoch = externalRun
      ? (externalRun.agent_binding?.binding_epoch ?? null)
      : undefined
    useExternalAgentSingleRunCompletion({
      resource,
      nodeId: id,
      bindingEpoch: externalBindingEpoch,
      executionId: externalRun?._externalSingleRunExecutionId,
      createdAt: externalRun?._externalSingleRunCreatedAt,
      onCompleted: completeExternalRun,
    })

    const [prevTabType, setPrevTabType] = useState(tabType)
    if (prevTabType !== tabType) {
      setPrevTabType(tabType)
      setIsPaused(false)
    }

    useEffect(() => {
      if (pendingNodePanelFocusId !== id || !containerRef.current) return

      setTabType(TabType.settings)
      ;(descriptionInputRef.current ?? containerRef.current).focus({ preventScroll: true })
      setPendingNodePanelFocusId(undefined)
    }, [containerRef, id, pendingNodePanelFocusId, setPendingNodePanelFocusId, setTabType])

    useEffect(() => {
      if (!pendingSingleRun || pendingSingleRun.nodeId !== id) return

      if (pendingSingleRun.action === 'run') handleSingleRun()
      else handleStop()

      setPendingSingleRun(undefined)
    }, [pendingSingleRun, id, handleSingleRun, handleStop, setPendingSingleRun])

    const logParams = useLogs()
    const passedLogParams = useMemo(() => {
      const nestedLogBlockTypes: readonly BlockEnum[] = [
        BlockEnum.Tool,
        BlockEnum.Agent,
        BlockEnum.Iteration,
        BlockEnum.Loop,
      ]
      return nestedLogBlockTypes.includes(data.type) ? logParams : {}
    }, [data.type, logParams])

    const storeBuildInTools = useStore((s) => s.buildInTools)
    const { data: buildInTools } = useQuery(
      consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
        select: selectToolsWithProvider,
      }),
    )
    const currToolCollection = getCurrentToolCollection(
      buildInTools,
      storeBuildInTools,
      data.provider_id,
    )
    const needsToolAuth = useMemo(() => {
      return data.type === BlockEnum.Tool && currToolCollection?.allow_delete
    }, [data.type, currToolCollection?.allow_delete])

    // only fetch trigger plugins when the node is a trigger plugin
    const { data: triggerPlugins = [] } = useQuery(
      allTriggerPluginsQueryOptions(data.type === BlockEnum.TriggerPlugin),
    )
    const currentTriggerPlugin = getCurrentTriggerPlugin(data, triggerPlugins)

    const dataSourceList = useStore((s) => s.dataSourceList)

    const currentDataSource = getCurrentDataSource(data, dataSourceList)

    const handleAuthorizationItemClick = (credential_id: string) => {
      handleNodeDataUpdateWithSyncDraft({
        id,
        data: {
          credential_id,
        },
      })
    }

    const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)

    const handleJumpToDataSourcePage = () => {
      setSettingsDestination('data-source')
    }

    const { appendNodeInspectVars } = useInspectVarsCrud()

    const handleSubscriptionChange = (v: SimpleSubscription) => {
      handleNodeDataUpdateWithSyncDraft({ id, data: { subscription_id: v.id } }, { sync: true })
    }

    const readmeEntranceComponent = useMemo(() => {
      if (data.type === BlockEnum.DataSource)
        return currentDataSource ? (
          <ReadmeEntrance pluginDetail={currentDataSource} className="mt-auto" />
        ) : null

      let pluginDetail
      switch (data.type) {
        case BlockEnum.Tool:
          pluginDetail = currToolCollection
          break
        case BlockEnum.TriggerPlugin:
          pluginDetail = currentTriggerPlugin
          break

        default:
          break
      }
      return !pluginDetail ? null : (
        <ReadmeEntrance pluginDetail={pluginDetail as any} className="mt-auto" />
      )
    }, [data.type, currToolCollection, currentDataSource, currentTriggerPlugin])

    const selectedNode = {
      id,
      data,
    } as Node
    const singleRunForms = singleRunParams?.forms
    const isCustomRunFormNode = isSupportCustomRunForm(data.type)
    const shouldRenderSingleRunPanel = isShowSingleRun && (isCustomRunFormNode || !!singleRunForms)
    const isSingleRunPanelVisible = showSingleRunPanel && shouldRenderSingleRunPanel

    if (logParams.showSpecialResultPanel) {
      return (
        <div className={cn('relative me-1 h-full')}>
          {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- The panel handles bubbling Escape after its child controls have handled it. */}
          <div
            ref={containerRef}
            onKeyDown={handlePanelKeyDown}
            role="region"
            aria-label={`${data.title} ${t(($) => $['panel.nodePanel'], { ns: 'workflow' })}`}
            tabIndex={-1}
            className={cn(
              'flex h-full flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              isSingleRunPanelVisible ? 'overflow-hidden' : 'overflow-y-auto',
            )}
            style={{
              width: `${nodePanelWidth}px`,
            }}
          >
            <PanelWrap nodeName={data.title} onHide={hideSingleRun}>
              <div className="h-0 grow overflow-y-auto pb-4">
                <AgentInputTruncationCanvasScope enabled={resource.kind === 'app'}>
                  <SpecialResultPanel
                    {...passedLogParams}
                    renderTracingPanel={renderTracingPanel}
                  />
                </AgentInputTruncationCanvasScope>
              </div>
            </PanelWrap>
          </div>
        </div>
      )
    }

    if (shouldRenderSingleRunPanel) {
      const customRunForm = isCustomRunFormNode
        ? getCustomRunForm({
            nodeId: id,
            resource,
            payload: data,
            setRunResult,
            setIsRunAfterSingleRun,
            isPaused,
            isRunAfterSingleRun,
            onSuccess: handleAfterCustomSingleRun,
            onCancel: hideSingleRun,
            appendNodeInspectVars,
          })
        : null
      const singleRunPanelContent = isCustomRunFormNode ? (
        customRunForm
      ) : singleRunForms ? (
        <BeforeRunForm
          nodeName={data.title}
          nodeType={data.type}
          onHide={hideSingleRun}
          onRun={handleRunWithParams}
          {...singleRunParams!}
          {...passedLogParams}
          existVarValuesInForms={getExistVarValuesInForms(singleRunForms)}
          filteredExistVarForms={getFilteredExistVarForms(singleRunForms)}
          handleAfterHumanInputStepRun={handleAfterCustomSingleRun}
        />
      ) : null

      return (
        <div className={cn('relative me-1 h-full')}>
          {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- The panel handles bubbling Escape after its child controls have handled it. */}
          <div
            ref={containerRef}
            onKeyDown={handlePanelKeyDown}
            role="region"
            aria-label={`${data.title} ${t(($) => $['panel.nodePanel'], { ns: 'workflow' })}`}
            tabIndex={-1}
            className={cn(
              'flex h-full flex-col rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              isSingleRunPanelVisible ? 'overflow-hidden' : 'overflow-y-auto',
            )}
            style={{
              width: `${nodePanelWidth}px`,
            }}
          >
            {singleRunPanelContent}
          </div>
        </div>
      )
    }

    const nodePanelRightOffset = !messageLogItem ? '4px' : `${otherPanelWidth + 8}px`
    const isStartPlaceholderPanel = data.type === BlockEnum.StartPlaceholder
    const panelChildren = cloneElement(children as any, {
      id,
      data,
      panelProps: {
        getInputVars,
        toVarInputs,
        runInputData,
        setRunInputData,
        runResult,
        runInputDataRef,
      },
    })

    const panelTabs = (
      <TabsList>
        <TabsTab value={TabType.settings}>
          {t(($) => $['debug.settingsTab'], { ns: 'workflowDebug' }).toLocaleUpperCase()}
        </TabsTab>
        <TabsTab value={TabType.lastRun}>
          {t(($) => $['debug.lastRunTab'], { ns: 'workflowDebug' }).toLocaleUpperCase()}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
    )

    return (
      <div
        className={cn(
          'relative me-1 h-full',
          messageLogItem &&
            'absolute z-0 me-2 w-100 overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border shadow-lg transition-all',
        )}
        style={
          {
            right: !messageLogItem ? '0' : `${otherPanelWidth}px`,
            '--workflow-node-panel-right': nodePanelRightOffset,
          } as CSSProperties
        }
      >
        <ResizeHandle
          ref={triggerRef}
          side="left"
          value={nodePanelWidth}
          min={400}
          max={maxNodePanelWidth}
          label={t(($) => $['panel.nodePanel'], { ns: 'workflow' })}
          controls={panelId}
          onResize={handleResize}
          className="absolute -inset-s-1 top-0 flex h-full w-1 cursor-col-resize items-center justify-center"
        >
          <div className="h-10 w-0.5 rounded-xs bg-state-base-handle group-focus-visible/resize:h-full group-focus-visible/resize:bg-state-accent-solid hover:h-full hover:bg-state-accent-solid active:h-full active:bg-state-accent-solid"></div>
        </ResizeHandle>
        <Tabs
          id={panelId}
          ref={containerRef}
          onKeyDown={handlePanelKeyDown}
          role="region"
          aria-label={`${data.title} ${t(($) => $['panel.nodePanel'], { ns: 'workflow' })}`}
          tabIndex={-1}
          value={tabType}
          onValueChange={(selectedValue) => setTabType(selectedValue)}
          className="relative flex h-full flex-col overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg transition-[width] ease-linear focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          style={
            {
              width: `${nodePanelWidth}px`,
              '--workflow-node-panel-width': `${nodePanelWidth}px`,
            } as CSSProperties
          }
        >
          <NodePanelEditingFrame editor={latestEditor} />
          <OldVersionLabel data={data} compact />
          <div className="shrink-0 border-b-[0.5px] border-divider-regular bg-components-panel-bg">
            <div className="flex items-center px-4 pt-4 pb-1">
              {!isStartPlaceholderPanel && (
                <BlockIcon className="me-1 shrink-0" type={data.type} {...toolIcons} size="md" />
              )}
              {isStartPlaceholderPanel ? (
                <StartPlaceholderPanelTitle />
              ) : (
                <TitleInput value={data.title || ''} onBlur={handleTitleBlur} />
              )}
              {otherEditors.length > 0 && (
                <div className="ms-3 flex shrink-0">
                  <NodeEditorAvatars editors={otherEditors} />
                </div>
              )}
              <div className="flex shrink-0 items-center text-text-tertiary">
                {isSupportSingleRun &&
                  canRun &&
                  !nodesReadOnly &&
                  (isExternalSingleWaiting ? (
                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <IconButton
                            aria-label={
                              isSingleRunning
                                ? t(($) => $['debug.variableInspect.trigger.stop'], {
                                    ns: 'workflowDebug',
                                  })
                                : t(($) => $['panel.runThisStep'], { ns: 'workflow' })
                            }
                            disabled
                            focusableWhenDisabled
                            className="me-1"
                          >
                            <span
                              aria-hidden
                              className={cn(
                                'size-4',
                                isSingleRunning
                                  ? 'i-custom-vender-line-mediaAndDevices-stop'
                                  : 'i-ri-play-large-line',
                              )}
                            />
                          </IconButton>
                        }
                      />
                      <TooltipContent>
                        {t(($) => $['external.workflow.waiting'], { ns: 'agentRoster' })}
                      </TooltipContent>
                    </Tooltip>
                  ) : (
                    <SingleRunButton
                      running={isSingleRunning}
                      disabledReason={singleRunDisabledReason}
                      className="me-1"
                      onClick={() => {
                        if (isSingleRunning) handleStop()
                        else handleSingleRun()
                      }}
                    />
                  ))}
                <HelpLink
                  nodeType={nodeMetaType}
                  href={externalRun ? docLink('/use-dify/nodes/agent#external-agents') : undefined}
                />
                <NodeActionsMenu id={id} data={data} showHelpLink={false} />
                <div className="mx-3 h-3.5 w-px bg-divider-regular" />
                <IconButton
                  aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                  onClick={() => handleNodeSelect(id, true)}
                >
                  <span aria-hidden="true" className="i-ri-close-line size-4" />
                </IconButton>
              </div>
            </div>
            {isStartPlaceholderPanel ? (
              <StartPlaceholderPanelDescription />
            ) : (
              <div className="p-2">
                <DescriptionInput
                  inputRef={descriptionInputRef}
                  value={data.desc || ''}
                  onChange={handleDescriptionChange}
                />
              </div>
            )}
            {!isStartPlaceholderPanel && (
              <>
                {!!currentDataSource && (
                  <PluginAuthInDataSourceNode
                    onJumpToDataSourcePage={handleJumpToDataSourcePage}
                    isAuthorized={currentDataSource.is_authorized}
                  >
                    <div className="flex items-center justify-between ps-4 pe-3">
                      {panelTabs}
                      <AuthorizedInDataSourceNode
                        onJumpToDataSourcePage={handleJumpToDataSourcePage}
                        authorizationsNum={3}
                      />
                    </div>
                  </PluginAuthInDataSourceNode>
                )}
                {currentTriggerPlugin && (
                  <TriggerSubscription
                    triggerPlugin={currentTriggerPlugin}
                    subscriptionIdSelected={data.subscription_id}
                    onSubscriptionChange={handleSubscriptionChange}
                  >
                    {panelTabs}
                  </TriggerSubscription>
                )}
                {!currentDataSource && !currentTriggerPlugin && (
                  <div className="flex items-center justify-between ps-4 pe-3">{panelTabs}</div>
                )}
                <Split />
              </>
            )}
          </div>

          {isStartPlaceholderPanel && (
            <StartPlaceholderPanelBody>
              <Suspense fallback={<LoadingPlaceholder />}>{panelChildren}</Suspense>
            </StartPlaceholderPanelBody>
          )}

          {!isStartPlaceholderPanel && (
            <TabsPanel
              value={TabType.settings}
              data-workflow-node-editor-area
              className="flex flex-1 flex-col overflow-y-auto"
            >
              {needsToolAuth && (
                <ToolAuthorization
                  nodeId={id}
                  providerId={data.provider_id as string}
                  toolIcon={toolIcon}
                  showAuthorizationTabs
                  className="px-4 pb-2"
                  nodeAuth={{
                    providerName:
                      currToolCollection?.label[language] || currToolCollection?.label.en_US,
                    credentialId: data.credential_id,
                    onAuthorizationItemClick: handleAuthorizationItemClick,
                  }}
                  pluginPayload={{
                    provider: currToolCollection?.name || '',
                    providerType: currToolCollection?.type,
                    category: AuthCategory.tool,
                    detail: currToolCollection as any,
                  }}
                />
              )}
              <Suspense fallback={<LoadingPlaceholder className="min-h-0 flex-1" />}>
                <div>{panelChildren}</div>
                <Split />
                {hasRetryNode(data.type) && <RetryOnPanel id={id} data={data} />}
                {hasErrorHandleNode(data.type) && <ErrorHandleOnPanel id={id} data={data} />}
                {!!availableNextBlocks.length && (
                  <div className="border-t-[0.5px] border-divider-regular p-4">
                    <div className="mb-1 flex items-center system-sm-semibold-uppercase text-text-secondary">
                      {t(($) => $['panel.nextStep'], { ns: 'workflow' }).toLocaleUpperCase()}
                    </div>
                    <div className="mb-2 system-xs-regular text-text-tertiary">
                      {t(($) => $['panel.addNextStep'], { ns: 'workflow' })}
                    </div>
                    <NextStep selectedNode={selectedNode} />
                  </div>
                )}
                {readmeEntranceComponent}
              </Suspense>
            </TabsPanel>
          )}

          {!isStartPlaceholderPanel && (
            <TabsPanel value={TabType.lastRun} className="flex flex-1 flex-col overflow-y-auto">
              <AgentInputTruncationCanvasScope enabled={resource.kind === 'app'}>
                <LastRun
                  key={externalBindingEpoch ?? undefined}
                  nodeId={id}
                  externalAgentId={externalRun?.agent_binding?.agent_id}
                  externalBindingEpoch={externalBindingEpoch}
                  pendingExternalExecutionId={externalRun?._externalSingleRunExecutionId}
                  canSingleRun={isSupportSingleRun}
                  isNativeAgent={isAgentV2NodeData(data)}
                  runningStatus={runningStatus}
                  isRunAfterSingleRun={isRunAfterSingleRun}
                  updateNodeRunningStatus={updateNodeRunningStatus}
                  onSingleRunClicked={handleSingleRun}
                  singleRunDisabledReason={singleRunDisabledReason}
                  nodeInfo={nodeInfo!}
                  singleRunResult={runResult!}
                  isPaused={isPaused}
                  {...passedLogParams}
                />
              </AgentInputTruncationCanvasScope>
            </TabsPanel>
          )}
        </Tabs>
      </div>
    )
  })

const defaultBasePanel = createBasePanel(defaultUseLastRun)
const basePanels = Object.fromEntries(
  Object.entries(lastRunHooks).map(([type, useLastRun]) => [
    type,
    useLastRun === defaultUseLastRun ? defaultBasePanel : createBasePanel(useLastRun),
  ]),
)

export default function BasePanel(props: BasePanelProps) {
  const TypedBasePanel = basePanels[props.data.type] ?? defaultBasePanel
  return <TypedBasePanel {...props} />
}
