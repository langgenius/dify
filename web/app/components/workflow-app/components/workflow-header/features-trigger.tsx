import type { contract } from '@dify/contracts/api/console/apps/orpc.gen'
import type { ErrorFromErrorMap, InferContractRouterErrorMap } from '@orpc/contract'
import type {
  AppPublisherPublishOptions,
  AppPublisherPublishParams,
} from '@/app/components/app/app-publisher/types'
import type { WorkflowToolOutputVariable } from '@/app/components/tools/types'
import type { EndNodeType } from '@/app/components/workflow/nodes/end/types'
import type { StartNodeType } from '@/app/components/workflow/nodes/start/types'
import type { Node } from '@/app/components/workflow/types'
import type { WorkflowKind } from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { isDefinedError } from '@orpc/client'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { memo, useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { AppPublisher } from '@/app/components/app/app-publisher'
import { appPublisherOpenAtom } from '@/app/components/app/app-publisher/state'
import { useFeatures } from '@/app/components/base/features/hooks'
import {
  useWorkflowAppSelector as useStore,
  useWorkflowAppStore as useWorkflowStore,
} from '@/app/components/workflow-app/store/workflow'
import {
  editorResourceAtom,
  isChatflowAtom,
  workflowAppIdentityAtom,
} from '@/app/components/workflow/editor-resource/state'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useCallAgentChecklist } from '@/app/components/workflow/hooks/use-call-agent-checklist'
import {
  useChecklist,
  useChecklistBeforePublish,
  useWorkflowConnections,
} from '@/app/components/workflow/hooks/use-checklist'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useNodesReadOnly } from '@/app/components/workflow/hooks/use-workflow'
import { getTestCredentialNodes } from '@/app/components/workflow/nodes/tool/authorization'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { BlockEnum, InputVarType, isTriggerNode } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { workflowVersionHistoryKey } from '@/service/workflow-queries'
import { getErrorMessage } from '@/utils/error-message'

type PublishWorkflowError = ErrorFromErrorMap<
  InferContractRouterErrorMap<typeof contract.apps.byAppId.workflows.publish.post>
>

const isTriggerNodeLimitError = (error: PublishWorkflowError | null) =>
  isDefinedError(error) && error.code === 'trigger_node_limit_exceeded'

const FeaturesTrigger = () => {
  const { t } = useTranslation(['common', 'workflow', 'workflowAgent'])
  const isChatflow = useAtomValue(isChatflowAtom)
  const workflowStore = useWorkflowStore()
  const setPublisherOpen = useSetAtom(appPublisherOpenAtom)
  const queryClient = useQueryClient()
  const { appId: appID } = useAtomValue(workflowAppIdentityAtom)
  const { data: appDetail } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appID } } }),
  )
  const { nodesReadOnly, getNodesReadOnly } = useNodesReadOnly()
  const canReleaseAndVersion = useHooksStore((s) => s.accessControl.canReleaseAndVersion)
  const { data: evaluationEnabled = false } = useQuery(
    consoleQuery.features.get.queryOptions({ select: (features) => features.evaluation_enabled }),
  )
  const publishedAt = useStore((s) => s.publishedAt)
  const draftUpdatedAt = useStore((s) => s.draftUpdatedAt)
  const toolPublished = useStore((s) => s.toolPublished)
  const lastPublishedHasUserInput = useStore((s) => s.lastPublishedHasUserInput)

  const nodes = useNodes()
  const connections = useWorkflowConnections()
  const hasWorkflowNodes = nodes.length > 0
  // An ordinary publish keeps the active workflow's kind.
  const canPublishWorkflow =
    hasWorkflowNodes &&
    canReleaseAndVersion &&
    (appDetail?.workflow_kind !== 'evaluation' || evaluationEnabled)
  const startNode = nodes.find((node) => node.data.type === BlockEnum.Start)
  const startVariables = (startNode as Node<StartNodeType>)?.data?.variables

  const fileSettings = useFeatures((s) => s.features.file)
  const variables = useMemo(() => {
    const data = startVariables || []
    if (fileSettings?.image?.enabled) {
      return [
        ...data,
        {
          type: InputVarType.files,
          variable: '__image',
          required: false,
          label: 'files',
        },
      ]
    }

    return data
  }, [fileSettings?.image?.enabled, startVariables])
  const endVariables = useMemo<WorkflowToolOutputVariable[]>(
    () =>
      nodes.flatMap((node) => {
        if (node.data.type !== BlockEnum.End) return []

        return ((node as Node<EndNodeType>).data.outputs || []).map((output, outputIndex) => ({
          ...output,
          source: {
            nodeId: node.id,
            nodeTitle: node.data.title,
            outputIndex,
          },
        }))
      }),
    [nodes],
  )

  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const startNodeIds = useMemo(
    () => nodes.filter((node) => node.data.type === BlockEnum.Start).map((node) => node.id),
    [nodes],
  )
  const hasUserInputNode = useMemo(
    () => startNodeIds.length > 0 && connections.some((edge) => startNodeIds.includes(edge.source)),
    [connections, startNodeIds],
  )
  // Track trigger presence so the publisher can adjust UI (e.g. hide missing start section).
  const hasTriggerNode = useMemo(() => nodes.some((node) => isTriggerNode(node.data.type)), [nodes])

  const resource = useAtomValue(editorResourceAtom)
  const resetWorkflowVersionHistory = useCallback(
    () => queryClient.resetQueries({ queryKey: workflowVersionHistoryKey(resource) }),
    [queryClient, resource],
  )

  const handleShowFeatures = useCallback(() => {
    const { showFeaturesPanel, isRestoring, setShowFeaturesPanel } = workflowStore.getState()
    if (getNodesReadOnly() && !isRestoring) return
    setShowFeaturesPanel(!showFeaturesPanel)
  }, [workflowStore, getNodesReadOnly])

  const {
    error: publishError,
    mutateAsync: publishWorkflow,
    reset: resetPublishError,
  } = useMutation(
    consoleQuery.apps.byAppId.workflows.publish.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const triggerNodeLimitExceeded = isTriggerNodeLimitError(publishError)
  const { mutateAsync: publishEvaluationWorkflow } = useMutation(
    consoleQuery.apps.byAppId.workflows.publish.evaluation.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { isPending: workflowKindChangePending, mutateAsync: convertWorkflowKind } = useMutation(
    consoleQuery.apps.byAppId.workflows.convertType.post.mutationOptions(),
  )
  const { needWarningNodes } = useChecklist(nodes, connections)
  const { status, findings, recheck, acceptPublishError } = useCallAgentChecklist(nodes)
  const openChecklist = useCallback(() => {
    setPublisherOpen(false)
    workflowStore.getState().setChecklistOpen(true)
  }, [setPublisherOpen, workflowStore])
  const { handleCheckBeforePublish } = useChecklistBeforePublish({
    hasUnresolvedItems: needWarningNodes.length > 0,
    onCloudDepthLimitExceeded: openChecklist,
  })

  const publishByKind = useCallback(
    async (
      publishKind: 'default' | 'evaluation',
      params?: AppPublisherPublishParams,
      options?: AppPublisherPublishOptions,
    ) => {
      if (status !== 'valid') {
        openChecklist()
        throw new Error('Agent checklist failed')
      }
      const publishParams = params && 'title' in params ? params : undefined
      if (await handleCheckBeforePublish()) {
        const draftSyncResult = await handleSyncWorkflowDraft(true)
        if (!draftSyncResult) throw new Error('Workflow draft sync failed')

        // Check the synced draft, not the snapshot read when the publisher opened.
        if (!(await recheck())) {
          openChecklist()
          throw new Error('Agent checklist failed')
        }
        const input = {
          params: { app_id: appID },
          body: {
            marked_name: publishParams?.title || '',
            marked_comment: publishParams?.releaseNotes || '',
          },
        }
        const publish = publishKind === 'evaluation' ? publishEvaluationWorkflow : publishWorkflow
        const res = await publish(input).catch(async (error: PublishWorkflowError) => {
          if (await acceptPublishError(error)) {
            openChecklist()
            throw new Error('Agent checklist failed')
          }
          if (publishKind === 'evaluation') reportRequestError(error)
          else if (!isTriggerNodeLimitError(error)) toast.error(getErrorMessage(error))
          throw error
        })
        if (res) {
          // One toast per publish: a warning from the server replaces the success message.
          if (res.warning) toast.warning(res.warning)
          else if (options?.showSuccessToast !== false)
            toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
          workflowStore.getState().setPublishedAt(res.created_at)
          workflowStore.getState().setLastPublishedHasUserInput(hasUserInputNode)
          void resetWorkflowVersionHistory()
        }
        return res
      } else {
        throw new Error('Checklist failed')
      }
    },
    [
      status,
      recheck,
      acceptPublishError,
      openChecklist,
      handleCheckBeforePublish,
      handleSyncWorkflowDraft,
      publishWorkflow,
      publishEvaluationWorkflow,
      appID,
      t,
      workflowStore,
      hasUserInputNode,
      resetWorkflowVersionHistory,
    ],
  )

  const onPublish = useCallback(
    (params?: AppPublisherPublishParams, options?: AppPublisherPublishOptions) =>
      publishByKind('default', params, options),
    [publishByKind],
  )

  const onPublishEvaluation = useCallback(
    (params?: AppPublisherPublishParams, options?: AppPublisherPublishOptions) =>
      publishByKind('evaluation', params, options),
    [publishByKind],
  )

  const onConvertWorkflowKind = useCallback(
    async (targetKind: WorkflowKind) => {
      await convertWorkflowKind({
        params: { app_id: appID },
        query: { target_type: targetKind === 'standard' ? 'workflow' : 'evaluation' },
      })
      toast.success(
        targetKind === 'standard'
          ? t(($) => $['common.switchedToStandardWorkflow'], { ns: 'workflow' })
          : t(($) => $['common.switchedToEvaluationWorkflow'], { ns: 'workflow' }),
      )
    },
    [appID, convertWorkflowKind, t],
  )

  const onPublisherToggle = useCallback(
    (state: boolean) => {
      if (!state) return
      resetPublishError()
      void handleSyncWorkflowDraft(true)
    },
    [handleSyncWorkflowDraft, resetPublishError],
  )

  const handleToolConfigureUpdate = useCallback(() => {
    workflowStore.setState({ toolPublished: true })
  }, [workflowStore])

  return (
    <>
      {/* Feature button is only visible in chatflow mode (advanced-chat) */}
      {isChatflow && (
        <Button
          className="rounded-lg text-components-button-secondary-text inset-ring-1 inset-ring-transparent dark:bg-white/10 dark:inset-ring-black/5 dark:backdrop-blur-xs"
          onClick={handleShowFeatures}
        >
          <span className="i-ri-apps-2-add-line size-4 text-components-button-secondary-text" />
          {t(($) => $['common.features'], { ns: 'workflow' })}
        </Button>
      )}
      <AppPublisher
        appId={appID}
        {...{
          publishedAt,
          draftUpdatedAt,
          disabled: nodesReadOnly || !hasWorkflowNodes || !canReleaseAndVersion,
          toolPublished,
          inputs: variables,
          outputs: endVariables,
          onRefreshData: handleToolConfigureUpdate,
          onPublish,
          onPublishEvaluation:
            evaluationEnabled && status === 'valid' ? onPublishEvaluation : undefined,
          onConvertWorkflowKind: evaluationEnabled ? onConvertWorkflowKind : undefined,
          onToggle: onPublisherToggle,
          workflowKindChangePending,
          workflowToolAvailable: lastPublishedHasUserInput,
          hasEndUserAuthTools: getTestCredentialNodes(nodes).length > 0,
          alignOffset: 4,
          missingStartNode: !startNode,
          hasTriggerNode,
          startNodeLimitExceeded: triggerNodeLimitExceeded,
          publishDisabled: !canPublishWorkflow || status !== 'valid',
          publishNotice: status !== 'valid' && (
            <div className="mt-2 flex items-center justify-between gap-2 text-xs text-text-secondary">
              <span role="status" className="min-w-0 wrap-anywhere whitespace-pre-line">
                {status === 'checking'
                  ? t(($) => $.loading, { ns: 'common' })
                  : status === 'incomplete'
                    ? t(($) => $['nodes.agent.checklist.incomplete'], { ns: 'workflowAgent' })
                    : findings.map((finding) => finding.message).join('\n')}
              </span>
              <Button size="sm" onClick={openChecklist}>
                {t(($) => $['panel.checklist'], { ns: 'workflow' })}
              </Button>
            </div>
          ),
        }}
      />
    </>
  )
}

export default memo(FeaturesTrigger)
