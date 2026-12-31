import type { RagPipelineDatasourceProviderResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { ReactNode } from 'react'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import type { CustomRunFormProps } from '@/app/components/workflow/nodes/data-source/types'
import type { Node, ToolWithProvider } from '@/app/components/workflow/types'
import DataSourceBeforeRunForm from '@/app/components/workflow/nodes/data-source/before-run-form'
import { DataSourceClassification } from '@/app/components/workflow/nodes/data-source/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { matchesProviderReference } from '@/utils/provider-reference'

export const getCustomRunForm = (params: CustomRunFormProps): ReactNode => {
  const nodeType = params.payload.type
  switch (nodeType) {
    case BlockEnum.DataSource:
      return <DataSourceBeforeRunForm {...params} />
    default:
      return null
  }
}

export const getCurrentToolCollection = (
  buildInTools: ToolWithProvider[] | undefined,
  storeBuildInTools: ToolWithProvider[] | undefined,
  providerId?: string,
) => {
  const candidates = buildInTools ?? storeBuildInTools
  return candidates?.find((item) => matchesProviderReference(item, providerId))
}

export const getCurrentDataSource = (
  data: Node['data'],
  dataSourceList: RagPipelineDatasourceProviderResponse[] | undefined,
) => {
  if (
    data.type !== BlockEnum.DataSource ||
    data.provider_type === DataSourceClassification.localFile
  )
    return undefined

  return dataSourceList?.find((item) => item.plugin_id === data.plugin_id)
}

export const getCurrentTriggerPlugin = (
  data: Node['data'],
  triggerPlugins: TriggerWithProvider[] | undefined,
) => {
  if (data.type !== BlockEnum.TriggerPlugin || !data.plugin_id || !triggerPlugins?.length)
    return undefined

  return triggerPlugins.find((plugin) => plugin.plugin_id === data.plugin_id)
}
