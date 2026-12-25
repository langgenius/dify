import type {
  Emoji,
  WorkflowToolOutputVariable,
  WorkflowToolProviderOutputParameter,
  WorkflowToolProviderParameter,
  WorkflowToolProviderRequest,
  WorkflowToolProviderResponse,
} from '@/app/components/tools/types'
import type { InputVar } from '@/app/components/workflow/types'
import type { PublishWorkflowParams } from '@/types/workflow'
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { selectWorkflowToolDetail } from '@/app/components/tools/utils/query-select'
import {
  toWorkflowToolCreateBody,
  toWorkflowToolUpdateBody,
} from '@/app/components/tools/utils/request-body'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getErrorMessage } from '@/utils/error-message'

// region Pure helpers

/**
 * Check if workflow tool parameters are outdated compared to current inputs.
 * Uses flat early-return style to reduce cyclomatic complexity.
 */
export function isParametersOutdated(
  detail: WorkflowToolProviderResponse | undefined,
  inputs: InputVar[] | undefined,
): boolean {
  if (!detail) return false
  if (detail.tool.parameters.length !== (inputs?.length ?? 0)) return true

  for (const item of inputs || []) {
    const param = detail.tool.parameters.find((p) => p.name === item.variable)
    if (!param) return true
    if (param.required !== item.required) return true
    const needsStringType = item.type === 'paragraph' || item.type === 'text-input'
    if (needsStringType && param.type !== 'string') return true
  }

  return false
}

function buildNewParameters(inputs?: InputVar[]): WorkflowToolProviderParameter[] {
  return (inputs || []).map((item) => ({
    name: item.variable,
    description: '',
    form: 'llm',
    required: item.required,
    type: item.type,
  }))
}

function buildExistingParameters(
  inputs: InputVar[] | undefined,
  detail: WorkflowToolProviderResponse,
): WorkflowToolProviderParameter[] {
  return (inputs || []).map((item) => {
    const matched = detail.tool.parameters.find((p) => p.name === item.variable)
    return {
      name: item.variable,
      required: item.required,
      type: item.type === 'paragraph' ? 'string' : item.type,
      description: matched?.llm_description || '',
      form: matched?.form || 'llm',
    }
  })
}

function buildNewOutputParameters(
  outputs?: WorkflowToolOutputVariable[],
): WorkflowToolProviderOutputParameter[] {
  return (outputs || []).map((item) => ({
    name: item.variable,
    description: '',
    type: item.value_type,
    source: item.source,
  }))
}

function buildExistingOutputParameters(
  outputs: WorkflowToolOutputVariable[] | undefined,
  detail: WorkflowToolProviderResponse,
): WorkflowToolProviderOutputParameter[] {
  return (outputs || []).map((item) => {
    const found = detail.tool.output_schema?.properties?.[item.variable]
    return {
      name: item.variable,
      description: found ? found.description : '',
      type: item.value_type,
      source: item.source,
    }
  })
}

// endregion

type UseConfigureButtonOptions = {
  enabled: boolean
  published: boolean
  detailNeedUpdate: boolean
  workflowAppId: string
  icon: Emoji
  name: string
  description: string
  inputs?: InputVar[]
  outputs?: WorkflowToolOutputVariable[]
  handlePublish: (params?: PublishWorkflowParams) => Promise<void>
  onRefreshData?: () => void
  onConfigured?: () => void
}

export function useConfigureButton(options: UseConfigureButtonOptions) {
  const {
    enabled,
    published,
    detailNeedUpdate,
    workflowAppId,
    icon,
    name,
    description,
    inputs,
    outputs,
    handlePublish,
    onRefreshData,
    onConfigured,
  } = options
  const { t } = useTranslation(['common'])

  // Data fetching via React Query
  const queryClient = useQueryClient()
  const detailQueryKey = useMemo(
    () =>
      consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryKey({
        input: { query: { workflow_app_id: workflowAppId } },
      }),
    [workflowAppId],
  )
  const { data: detail, isLoading } = useQuery(
    consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryOptions({
      input:
        enabled && published && workflowAppId
          ? { query: { workflow_app_id: workflowAppId } }
          : skipToken,
      select: selectWorkflowToolDetail,
    }),
  )

  // The mutations below toast a failed save together with a failed publish.
  const { mutateAsync: createWorkflowToolProvider } = useMutation(
    consoleQuery.workspaces.current.toolProvider.workflow.create.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: saveWorkflowToolProvider } = useMutation(
    consoleQuery.workspaces.current.toolProvider.workflow.update.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  // Refetch when detailNeedUpdate becomes true
  useEffect(() => {
    if (enabled && detailNeedUpdate) void invalidateQueryKeys(queryClient, [detailQueryKey])
  }, [detailNeedUpdate, detailQueryKey, enabled, queryClient])

  // Replaces a read already under way, which may predate the latest change.
  const refreshDetail = () => void invalidateQueryKeys(queryClient, [detailQueryKey])

  // Computed values
  const outdated = useMemo(() => isParametersOutdated(detail, inputs), [detail, inputs])

  const createPayload = {
    icon,
    label: name,
    name: '',
    description,
    parameters: buildNewParameters(inputs),
    outputParameters: buildNewOutputParameters(outputs),
    labels: [],
    privacy_policy: '',
    workflow_app_id: workflowAppId,
  }
  const getUpdatePayload = (detail: WorkflowToolProviderResponse) => ({
    icon: detail.icon,
    label: detail.label || name,
    name: detail.name,
    description: detail.description || description,
    parameters: buildExistingParameters(inputs, detail),
    outputParameters: buildExistingOutputParameters(outputs, detail),
    labels: detail.tool.labels,
    privacy_policy: detail.privacy_policy,
    workflow_tool_id: detail.workflow_tool_id,
  })

  const handleConfigured = () => {
    onRefreshData?.()
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    onConfigured?.()
  }
  // Publishing and saving are one action for the user, pending and failing as one.
  const creation = useMutation({
    mutationFn: async (data: WorkflowToolProviderRequest & { workflow_app_id: string }) => {
      await handlePublish()
      await createWorkflowToolProvider({ body: toWorkflowToolCreateBody(data) })
    },
    onSuccess: handleConfigured,
    onError: (error) => toast.error(getErrorMessage(error)),
    meta: { errorToast: false },
  })
  const update = useMutation({
    mutationFn: async (
      data: WorkflowToolProviderRequest &
        Partial<{
          workflow_app_id: string
          workflow_tool_id: string
        }>,
    ) => {
      await handlePublish()
      await saveWorkflowToolProvider({ body: toWorkflowToolUpdateBody(data) })
    },
    onSuccess: handleConfigured,
    onError: (error) => toast.error(getErrorMessage(error)),
    meta: { errorToast: false },
  })

  return {
    isLoading,
    outdated,
    refreshDetail,
    isSaving: creation.isPending || update.isPending,
    createPayload,
    getUpdatePayload,
    handleCreate: creation.mutate,
    handleUpdate: update.mutate,
  }
}
