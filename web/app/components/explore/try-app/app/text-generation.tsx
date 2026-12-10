'use client'
import type { InputValueTypes, Task } from '@/app/components/share/text-generation/types'
import type { MoreLikeThisConfig, PromptConfig, TextToSpeechConfig } from '@/models/debug'
import type { AppData, CustomConfigValueType, SiteInfo } from '@/models/share'
import type { VisionFile, VisionSettings } from '@/types/app'
import { Alert, AlertClose, AlertTitle } from '@langgenius/dify-ui/alert'
import { cn } from '@langgenius/dify-ui/cn'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import Res from '@/app/components/share/text-generation/result'
import RunOnce from '@/app/components/share/text-generation/run-once'
import { TaskStatus } from '@/app/components/share/text-generation/types'
import { appDefaultIconBackground } from '@/config'
import { useWebAppStore } from '@/context/web-app-context'
import { AppSourceType } from '@/service/share'
import { tryAppParamsQueryOptions } from '@/service/try-app-queries'
import { Resolution, TransferMethod } from '@/types/app'
import { userInputsFormToPromptVariables } from '@/utils/model-config'

type Props = {
  appId: string
  className?: string
  isWorkflow?: boolean
  appData: AppData | null
}

type TryAppResultProps = {
  task?: Task
  isWorkflow?: boolean
  isBelowMd: boolean
  appId: string
  promptConfig: PromptConfig
  moreLikeThisConfig: MoreLikeThisConfig | null
  inputs: Record<string, InputValueTypes>
  controlSend: number
  onShowRes: () => void
  onCompleted: () => void
  visionConfig: VisionSettings
  completionFiles: VisionFile[]
  textToSpeechConfig: TextToSpeechConfig | null
  siteInfo: SiteInfo
  onRunStart: () => void
}

const TryAppResult = ({
  task,
  isWorkflow,
  isBelowMd,
  appId,
  promptConfig,
  moreLikeThisConfig,
  inputs,
  controlSend,
  onShowRes,
  onCompleted,
  visionConfig,
  completionFiles,
  textToSpeechConfig,
  siteInfo,
  onRunStart,
}: TryAppResultProps) => (
  <Res
    isWorkflow={!!isWorkflow}
    isCallBatchAPI={false}
    isBelowMd={isBelowMd}
    appSourceType={AppSourceType.tryApp}
    appId={appId}
    isError={task?.status === TaskStatus.failed}
    promptConfig={promptConfig}
    moreLikeThisEnabled={!!moreLikeThisConfig?.enabled}
    inputs={inputs}
    controlSend={controlSend}
    onShowRes={onShowRes}
    handleSaveMessage={noop}
    taskId={task?.id}
    onCompleted={onCompleted}
    visionConfig={visionConfig}
    completionFiles={completionFiles}
    isShowTextToSpeech={!!textToSpeechConfig?.enabled}
    siteInfo={siteInfo}
    onRunStart={onRunStart}
  />
)

const TextGeneration = ({ appId, className, isWorkflow, appData }: Props) => {
  const { t } = useTranslation(['explore', 'share', 'common'])
  const [descExpanded, setDescExpanded] = useState(false)
  const [showDescToggle, setShowDescToggle] = useState(false)
  const handleDescRef = useCallback((node: HTMLDivElement | null) => {
    setShowDescToggle(!!node && node.scrollHeight > node.clientHeight)
  }, [])
  const isBelowMd = useMediaQuery('(width < 48rem)', {})

  const [inputs, doSetInputs] = useState<Record<string, InputValueTypes>>({})
  const inputsRef = useRef<Record<string, InputValueTypes>>(inputs)
  const setInputs = useCallback((newInputs: Record<string, InputValueTypes>) => {
    doSetInputs(newInputs)
    inputsRef.current = newInputs
  }, [])

  const updateAppInfo = useWebAppStore((s) => s.updateAppInfo)
  const { data: tryAppParams } = useQuery(tryAppParamsQueryOptions(appId))

  const updateAppParams = useWebAppStore((s) => s.updateAppParams)
  const appParams = useWebAppStore((s) => s.appParams)
  const [siteInfo, setSiteInfo] = useState<SiteInfo | null>(null)
  const [promptConfig, setPromptConfig] = useState<PromptConfig | null>(null)
  const [customConfig, setCustomConfig] = useState<Record<string, CustomConfigValueType> | null>(
    null,
  )
  const [moreLikeThisConfig, setMoreLikeThisConfig] = useState<MoreLikeThisConfig | null>(null)
  const [textToSpeechConfig, setTextToSpeechConfig] = useState<TextToSpeechConfig | null>(null)
  const [controlSend, setControlSend] = useState(0)
  const [visionConfig, setVisionConfig] = useState<VisionSettings>({
    enabled: false,
    number_limits: 2,
    detail: Resolution.low,
    transfer_methods: [TransferMethod.local_file],
  })
  const [completionFiles, setCompletionFiles] = useState<VisionFile[]>([])
  const [isShowResultPanel, setIsShowResultPanel] = useState(false)
  const showResultPanel = () => {
    // fix: useClickAway hideResSidebar will close sidebar
    setTimeout(() => {
      setIsShowResultPanel(true)
    }, 0)
  }

  const handleSend = () => {
    setControlSend(Date.now())
    showResultPanel()
  }

  const [resultExisted, setResultExisted] = useState(false)

  useEffect(() => {
    if (!appData) return
    updateAppInfo(appData)
  }, [appData, updateAppInfo])

  useEffect(() => {
    if (!tryAppParams) return
    updateAppParams(tryAppParams)
  }, [tryAppParams, updateAppParams])

  useEffect(() => {
    ;(async () => {
      if (!appData || !appParams) return
      const { site: siteInfo, custom_config } = appData
      setSiteInfo(siteInfo)
      setCustomConfig(custom_config)

      const { user_input_form, more_like_this, file_upload, text_to_speech } = appParams
      setVisionConfig({
        // legacy of image upload compatible
        ...file_upload,
        transfer_methods:
          file_upload?.allowed_file_upload_methods || file_upload?.allowed_upload_methods,
        // legacy of image upload compatible
        image_file_size_limit: appParams?.system_parameters?.image_file_size_limit,
        fileUploadConfig: appParams?.system_parameters,
      } as VisionSettings)
      const prompt_variables = userInputsFormToPromptVariables(user_input_form)
      setPromptConfig({
        prompt_template: '', // placeholder for future
        prompt_variables,
      })
      setMoreLikeThisConfig(more_like_this)
      setTextToSpeechConfig(text_to_speech)
    })()
  }, [appData, appParams])

  const [isCompleted, setIsCompleted] = useState(false)
  const handleCompleted = useCallback(() => {
    setIsCompleted(true)
  }, [])
  const [isHideTryNotice, setIsHideTryNotice] = useState(false)

  if (!siteInfo || !promptConfig) {
    return (
      <div className={cn('flex h-screen items-center', className)}>
        <LoadingPlaceholder className="h-full" />
      </div>
    )
  }

  const renderResWrap = (
    <div className={cn('relative flex h-full flex-col', 'rounded-e-2xl bg-chatbot-bg')}>
      <div className={cn('flex h-0 grow flex-col overflow-y-auto p-6')}>
        {isCompleted && !isHideTryNotice && (
          <Alert type="info" className="mb-3 shrink-0">
            <AlertTitle>{t(($) => $['tryApp.tryInfo'], { ns: 'explore' })}</AlertTitle>
            <AlertClose
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              onClick={() => setIsHideTryNotice(true)}
            />
          </Alert>
        )}
        <TryAppResult
          isWorkflow={isWorkflow}
          isBelowMd={isBelowMd}
          appId={appId}
          promptConfig={promptConfig}
          moreLikeThisConfig={moreLikeThisConfig}
          inputs={inputs}
          controlSend={controlSend}
          onShowRes={showResultPanel}
          onCompleted={handleCompleted}
          visionConfig={visionConfig}
          completionFiles={completionFiles}
          textToSpeechConfig={textToSpeechConfig}
          siteInfo={siteInfo}
          onRunStart={() => setResultExisted(true)}
        />
      </div>
    </div>
  )

  return (
    <div
      className={cn(
        'rounded-2xl border border-components-panel-border bg-background-section-burn',
        isBelowMd ? 'flex-col' : 'flex',
        'h-full rounded-2xl shadow-md',
        className,
      )}
    >
      {/* Left */}
      <div
        className={cn(
          'relative flex h-full shrink-0 flex-col',
          !isBelowMd && 'w-150 max-w-[50%]',
          'rounded-s-2xl bg-components-panel-bg',
        )}
      >
        {/* Header */}
        <div className={cn('shrink-0 space-y-4 pb-2', isBelowMd ? 'p-4 pb-0' : 'p-8 pb-0')}>
          <div className="flex items-center gap-3">
            <AppIcon
              fallback={{ content: '🤖', background: appDefaultIconBackground }}
              size={isBelowMd ? 'small' : 'large'}
              icon={siteInfo}
            />
            <div className="grow truncate system-md-semibold text-text-secondary">
              {siteInfo.title}
            </div>
          </div>
          {siteInfo.description && (
            <div>
              <div
                ref={handleDescRef}
                className={cn(
                  'relative system-xs-regular wrap-break-word whitespace-pre-wrap text-text-tertiary',
                  !descExpanded && 'line-clamp-3',
                  descExpanded && 'max-h-32 overflow-y-auto',
                )}
              >
                {siteInfo.description}
                {!descExpanded && showDescToggle && (
                  <div className="pointer-events-none absolute inset-x-0 bottom-0 h-6 bg-linear-to-b from-components-panel-bg-transparent to-components-panel-bg" />
                )}
              </div>
              {showDescToggle && (
                <button
                  type="button"
                  className="mt-0.5 flex items-center gap-0.5 system-xs-regular text-text-accent hover:opacity-80"
                  onClick={() => setDescExpanded((v) => !v)}
                >
                  {descExpanded ? (
                    <>
                      <span aria-hidden="true" className="i-ri-arrow-up-s-line size-3" />
                      {t(($) => $['chat.collapse'], { ns: 'share' })}
                    </>
                  ) : (
                    <>
                      <span aria-hidden="true" className="i-ri-arrow-down-s-line size-3" />
                      {t(($) => $['chat.expand'], { ns: 'share' })}
                    </>
                  )}
                </button>
              )}
            </div>
          )}
        </div>
        {/* form */}
        <div
          className={cn(
            'h-0 grow overflow-y-auto',
            isBelowMd ? 'px-4' : 'px-8',
            isBelowMd &&
              resultExisted &&
              customConfig?.remove_webapp_brand &&
              'rounded-b-2xl border-b-[0.5px] border-divider-regular',
          )}
        >
          <RunOnce
            siteInfo={siteInfo}
            inputs={inputs}
            inputsRef={inputsRef}
            onInputsChange={setInputs}
            promptConfig={promptConfig}
            onSend={handleSend}
            visionConfig={visionConfig}
            onVisionFilesChange={setCompletionFiles}
          />
        </div>
      </div>

      {/* Result */}
      <div className={cn('h-full w-0 grow')}>
        {isBelowMd && (
          <button
            type="button"
            aria-expanded={isShowResultPanel}
            aria-label={t(($) => $[isShowResultPanel ? 'chat.collapse' : 'chat.expand'], {
              ns: 'share',
            })}
            className={cn(
              'border-0 bg-transparent focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              isShowResultPanel
                ? 'flex w-full items-center justify-center p-2 pt-6'
                : 'absolute inset-s-0 top-0 z-10 flex w-full items-center justify-center px-2 pt-0.75 pb-14.25',
            )}
            onClick={() => {
              if (isShowResultPanel) setIsShowResultPanel(false)
              else showResultPanel()
            }}
          >
            <span aria-hidden className="h-1 w-8 cursor-grab rounded-sm bg-divider-solid" />
          </button>
        )}
        {renderResWrap}
      </div>
    </div>
  )
}

export default memo(TextGeneration)
