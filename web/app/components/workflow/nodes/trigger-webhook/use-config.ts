import type { SelectorParam } from 'i18next'
import type { HttpMethod, WebhookHeader, WebhookParameter, WebhookTriggerNodeType } from './types'
import { useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { useNodesReadOnly, useWorkflow } from '../../hooks/use-workflow'
import {
  updateContentType,
  updateMethod,
  updateSimpleField,
  updateSourceFields,
  updateWebhookUrls,
} from './use-config.helpers'

export const DEFAULT_STATUS_CODE = 200
export const MAX_STATUS_CODE = 399

const varKeyErrorSelectors = {
  'varKeyError.canNoBeEmpty': ($) => $['varKeyError.canNoBeEmpty'],
  'varKeyError.keyAlreadyExists': ($) => $['varKeyError.keyAlreadyExists'],
  'varKeyError.notStartWithNumber': ($) => $['varKeyError.notStartWithNumber'],
  'varKeyError.notValid': ($) => $['varKeyError.notValid'],
  'varKeyError.tooLong': ($) => $['varKeyError.tooLong'],
} satisfies Record<string, SelectorParam<'appDebug'>>

function isVarKeyErrorKey(key: string): key is keyof typeof varKeyErrorSelectors {
  return Object.hasOwn(varKeyErrorSelectors, key)
}

export const useConfig = (id: string, payload: WebhookTriggerNodeType) => {
  const { t } = useTranslation(['appDebug'])
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const { inputs, setInputs } = useNodeCrud<WebhookTriggerNodeType>(id, payload)
  const appId = useAtomValue(editorAppIdAtom)
  const queryClient = useQueryClient()
  const { isVarUsedInNodes, removeUsedVarInNodes } = useWorkflow()

  const notifyVarError = (key: string) => {
    const fieldLabel =
      key === 'variableConfig.varName'
        ? t(($) => $['variableConfig.varName'], { ns: 'appDebug' })
        : key
    const message = isVarKeyErrorKey(key)
      ? t(varKeyErrorSelectors[key], { ns: 'appDebug', key: fieldLabel })
      : t(($) => $['varKeyError.keyAlreadyExists'], { ns: 'appDebug', key: fieldLabel })

    toast.error(message)
  }

  const handleMethodChange = (method: HttpMethod) => {
    setInputs(updateMethod(inputs, method))
  }

  const handleContentTypeChange = (contentType: string) => {
    setInputs(
      updateContentType({
        inputs,
        id,
        contentType,
        isVarUsedInNodes,
        removeUsedVarInNodes,
      }),
    )
  }

  const handleParamsChange = (params: WebhookParameter[]) => {
    setInputs(
      updateSourceFields({
        inputs,
        id,
        sourceType: 'param',
        nextData: params,
        notifyError: notifyVarError,
        isVarUsedInNodes,
        removeUsedVarInNodes,
      }),
    )
  }

  const handleHeadersChange = (headers: WebhookHeader[]) => {
    setInputs(
      updateSourceFields({
        inputs,
        id,
        sourceType: 'header',
        nextData: headers,
        notifyError: notifyVarError,
        isVarUsedInNodes,
        removeUsedVarInNodes,
      }),
    )
  }

  const handleBodyChange = (body: WebhookParameter[]) => {
    setInputs(
      updateSourceFields({
        inputs,
        id,
        sourceType: 'body',
        nextData: body,
        notifyError: notifyVarError,
        isVarUsedInNodes,
        removeUsedVarInNodes,
      }),
    )
  }

  const handleAsyncModeChange = (asyncMode: boolean) => {
    setInputs(updateSimpleField(inputs, 'async_mode', asyncMode))
  }

  const handleStatusCodeChange = (statusCode: number) => {
    setInputs(updateSimpleField(inputs, 'status_code', statusCode))
  }

  const handleResponseBodyChange = (responseBody: string) => {
    setInputs(updateSimpleField(inputs, 'response_body', responseBody))
  }

  const generateWebhookUrl = async () => {
    // Idempotency: if we already have a URL, just return it.
    if (inputs.webhook_url && inputs.webhook_url.length > 0) return

    if (!appId) return

    try {
      const response = await queryClient.query(
        consoleQuery.apps.byAppId.workflows.triggers.webhook.get.queryOptions({
          input: { params: { app_id: appId }, query: { node_id: id } },
          retry: false,
        }),
      )
      setInputs(updateWebhookUrls(inputs, response.webhook_url, response.webhook_debug_url))
    } catch (error: unknown) {
      console.error('Failed to generate webhook URL:', error)
      setInputs(updateWebhookUrls(inputs, ''))
    }
  }

  return {
    readOnly,
    inputs,
    setInputs,
    handleMethodChange,
    handleContentTypeChange,
    handleHeadersChange,
    handleParamsChange,
    handleBodyChange,
    handleAsyncModeChange,
    handleStatusCodeChange,
    handleResponseBodyChange,
    generateWebhookUrl,
  }
}
