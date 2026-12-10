import type { AppDetailSiteResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
import type {
  EmbeddedWebAppRoute,
  WorkflowHiddenStartVariable,
  WorkflowLaunchInputValue,
} from '../app-card-utils'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import {
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  ScrollArea,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useSuspenseQuery } from '@tanstack/react-query'
import copy from 'copy-to-clipboard'
import { Suspense, use, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createTheme } from '@/app/components/base/chat/embedded-chatbot/theme/theme'
import { InputVarType } from '@/app/components/workflow/types'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { basePath } from '@/utils/var'
import {
  compressAndEncodeBase64,
  createWorkflowLaunchInitialValues,
  getChromePluginContent,
  getEmbeddedIframeSnippet,
  getEmbeddedScriptSnippet,
  isWorkflowLaunchInputSupported,
} from '../app-card-utils'
import WorkflowHiddenInputFields from '../workflow-hidden-input-fields'
import style from './style.module.css'

type EmbeddedDialogContentProps = {
  siteInfo?: Partial<Pick<AppDetailSiteResponse, 'chat_color_theme' | 'chat_color_theme_inverted'>>
  accessToken: string
  appBaseUrl?: string
  webAppRoute?: EmbeddedWebAppRoute
  hiddenInputs?: WorkflowHiddenStartVariable[]
}

const OPTION_KEYS = ['iframe', 'scripts', 'chromePlugin'] as const
const prefixEmbedded = 'overview.appInfo.embedded'

type Option = (typeof OPTION_KEYS)[number]

const optionIconClassName: Record<Option, string> = {
  iframe: style.iframeIcon!,
  scripts: style.scriptsIcon!,
  chromePlugin: style.chromePluginIcon!,
}

const getSerializedHiddenInputValue = (
  variable: WorkflowHiddenStartVariable,
  values: Record<string, WorkflowLaunchInputValue>,
) => {
  const rawValue = values[variable.variable]
  if (variable.type === InputVarType.checkbox) return String(Boolean(rawValue))

  return String(rawValue ?? '')
}

const buildEmbeddedIframeUrl = async ({
  appBaseUrl,
  accessToken,
  webAppRoute,
  variables,
  values,
}: {
  appBaseUrl: string
  accessToken: string
  webAppRoute: EmbeddedWebAppRoute
  variables: WorkflowHiddenStartVariable[]
  values: Record<string, WorkflowLaunchInputValue>
}) => {
  const iframeUrl = new URL(
    `${appBaseUrl}${basePath}/${webAppRoute}/${accessToken}`,
    window.location.origin,
  )

  await Promise.all(
    variables.map(async (variable) => {
      iframeUrl.searchParams.set(
        variable.variable,
        await compressAndEncodeBase64(getSerializedHiddenInputValue(variable, values)),
      )
    }),
  )

  return iframeUrl.toString()
}

const AsyncEmbeddedOptionContent = ({
  option,
  iframeUrlPromise,
  latestResolvedIframeUrlRef,
}: {
  option: Option
  iframeUrlPromise: Promise<string>
  latestResolvedIframeUrlRef: RefObject<string>
}) => {
  const iframeUrl = use(iframeUrlPromise)
  latestResolvedIframeUrlRef.current = iframeUrl

  if (option === 'chromePlugin') return getChromePluginContent(iframeUrl)

  return getEmbeddedIframeSnippet(iframeUrl)
}

const EmbeddedContent = ({
  siteInfo,
  appBaseUrl,
  accessToken,
  webAppRoute = 'chatbot',
  hiddenInputs,
}: Required<Pick<EmbeddedDialogContentProps, 'accessToken' | 'appBaseUrl'>> &
  Pick<EmbeddedDialogContentProps, 'siteInfo' | 'webAppRoute' | 'hiddenInputs'>) => {
  const { t } = useTranslation(['appOverview'])
  const supportedHiddenInputs = useMemo<WorkflowHiddenStartVariable[]>(
    () => (hiddenInputs ?? []).filter(isWorkflowLaunchInputSupported),
    [hiddenInputs],
  )
  const initialHiddenInputValues = useMemo(
    () => createWorkflowLaunchInitialValues(supportedHiddenInputs),
    [supportedHiddenInputs],
  )
  const previewLabelId = useId()
  const [option, setOption] = useState<Option>('iframe')
  const [copiedOption, setCopiedOption] = useState<Option | null>(null)
  const [hiddenInputValues, setHiddenInputValues] = useState<
    Record<string, WorkflowLaunchInputValue>
  >(() => initialHiddenInputValues)
  const [previewIframeUrlPromise, setPreviewIframeUrlPromise] = useState<Promise<string>>(() =>
    buildEmbeddedIframeUrl({
      appBaseUrl,
      accessToken,
      webAppRoute,
      variables: supportedHiddenInputs,
      values: initialHiddenInputValues,
    }),
  )
  const latestResolvedIframeUrlRef = useRef('')

  const { data: currentEnv } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.meta.currentEnv,
  })
  const theme = createTheme(
    siteInfo?.chat_color_theme ?? null,
    siteInfo?.chat_color_theme_inverted ?? false,
  )
  const isTestEnv = currentEnv === 'TESTING' || currentEnv === 'DEVELOPMENT'

  const handleHiddenInputValueChange = (variable: string, value: WorkflowLaunchInputValue) => {
    const nextHiddenInputValues = {
      ...hiddenInputValues,
      [variable]: value,
    }

    setCopiedOption(null)
    setHiddenInputValues(nextHiddenInputValues)
    setPreviewIframeUrlPromise(
      buildEmbeddedIframeUrl({
        appBaseUrl,
        accessToken,
        webAppRoute,
        variables: supportedHiddenInputs,
        values: nextHiddenInputValues,
      }),
    )
  }
  const scriptsContent = useMemo(
    () =>
      getEmbeddedScriptSnippet({
        url: appBaseUrl,
        token: accessToken,
        webAppRoute,
        primaryColor: theme.primaryColor,
        isTestEnv,
        inputValues: hiddenInputValues,
      }),
    [accessToken, appBaseUrl, hiddenInputValues, isTestEnv, theme.primaryColor, webAppRoute],
  )

  const onClickCopy = async (selectedOption: Option) => {
    const latestIframeUrl = await buildEmbeddedIframeUrl({
      appBaseUrl,
      accessToken,
      webAppRoute,
      variables: supportedHiddenInputs,
      values: hiddenInputValues,
    })

    if (selectedOption === 'chromePlugin') {
      const splitUrl = getChromePluginContent(latestIframeUrl).split(': ')
      if (splitUrl.length > 1) void copy(splitUrl[1]!)
    } else if (selectedOption === 'iframe') {
      void copy(getEmbeddedIframeSnippet(latestIframeUrl))
    } else {
      void copy(scriptsContent)
    }
    setCopiedOption(selectedOption)
  }

  const navigateToChromeUrl = () => {
    window.open(
      'https://chrome.google.com/webstore/detail/dify-chatbot/ceehdapohffmjmkdcifjofadiaoeggaf',
      '_blank',
      'noopener,noreferrer',
    )
  }

  return (
    <>
      {supportedHiddenInputs.length > 0 && (
        <Collapsible className="mb-6 rounded-xl border-[0.5px] border-components-panel-border bg-background-section">
          <CollapsibleTrigger className="group flex w-full items-center justify-between gap-3 rounded-xl px-4 py-3 text-start">
            <div>
              <div className="system-sm-medium text-text-primary">
                {t(($) => $[`${prefixEmbedded}.hiddenInputs.title`], { ns: 'appOverview' })}
              </div>
              <div className="mt-1 system-xs-regular text-text-tertiary">
                {t(($) => $[`${prefixEmbedded}.hiddenInputs.description`], { ns: 'appOverview' })}
              </div>
            </div>
            <span
              aria-hidden
              className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary group-data-panel-open:rotate-90"
            />
          </CollapsibleTrigger>
          <CollapsiblePanel>
            <div className="max-h-72 space-y-4 overflow-y-auto border-t-[0.5px] border-divider-subtle px-4 py-4">
              <WorkflowHiddenInputFields
                hiddenVariables={supportedHiddenInputs}
                values={hiddenInputValues}
                onValueChange={handleHiddenInputValueChange}
                fieldIdPrefix="embedded-hidden-input"
              />
            </div>
          </CollapsiblePanel>
        </Collapsible>
      )}
      <Tabs
        value={option}
        onValueChange={(value) => {
          setOption(value as Option)
          setCopiedOption(null)
        }}
      >
        <TabsList
          aria-label={t(($) => $[`${prefixEmbedded}.title`], { ns: 'appOverview' })}
          className="flex items-center justify-between gap-0"
        >
          {OPTION_KEYS.map((v) => (
            <TabsTab
              key={v}
              value={v}
              aria-label={t(($) => $[`${prefixEmbedded}.${v}`], { ns: 'appOverview' }) || v}
              className={cn(
                style.option,
                optionIconClassName[v],
                'border-0! p-0!',
                option === v && style.active,
              )}
            />
          ))}
        </TabsList>
        {OPTION_KEYS.map((v) => {
          const previewFallback = latestResolvedIframeUrlRef.current
            ? v === 'chromePlugin'
              ? getChromePluginContent(latestResolvedIframeUrlRef.current)
              : getEmbeddedIframeSnippet(latestResolvedIframeUrlRef.current)
            : ''

          return (
            <TabsPanel key={v} value={v} tabIndex={-1}>
              {v === 'chromePlugin' && (
                <div className="mt-6 w-full">
                  <button
                    type="button"
                    className={cn(
                      'inline-flex w-full items-center justify-center gap-2 rounded-lg py-3',
                      'shrink-0 bg-primary-600 text-white hover:bg-primary-600/75 hover:shadow-sm',
                    )}
                    onClick={navigateToChromeUrl}
                  >
                    <div className={`relative size-4 ${style.pluginInstallIcon}`}></div>
                    <div className="font-['Inter'] text-sm leading-tight font-medium text-white">
                      {t(($) => $[`${prefixEmbedded}.chromePlugin`], { ns: 'appOverview' })}
                    </div>
                  </button>
                </div>
              )}
              <div
                className={cn(
                  'inline-flex w-full flex-col items-start justify-start rounded-lg border-[0.5px] border-components-panel-border bg-background-section',
                  'mt-6',
                )}
              >
                <div className="inline-flex items-center justify-start gap-2 self-stretch rounded-t-lg bg-background-section-burn py-1 ps-3 pe-1">
                  <div
                    id={`${previewLabelId}-${v}`}
                    className="min-w-0 flex-1 system-sm-medium wrap-break-word text-text-secondary"
                  >
                    {t(($) => $[`${prefixEmbedded}.${v}`], { ns: 'appOverview' })}
                  </div>
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <IconButton
                          className="shrink-0"
                          aria-label={
                            (copiedOption === v
                              ? t(($) => $[`${prefixEmbedded}.copied`], { ns: 'appOverview' })
                              : t(($) => $[`${prefixEmbedded}.copy`], { ns: 'appOverview' })) || ''
                          }
                          onClick={() => void onClickCopy(v)}
                        >
                          {copiedOption === v ? (
                            <span aria-hidden="true" className="i-ri-clipboard-fill size-4" />
                          ) : (
                            <span aria-hidden="true" className="i-ri-clipboard-line size-4" />
                          )}
                        </IconButton>
                      }
                    />
                    <TooltipContent>
                      {(copiedOption === v
                        ? t(($) => $[`${prefixEmbedded}.copied`], { ns: 'appOverview' })
                        : t(($) => $[`${prefixEmbedded}.copy`], { ns: 'appOverview' })) || ''}
                    </TooltipContent>
                  </Tooltip>
                </div>
                <ScrollArea className="w-full rounded-b-lg">
                  <ScrollAreaViewport
                    role="region"
                    aria-labelledby={`${previewLabelId}-${v}`}
                    tabIndex={0}
                    className="flex max-h-[clamp(180px,calc(100dvh-320px),360px)] items-start justify-start gap-2 p-3"
                  >
                    <div className="shrink grow basis-0 font-mono text-[13px] leading-tight text-text-secondary">
                      <pre className="select-text">
                        {v === 'scripts' ? (
                          scriptsContent
                        ) : (
                          <Suspense fallback={previewFallback}>
                            <AsyncEmbeddedOptionContent
                              option={v}
                              iframeUrlPromise={previewIframeUrlPromise}
                              latestResolvedIframeUrlRef={latestResolvedIframeUrlRef}
                            />
                          </Suspense>
                        )}
                      </pre>
                    </div>
                  </ScrollAreaViewport>
                  <ScrollAreaScrollbar orientation="vertical">
                    <ScrollAreaThumb />
                  </ScrollAreaScrollbar>
                  <ScrollAreaScrollbar orientation="horizontal">
                    <ScrollAreaThumb />
                  </ScrollAreaScrollbar>
                  <ScrollAreaCorner />
                </ScrollArea>
              </div>
            </TabsPanel>
          )
        })}
      </Tabs>
    </>
  )
}

export function EmbeddedDialogContent({
  siteInfo,
  appBaseUrl,
  accessToken,
  webAppRoute = 'chatbot',
  hiddenInputs,
}: EmbeddedDialogContentProps) {
  const { t } = useTranslation(['appOverview', 'common'])

  return (
    <DialogContent className="w-160">
      <DialogHeader>
        <DialogTitle>{t(($) => $[`${prefixEmbedded}.title`], { ns: 'appOverview' })}</DialogTitle>
        <DialogDescription>
          {t(($) => $[`${prefixEmbedded}.explanation`], { ns: 'appOverview' })}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        <Suspense
          fallback={
            <div className="py-8 text-text-tertiary">{t(($) => $.loading, { ns: 'common' })}</div>
          }
        >
          <EmbeddedContent
            key={`${appBaseUrl ?? ''}:${accessToken}:${webAppRoute}:${JSON.stringify(hiddenInputs ?? [])}`}
            siteInfo={siteInfo}
            appBaseUrl={appBaseUrl ?? ''}
            accessToken={accessToken}
            webAppRoute={webAppRoute}
            hiddenInputs={hiddenInputs}
          />
        </Suspense>
      </DialogBody>
    </DialogContent>
  )
}
