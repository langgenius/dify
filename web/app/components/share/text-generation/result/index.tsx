'use client'
import type { ToastType } from '@langgenius/dify-ui/toast'
import type { TextGenerationTranslate } from '../types'
import type { WorkflowRunSnapshot } from '../workflow-run-configuration'
import type { ResultRunStateController } from './hooks/use-result-run-state'
import type { PromptConfig } from '@/models/debug'
import type { SiteInfo } from '@/models/share'
import type { AppSourceType } from '@/service/share'
import type { VisionFile, VisionSettings } from '@/types/app'
import { Button } from '@langgenius/dify-ui/button'
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import TextGenerationRes from '@/app/components/app/text-generate/item'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import NoData from '@/app/components/share/text-generation/no-data'
import { toast } from '@/app/notifications'
import { useResultRun } from './hooks/use-result-run-state'
import { useResultSender } from './hooks/use-result-sender'

type TextGenerationResultViewProps = {
  hideInlineStopButton: boolean
  runState: ResultRunStateController
  isBelowMd: boolean
  t: TextGenerationTranslate
  isWorkflow: boolean
  isError: boolean
  onRetry: () => void
  prepareHumanInputSubmission: () => Promise<boolean>
  moreLikeThisEnabled: boolean
  onSave: (messageId: string) => void
  appSourceType: AppSourceType
  appId?: string
  isCallBatchAPI: boolean
  taskId?: number
  isShowTextToSpeech: boolean
  siteInfo: SiteInfo | null
}

function TextGenerationResultView({
  hideInlineStopButton,
  runState,
  isBelowMd,
  t,
  isWorkflow,
  isError,
  onRetry,
  prepareHumanInputSubmission,
  moreLikeThisEnabled,
  onSave,
  appSourceType,
  appId,
  isCallBatchAPI,
  taskId,
  isShowTextToSpeech,
  siteInfo,
}: TextGenerationResultViewProps) {
  return (
    <>
      {!hideInlineStopButton && runState.isResponding && runState.currentTaskId && (
        <div className={`mb-3 flex ${isBelowMd ? 'justify-center' : 'justify-end'}`}>
          <Button variant="secondary" disabled={runState.isStopping} onClick={runState.handleStop}>
            {runState.isStopping ? (
              <span aria-hidden className="i-ri-loader-2-line h-3.5 w-3.5 animate-spin" />
            ) : (
              <span aria-hidden className="i-ri-stop-circle-fill h-3.5 w-3.5" />
            )}
            <span className="text-xs font-normal">
              {t(($) => $['operation.stopResponding'], { ns: 'appDebug' })}
            </span>
          </Button>
        </div>
      )}
      <TextGenerationRes
        isWorkflow={isWorkflow}
        workflowProcessData={runState.workflowProcessData}
        isError={isError}
        onRetry={onRetry}
        prepareHumanInputSubmission={prepareHumanInputSubmission}
        content={runState.completionRes}
        messageId={runState.messageId}
        isInWebApp
        moreLikeThis={moreLikeThisEnabled}
        onFeedback={runState.handleFeedback}
        feedback={runState.feedback}
        onSave={onSave}
        isBelowMd={isBelowMd}
        appSourceType={appSourceType}
        installedAppId={appId}
        isLoading={false}
        taskId={isCallBatchAPI ? ((taskId as number) < 10 ? `0${taskId}` : `${taskId}`) : undefined}
        controlClearMoreLikeThis={runState.controlClearMoreLikeThis}
        isShowTextToSpeech={isShowTextToSpeech}
        hideProcessDetail
        siteInfo={siteInfo}
      />
    </>
  )
}

type IResultProps = {
  runSnapshot?: WorkflowRunSnapshot
  onTaskStart?: (taskId?: number) => void
  isWorkflow: boolean
  isCallBatchAPI: boolean
  isBelowMd: boolean
  appSourceType: AppSourceType
  appId?: string
  isError: boolean
  isShowTextToSpeech: boolean
  promptConfig: PromptConfig | null
  moreLikeThisEnabled: boolean
  inputs: Record<string, any>
  controlSend?: number
  controlRetry?: number
  controlStopResponding?: number
  onShowRes: () => void
  handleSaveMessage: (messageId: string) => void
  taskId?: number
  onCompleted: (completionRes: string, taskId?: number, success?: boolean) => void
  visionConfig: VisionSettings
  completionFiles: VisionFile[]
  siteInfo: SiteInfo | null
  onRunStart: () => void
  onRunControlChange?: (
    control: {
      onStop: () => Promise<void> | void
      isStopping: boolean
    } | null,
  ) => void
  hideInlineStopButton?: boolean
}
const Result = ({
  runSnapshot,
  onTaskStart,
  isWorkflow,
  isCallBatchAPI,
  isBelowMd,
  appSourceType,
  appId,
  isError,
  isShowTextToSpeech,
  promptConfig,
  moreLikeThisEnabled,
  inputs,
  controlSend,
  controlRetry,
  controlStopResponding,
  onShowRes,
  handleSaveMessage,
  taskId,
  onCompleted,
  visionConfig,
  completionFiles,
  siteInfo,
  onRunStart,
  onRunControlChange,
  hideInlineStopButton = false,
}: IResultProps) => {
  const { t } = useTranslation(['share', 'appDebug', 'common', 'workflow'])
  const notify = useCallback(({ type, message }: { type: ToastType; message: string }) => {
    toast(message, { type })
  }, [])
  const runState = useResultRun({
    appId,
    appSourceType,
    controlStopResponding,
    isWorkflow,
    notify,
    onRunControlChange,
  })
  const { handleSend, prepareHumanInputSubmission } = useResultSender({
    runSnapshot,
    onTaskStart,
    appId,
    appSourceType,
    completionFiles,
    controlRetry,
    controlSend,
    inputs,
    isCallBatchAPI,
    isBelowMd,
    isWorkflow,
    notify,
    onCompleted,
    onRunStart,
    onShowRes,
    promptConfig,
    runState,
    t,
    taskId,
    visionConfig,
  })
  const isNoData = !runState.completionRes
  const textGenerationResult = (
    <TextGenerationResultView
      hideInlineStopButton={hideInlineStopButton}
      runState={runState}
      isBelowMd={isBelowMd}
      t={t}
      isWorkflow={isWorkflow}
      isError={isError}
      onRetry={() => {
        void handleSend()
      }}
      prepareHumanInputSubmission={prepareHumanInputSubmission}
      moreLikeThisEnabled={moreLikeThisEnabled}
      onSave={handleSaveMessage}
      appSourceType={appSourceType}
      appId={appId}
      isCallBatchAPI={isCallBatchAPI}
      taskId={taskId}
      isShowTextToSpeech={isShowTextToSpeech}
      siteInfo={siteInfo}
    />
  )
  return (
    <>
      {!isCallBatchAPI &&
        !isWorkflow &&
        (runState.isResponding && !runState.completionRes ? (
          <div className="flex size-full items-center justify-center">
            <LoadingPlaceholder />
          </div>
        ) : (
          <>{isNoData ? <NoData /> : textGenerationResult}</>
        ))}
      {!isCallBatchAPI &&
        isWorkflow &&
        (runState.isResponding && !runState.workflowProcessData ? (
          <div className="flex size-full items-center justify-center">
            <LoadingPlaceholder />
          </div>
        ) : !runState.workflowProcessData ? (
          <NoData />
        ) : (
          textGenerationResult
        ))}
      {isCallBatchAPI && textGenerationResult}
    </>
  )
}
export default memo(Result)
