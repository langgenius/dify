'use client'
import type { FC } from 'react'
import type { HumanInputFormSubmitData } from '@/app/components/base/chat/chat/answer/human-input-content/type'
import type { FeedbackType, IChatItem } from '@/app/components/base/chat/chat/type'
import type { WorkflowProcess } from '@/app/components/base/chat/types'
import type { SiteInfo } from '@/models/share'
import { cn } from '@langgenius/dify-ui/cn'
import { RiPlayList2Line, RiSparklingFill } from '@remixicon/react'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useChatContext } from '@/app/components/base/chat/chat/context'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { Markdown } from '@/app/components/base/markdown'
import { useOptionalWebAppConnections } from '@/app/components/share/connections/use-connections'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { useParams } from '@/next/navigation'
import { fetchTextGenerationMessage } from '@/service/debug'
import { prepareHumanInputFormSubmission } from '@/service/human-input-submission'
import {
  AppSourceType,
  fetchMoreLikeThis,
  submitHumanInputForm,
  updateFeedback,
} from '@/service/share'
import { submitHumanInputForm as submitHumanInputFormService } from '@/service/workflow'
import GenerationActionGroups from './action-groups'
import {
  buildPromptLogItem,
  getDefaultGenerationTab,
  getGenerationTaskLabel,
  MAX_GENERATION_DEPTH,
  shouldShowWorkflowResultTabs,
} from './utils'
import WorkflowBody from './workflow-body'

type IGenerationItemProps = {
  isWorkflow?: boolean
  workflowProcessData?: WorkflowProcess
  className?: string
  isError: boolean
  onRetry: () => void
  prepareHumanInputSubmission?: () => Promise<boolean>
  content: any
  messageId?: string | null
  conversationId?: string
  isLoading?: boolean
  isResponding?: boolean
  isInWebApp?: boolean
  moreLikeThis?: boolean
  depth?: number
  feedback?: FeedbackType
  onFeedback?: (feedback: FeedbackType) => void
  onSave?: (messageId: string) => void
  isBelowMd?: boolean
  appSourceType: AppSourceType
  installedAppId?: string
  taskId?: string
  controlClearMoreLikeThis?: number
  supportFeedback?: boolean
  isShowTextToSpeech?: boolean
  onOpenLog?: (item: IChatItem) => void
  hideProcessDetail?: boolean
  siteInfo: SiteInfo | null
  inSidePanel?: boolean
}

const GenerationItem: FC<IGenerationItemProps> = ({
  isWorkflow,
  workflowProcessData,
  className,
  isError,
  onRetry,
  prepareHumanInputSubmission,
  content,
  messageId,
  isLoading,
  isResponding,
  moreLikeThis,
  isInWebApp = false,
  feedback,
  onFeedback,
  onSave,
  depth = 1,
  isBelowMd,
  appSourceType,
  installedAppId,
  taskId,
  controlClearMoreLikeThis,
  supportFeedback,
  isShowTextToSpeech,
  onOpenLog,
  hideProcessDetail,
  siteInfo,
  inSidePanel,
}) => {
  const { t } = useTranslation(['appDebug', 'common', 'share'])
  const params = useParams()
  const connections = useOptionalWebAppConnections()
  const connectionsReady = appSourceType !== AppSourceType.webApp || (connections?.canRun ?? true)
  const isTop = depth === 1
  const [completionRes, setCompletionRes] = useState('')
  const [childMessageId, setChildMessageId] = useState<string | null>(null)
  const [childFeedback, setChildFeedback] = useState<FeedbackType>({
    rating: null,
  })
  const { config } = useChatContext()

  const handleFeedback = async (childFeedback: FeedbackType) => {
    if (!childMessageId) return
    try {
      await updateFeedback(
        { messageId: childMessageId, body: { rating: childFeedback.rating } },
        appSourceType,
        installedAppId,
      )
    } catch (error) {
      reportRequestError(error)
      return
    }
    setChildFeedback(childFeedback)
  }

  const [isQuerying, { setTrue: startQuerying, setFalse: stopQuerying }] = useBoolean(false)

  const childProps = {
    isInWebApp,
    content: completionRes,
    messageId: childMessageId,
    depth: depth + 1,
    moreLikeThis: true,
    onFeedback: handleFeedback,
    isLoading: isQuerying,
    feedback: childFeedback,
    onSave,
    isShowTextToSpeech,
    isBelowMd,
    appSourceType,
    installedAppId,
    controlClearMoreLikeThis,
    isWorkflow,
    onOpenLog,
    siteInfo,
    taskId,
  }

  const handleMoreLikeThis = async () => {
    if (isQuerying || !messageId) {
      toast.warning(t(($) => $['errorMessage.waitForResponse'], { ns: 'appDebug' }))
      return
    }
    startQuerying()
    try {
      const res: any = await fetchMoreLikeThis(messageId, appSourceType, installedAppId)
      setCompletionRes(res.answer)
      setChildFeedback({
        rating: null,
      })
      setChildMessageId(res.id)
    } catch (error) {
      reportRequestError(error)
    } finally {
      stopQuerying()
    }
  }

  useEffect(() => {
    if (controlClearMoreLikeThis) {
      // oxlint-disable-next-line eslint-react/set-state-in-effect -- Parent clear counter resets nested child generation ID.
      setChildMessageId(null)
      // oxlint-disable-next-line eslint-react/set-state-in-effect -- Parent clear counter resets nested child completion output.
      setCompletionRes('')
    }
  }, [controlClearMoreLikeThis])

  // regeneration clear child
  useEffect(() => {
    if (isLoading)
      // oxlint-disable-next-line eslint-react/set-state-in-effect -- Clear nested child generation ID when regeneration starts.
      setChildMessageId(null)
  }, [isLoading])

  const handleOpenLog = async () => {
    if (!onOpenLog) return
    let data: Awaited<ReturnType<typeof fetchTextGenerationMessage>>
    try {
      data = await fetchTextGenerationMessage({
        appId: params.appId as string,
        messageId: messageId!,
      })
    } catch (error) {
      reportRequestError(error)
      return
    }
    const promptLog = buildPromptLogItem(data)
    onOpenLog({
      id: promptLog.id,
      // The prompt log modal only renders `log`; message file entries are passed through as-is.
      log: promptLog.log as IChatItem['log'],
      content: data.answer,
      isAnswer: true,
    })
  }

  const [currentTab, setCurrentTab] = useState<string>('DETAIL')
  const showResultTabs = shouldShowWorkflowResultTabs(workflowProcessData)
  const switchTab = async (tab: string) => {
    setCurrentTab(tab)
  }
  useEffect(() => {
    // oxlint-disable-next-line eslint-react/set-state-in-effect -- Sync the active result tab to the workflow execution default when workflowProcessData changes.
    setCurrentTab(getDefaultGenerationTab(workflowProcessData))
  }, [workflowProcessData])
  const handleSubmitHumanInputForm = useCallback(
    async (formToken: string, formData: HumanInputFormSubmitData) => {
      if (!connectionsReady) return
      const { form_version: formVersion, ...submission } = formData
      if (appSourceType === AppSourceType.installedApp) {
        try {
          await submitHumanInputFormService(formToken, submission, formVersion)
        } catch (error) {
          reportRequestError(error)
          throw error
        }
      } else {
        try {
          if (appSourceType === AppSourceType.webApp && prepareHumanInputSubmission)
            await prepareHumanInputFormSubmission(prepareHumanInputSubmission)
          await submitHumanInputForm(formToken, submission, formVersion)
        } catch (error) {
          reportRequestError(error)
          throw error
        }
      }
    },
    [appSourceType, connectionsReady, prepareHumanInputSubmission],
  )

  return (
    <>
      <div className={cn('relative', !isTop && 'mt-3', className)}>
        {isLoading && (
          <div
            className={cn(
              'flex h-10 items-center',
              !inSidePanel && 'rounded-2xl border-t border-divider-subtle bg-chat-bubble-bg',
            )}
          >
            <LoadingPlaceholder />
          </div>
        )}
        {!isLoading && (
          <>
            {/* result content */}
            <div
              className={cn(
                'relative',
                !inSidePanel && 'rounded-2xl border-t border-divider-subtle bg-chat-bubble-bg',
              )}
            >
              <WorkflowBody
                content={content}
                currentTab={currentTab}
                depth={depth}
                hideProcessDetail={hideProcessDetail}
                isError={isError}
                humanInputFormDisabled={!connectionsReady}
                onSubmitHumanInputForm={handleSubmitHumanInputForm}
                onSwitchTab={switchTab}
                showResultTabs={showResultTabs}
                siteInfo={siteInfo}
                taskId={taskId}
                workflowProcessData={workflowProcessData}
              />
              {!workflowProcessData && taskId && (
                <div
                  className={cn(
                    'sticky inset-s-0 top-0 flex w-full items-center rounded-t-2xl bg-components-actionbar-bg p-4 pb-3 system-2xs-medium-uppercase text-text-accent-secondary',
                    isError && 'text-text-destructive',
                  )}
                >
                  <RiPlayList2Line className="me-1 size-3" />
                  <span>{t(($) => $['generation.execution'], { ns: 'share' })}</span>
                  <span className="px-1">·</span>
                  <span>{getGenerationTaskLabel(taskId, depth)}</span>
                </div>
              )}
              {isError && (
                <div className="p-4 pt-0 body-lg-regular text-text-quaternary">
                  {t(($) => $['generation.batchFailed.outputPlaceholder'], { ns: 'share' })}
                </div>
              )}
              {!workflowProcessData && !isError && typeof content === 'string' && (
                <div className={cn('p-4', taskId && 'pt-0')}>
                  <Markdown content={content} />
                </div>
              )}
            </div>
            {/* meta data */}
            <div
              className={cn(
                'relative mt-1 h-4 px-4 system-xs-regular text-text-quaternary',
                isBelowMd &&
                  (childMessageId || isQuerying) &&
                  depth < MAX_GENERATION_DEPTH &&
                  'ps-10',
              )}
            >
              {!isWorkflow && (
                <span>
                  {content?.length} {t(($) => $['unit.char'], { ns: 'common' })}
                </span>
              )}
              {/* action buttons */}
              <div className="absolute inset-e-2 bottom-1 flex items-center">
                <GenerationActionGroups
                  appSourceType={appSourceType}
                  content={content}
                  currentTab={currentTab}
                  depth={depth}
                  feedback={feedback}
                  isError={isError}
                  isInWebApp={isInWebApp}
                  isResponding={isResponding}
                  isShowTextToSpeech={isShowTextToSpeech}
                  isWorkflow={isWorkflow}
                  messageId={messageId}
                  moreLikeThis={moreLikeThis}
                  onFeedback={onFeedback}
                  onMoreLikeThis={handleMoreLikeThis}
                  onOpenLog={onOpenLog ? handleOpenLog : undefined}
                  onRetry={onRetry}
                  onSave={onSave}
                  supportFeedback={supportFeedback}
                  voice={config?.text_to_speech?.voice}
                  workflowProcessData={workflowProcessData}
                />
              </div>
            </div>
            {/* more like this elements */}
            {!isTop && (
              <div
                className={cn(
                  'absolute -top-8 flex h-8.25 w-4 justify-center',
                  isBelowMd ? 'inset-s-4.25' : 'inset-s-[50%] translate-x-[-50%]',
                )}
              >
                <div className="h-full w-0.5 bg-divider-regular"></div>
                <div
                  className={cn(
                    'absolute inset-s-0 flex h-4 w-4 items-center justify-center rounded-2xl border-[0.5px] border-divider-subtle bg-util-colors-blue-blue-500 shadow-xs',
                    isBelowMd ? 'top-[3.5px]' : 'top-2',
                  )}
                >
                  <RiSparklingFill className="size-3 text-text-primary-on-surface" />
                </div>
              </div>
            )}
          </>
        )}
      </div>
      {(childMessageId || isQuerying) && depth < MAX_GENERATION_DEPTH && (
        <GenerationItem {...(childProps as any)} />
      )}
    </>
  )
}
export default React.memo(GenerationItem)
