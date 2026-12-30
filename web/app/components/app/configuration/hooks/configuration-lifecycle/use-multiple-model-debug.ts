import type { ModelAndParameter } from '@/app/components/app/configuration/debug/types'
import type { FormValue } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { ModelConfig } from '@/models/debug'
import { useSetAtom } from 'jotai'
import { useCallback } from 'react'
import { useLocation } from 'react-router'
import { useDebugWithSingleOrMultipleModel } from '@/app/components/app/configuration/debug/hooks'
import { detailSidebarCollapsedOnAtom } from '@/app/components/detail-sidebar/state'

export function useMultipleModelDebug({
  appId,
  completionParams,
  modelConfig,
}: {
  appId: string
  completionParams: FormValue
  modelConfig: ModelConfig
}) {
  const { pathname } = useLocation()
  const setSidebarCollapsedOn = useSetAtom(detailSidebarCollapsedOnAtom)
  const { debugWithMultipleModel, multipleModelConfigs, handleMultipleModelConfigsChange } =
    useDebugWithSingleOrMultipleModel(appId)
  const enableMultipleModelDebug = useCallback(() => {
    handleMultipleModelConfigsChange(true, [
      {
        id: `${Date.now()}`,
        model: modelConfig.model_id,
        provider: modelConfig.provider,
        parameters: completionParams,
      },
      { id: `${Date.now()}-no-repeat`, model: '', provider: '', parameters: {} },
    ])
    setSidebarCollapsedOn(pathname)
  }, [
    completionParams,
    handleMultipleModelConfigsChange,
    modelConfig.model_id,
    modelConfig.provider,
    pathname,
    setSidebarCollapsedOn,
  ])

  const changeMultipleModelConfigs = (multiple: boolean, configs: ModelAndParameter[]) => {
    handleMultipleModelConfigsChange(multiple, configs)
    if (!multiple) setSidebarCollapsedOn(null)
  }

  return {
    debugWithMultipleModel,
    enableMultipleModelDebug,
    handleMultipleModelConfigsChange: changeMultipleModelConfigs,
    multipleModelConfigs,
  }
}
