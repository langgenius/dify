'use client'

import type { ConfigurationViewModel } from '../hooks/configuration-view-model'
import type { InstallBundleCompleteCallback } from '@/app/components/plugins/install-plugin/install-bundle'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { produce } from 'immer'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import AppPublisher from '@/app/components/app/app-publisher/features-wrapper'
import Config from '@/app/components/app/configuration/config'
import EditHistoryModal from '@/app/components/app/configuration/config-prompt/conversation-history/edit-modal'
import { AgentSettingDialog } from '@/app/components/app/configuration/config/agent/agent-setting'
import SelectDataSet from '@/app/components/app/configuration/dataset-config/select-dataset'
import Debug from '@/app/components/app/configuration/debug'
import { FeaturesProvider } from '@/app/components/base/features/context'
import NewFeaturePanel from '@/app/components/base/features/new-feature-panel'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import ModelParameterModal from '@/app/components/header/account-setting/model-provider-page/model-parameter-modal'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import ConfigContext from '@/context/debug-configuration'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { ModelModeType } from '@/types/app'
import { LegacyAgentBadge } from './legacy-agent-badge'

const ConfigurationView = ({
  appPublisherProps,
  contextValue,
  featuresData,
  isAgent,
  isAdvancedMode,
  isBelowSm,
  isShowDebugPanel,
  isShowHistoryModal,
  isShowSelectDataSet,
  modelConfig,
  multipleModelConfigs,
  onAutoAddPromptVariable,
  onAgentSettingChange,
  onCloseFeaturePanel,
  onCloseHistoryModal,
  onCloseSelectDataSet,
  onCompletionParamsChange,
  onConfirmUseGPT4,
  onEnableMultipleModelDebug,
  onFeaturesChange,
  onHideDebugPanel,
  onModelChange,
  onMultipleModelConfigsChange,
  onOpenAccountSettings,
  onOpenDebugPanel,
  onSaveHistory,
  onSelectDataSets,
  promptVariables,
  selectedIds,
  showAppConfigureFeaturesModal,
  showLoading,
  showUseGPT4Confirm,
  setShowUseGPT4Confirm,
}: ConfigurationViewModel) => {
  const { t } = useTranslation(['appDebug', 'common'])
  const debugWithMultipleModel = appPublisherProps.debugWithMultipleModel
  const showLegacyAgentBadge = isAgentV2Enabled() && contextValue.mode === 'agent-chat'
  const handlePluginInstallComplete: InstallBundleCompleteCallback = (plugins, installStatus) => {
    if (!installStatus.some((status) => status.success)) return

    const installedPluginNames = plugins.map((plugin) => `${plugin.plugin_id}/${plugin.name}`)
    const nextModelConfig = produce(contextValue.modelConfig, (draft) => {
      draft.agentConfig.tools.forEach((tool) => {
        if (
          'provider_id' in tool &&
          typeof tool.provider_id === 'string' &&
          tool.isDeleted &&
          installedPluginNames.includes(tool.provider_id)
        ) {
          tool.isDeleted = false
        }
      })
    })
    contextValue.setModelConfig(nextModelConfig)
  }

  if (showLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <LoadingPlaceholder />
      </div>
    )
  }

  return (
    <ContextSelectorProvider context={ConfigContext} value={contextValue}>
      <FeaturesProvider features={featuresData}>
        <>
          <div className="flex h-full flex-col">
            <div className="relative flex h-50 grow pt-14">
              <div className="absolute inset-s-0 top-0 h-14 w-full">
                <div className="flex h-14 items-center justify-between px-6">
                  <div className="flex items-center gap-2">
                    <h1 className="system-xl-semibold text-text-primary">
                      {t(($) => $.orchestrate, { ns: 'appDebug' })}
                    </h1>
                    {showLegacyAgentBadge && <LegacyAgentBadge />}
                    {isAdvancedMode && (
                      <div className="flex h-5 items-center rounded-md border border-components-button-secondary-border px-1.5 system-xs-medium-uppercase text-text-tertiary uppercase">
                        {t(($) => $['promptMode.advanced'], { ns: 'appDebug' })}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center">
                    {isAgent && (
                      <AgentSettingDialog
                        isChatModel={contextValue.modelModeType === ModelModeType.chat}
                        payload={modelConfig.agentConfig}
                        isFunctionCall={contextValue.isFunctionCall}
                        disabled={contextValue.readonly}
                        onSave={onAgentSettingChange}
                      />
                    )}
                    {!debugWithMultipleModel && (
                      <>
                        <ModelParameterModal
                          isAdvancedMode={isAdvancedMode}
                          modelSelectorPopupClassName="w-108"
                          provider={modelConfig.provider}
                          completionParams={contextValue.completionParams}
                          modelId={modelConfig.model_id}
                          readonly={contextValue.readonly}
                          setModel={onModelChange}
                          onCompletionParamsChange={onCompletionParamsChange}
                          debugWithMultipleModel={debugWithMultipleModel}
                          onDebugWithMultipleModelChange={onEnableMultipleModelDebug}
                        />
                        <Separator decorative orientation="vertical" className="mx-2 h-3.5" />
                      </>
                    )}
                    {isBelowSm && (
                      <Button
                        className="me-2 h-8! text-[13px]! font-medium"
                        onClick={onOpenDebugPanel}
                      >
                        <span>{t(($) => $['operation.debugConfig'], { ns: 'appDebug' })}</span>
                        <span
                          aria-hidden="true"
                          className="i-ri-code-s-slash-line size-4 text-text-tertiary"
                        />
                      </Button>
                    )}
                    <AppPublisher {...appPublisherProps} />
                  </div>
                </div>
              </div>
              <div
                className={`flex size-full shrink-0 flex-col sm:w-1/2 ${debugWithMultipleModel && 'max-w-140'}`}
              >
                <Config />
              </div>
              {!isBelowSm && (
                <div
                  className="relative flex h-full w-1/2 grow flex-col overflow-y-auto"
                  style={{ borderColor: 'rgba(0, 0, 0, 0.02)' }}
                >
                  <div className="flex grow flex-col rounded-ss-2xl border-s-[0.5px] border-t-[0.5px] border-components-panel-border bg-chatbot-bg">
                    <Debug
                      onSetting={onOpenAccountSettings}
                      inputs={contextValue.inputs}
                      modelParameterParams={{
                        setModel: onModelChange,
                        onCompletionParamsChange,
                      }}
                      debugWithMultipleModel={!!debugWithMultipleModel}
                      multipleModelConfigs={multipleModelConfigs}
                      onMultipleModelConfigsChange={onMultipleModelConfigsChange}
                    />
                  </div>
                </div>
              )}
            </div>
          </div>

          <AlertDialog
            open={showUseGPT4Confirm}
            onOpenChange={(open) => !open && setShowUseGPT4Confirm(false)}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t(($) => $['trailUseGPT4Info.title'], { ns: 'appDebug' })}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {t(($) => $['trailUseGPT4Info.description'], { ns: 'appDebug' })}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancelButton>
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </AlertDialogCancelButton>
                <AlertDialogConfirmButton tone="default" onClick={onConfirmUseGPT4}>
                  {t(($) => $['operation.confirm'], { ns: 'common' })}
                </AlertDialogConfirmButton>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>

          <SelectDataSet
            isShow={isShowSelectDataSet}
            onClose={onCloseSelectDataSet}
            selectedIds={selectedIds}
            onSelect={onSelectDataSets}
          />

          {isShowHistoryModal && (
            <EditHistoryModal
              isShow={isShowHistoryModal}
              saveLoading={false}
              onClose={onCloseHistoryModal}
              data={contextValue.completionPromptConfig.conversation_histories_role}
              onSave={onSaveHistory}
            />
          )}

          {isBelowSm && (
            <Drawer
              open={isShowDebugPanel}
              modal
              swipeDirection="right"
              onOpenChange={(open) => {
                if (!open) onHideDebugPanel()
              }}
            >
              <DrawerPortal>
                <DrawerBackdrop className="bg-black/30" />
                <DrawerViewport>
                  <DrawerPopup
                    aria-label={t(($) => $['inputs.title'], { ns: 'appDebug' })}
                    className="data-[swipe-direction=right]:w-full data-[swipe-direction=right]:max-w-sm"
                  >
                    <DrawerContent className="p-6">
                      <div className="mb-4 flex shrink-0 justify-end">
                        <DrawerClose
                          render={
                            <IconButton
                              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                              size="md"
                            >
                              <span aria-hidden="true" className="i-ri-close-line size-4" />
                            </IconButton>
                          }
                        />
                      </div>
                      <Debug
                        onSetting={onOpenAccountSettings}
                        inputs={contextValue.inputs}
                        modelParameterParams={{
                          setModel: onModelChange,
                          onCompletionParamsChange,
                        }}
                        debugWithMultipleModel={!!debugWithMultipleModel}
                        multipleModelConfigs={multipleModelConfigs}
                        onMultipleModelConfigsChange={onMultipleModelConfigsChange}
                      />
                    </DrawerContent>
                  </DrawerPopup>
                </DrawerViewport>
              </DrawerPortal>
            </Drawer>
          )}

          {showAppConfigureFeaturesModal && (
            <NewFeaturePanel
              show
              inWorkflow={false}
              showFileUpload={false}
              isChatMode={contextValue.mode !== 'completion'}
              disabled={!!contextValue.readonly}
              onChange={onFeaturesChange}
              onClose={onCloseFeaturePanel}
              promptVariables={promptVariables}
              onAutoAddPromptVariable={onAutoAddPromptVariable}
            />
          )}
          <PluginDependency onInstallComplete={isAgent ? handlePluginInstallComplete : undefined} />
        </>
      </FeaturesProvider>
    </ContextSelectorProvider>
  )
}

export default memo(ConfigurationView)
