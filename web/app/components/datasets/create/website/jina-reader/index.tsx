import type { CrawlOptions, CrawlResultItem } from '@/models/datasets'
import { useQueryState } from 'nuqs'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { toast } from '@/app/notifications'
import { DataSourceProvider } from '@/models/common'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { sleep } from '@/utils'
import { getErrorMessage } from '@/utils/error-message'
import CrawledResult from '../base/crawled-result'
import Crawling from '../base/crawling'
import ErrorMessage from '../base/error-message'
import Header from '../base/header'
import OptionsWrap from '../base/options-wrap'
import UrlInput from '../base/url-input'
import Options from './options'

const ERROR_I18N_PREFIX = 'errorMsg'
const I18N_PREFIX = 'stepOne.website'
const JINA_READER_PROGRESS_STATUSES = new Set(['active', 'pending', 'processing', 'running'])

type CrawlFailure = { error: unknown } | { message?: string }

type Props = {
  onPreview: (payload: CrawlResultItem) => void
  checkedCrawlResult: CrawlResultItem[]
  onCheckedCrawlResultChange: (payload: CrawlResultItem[]) => void
  onJobIdChange: (jobId: string) => void
  crawlOptions: CrawlOptions
  onCrawlOptionsChange: (payload: CrawlOptions) => void
}
const Step = {
  init: 'init',
  running: 'running',
  finished: 'finished',
} as const
type Step = (typeof Step)[keyof typeof Step]
const JinaReader = ({
  onPreview,
  checkedCrawlResult,
  onCheckedCrawlResultChange,
  onJobIdChange,
  crawlOptions,
  onCrawlOptionsChange,
}: Props) => {
  const { t } = useTranslation(['common', 'datasetCreation'])
  const describeRequestError = useRequestErrorDescriber()
  const [step, setStep] = useState<Step>(Step.init)
  const [controlFoldOptions, setControlFoldOptions] = useState<number>(0)
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const handleSetting = useCallback(() => {
    setSettingsDestination('data-source')
  }, [setSettingsDestination])
  const checkValid = useCallback(
    (url: string) => {
      let errorMsg = ''
      if (!url) {
        errorMsg = t(($) => $[`${ERROR_I18N_PREFIX}.fieldRequired`], {
          ns: 'common',
          field: 'url',
        })
      }
      if (!errorMsg && !(url.startsWith('http://') || url.startsWith('https://')))
        errorMsg = t(($) => $[`${ERROR_I18N_PREFIX}.urlError`], { ns: 'common' })
      if (
        !errorMsg &&
        (crawlOptions.limit === null ||
          crawlOptions.limit === undefined ||
          crawlOptions.limit === '')
      ) {
        errorMsg = t(($) => $[`${ERROR_I18N_PREFIX}.fieldRequired`], {
          ns: 'common',
          field: t(($) => $[`${I18N_PREFIX}.limit`], { ns: 'datasetCreation' }),
        })
      }
      return {
        isValid: !errorMsg,
        errorMsg,
      }
    },
    [crawlOptions, t],
  )
  const isInit = step === Step.init
  const isCrawlFinished = step === Step.finished
  const isRunning = step === Step.running
  const [crawlResult, setCrawlResult] = useState<
    | {
        current: number
        total: number
        data: CrawlResultItem[]
        time_consuming: number | string
      }
    | undefined
  >(undefined)
  const [crawlFailure, setCrawlFailure] = useState<CrawlFailure>()
  const unknownErrorMessage = t(($) => $[`${I18N_PREFIX}.unknownError`], { ns: 'datasetCreation' })
  const crawlErrorMessage = !crawlFailure
    ? ''
    : 'error' in crawlFailure
      ? describeRequestError(crawlFailure.error, unknownErrorMessage)
      : crawlFailure.message || unknownErrorMessage
  const showError = isCrawlFinished && crawlErrorMessage
  const waitForCrawlFinished = useCallback(
    async function pollCrawlStatus(jobId: string) {
      try {
        const res = (await consoleClient.website.crawl.status.byJobId.get({
          params: { job_id: jobId },
          query: { provider: DataSourceProvider.jinaReader },
        })) as any
        if (res.status === 'completed') {
          return {
            isError: false,
            data: {
              ...res,
              total: Math.min(res.total, Number.parseFloat(crawlOptions.limit as string)),
            },
          }
        }
        if (
          res.status === 'failed' ||
          res.status === 'cancelled' ||
          !JINA_READER_PROGRESS_STATUSES.has(res.status)
        ) {
          return {
            isError: true,
            errorMessage: res.message,
            data: {
              data: [],
            },
          }
        }
        // update the progress
        setCrawlResult({
          ...res,
          total: Math.min(res.total, Number.parseFloat(crawlOptions.limit as string)),
        })
        onCheckedCrawlResultChange(res.data || []) // default select the crawl result
        await sleep(2500)
        return await pollCrawlStatus(jobId)
      } catch (e: any) {
        return {
          isError: true,
          errorMessage: getErrorMessage(e),
          data: {
            data: [],
          },
        }
      }
    },
    [crawlOptions.limit, onCheckedCrawlResultChange],
  )
  const handleRun = useCallback(
    async (url: string) => {
      const { isValid, errorMsg } = checkValid(url)
      if (!isValid) {
        toast.error(errorMsg)
        return
      }
      setStep(Step.running)
      // fold the options panel when the step leaves `init`,
      // previously synced via a setState in an effect on `step`
      setControlFoldOptions(Date.now())
      try {
        const startTime = Date.now()
        const res = (await consoleClient.website.crawl.post({
          body: {
            url,
            // Jina Reader has no crawl depth; the number input never leaves the checked limit empty.
            options: { ...crawlOptions, limit: Number(crawlOptions.limit), max_depth: undefined },
            provider: DataSourceProvider.jinaReader,
          },
        })) as any
        if (res.data) {
          const { title, content, description, url } = res.data
          const data = {
            current: 1,
            total: 1,
            data: [
              {
                title,
                markdown: content,
                description,
                source_url: url,
              },
            ],
            time_consuming: (Date.now() - startTime) / 1000,
          }
          setCrawlResult(data)
          onCheckedCrawlResultChange(data.data || [])
          setCrawlFailure(undefined)
        } else if (res.job_id) {
          const jobId = res.job_id
          onJobIdChange(jobId)
          const { isError, data, errorMessage } = await waitForCrawlFinished(jobId)
          if (isError) {
            setCrawlFailure({ message: errorMessage })
          } else {
            setCrawlResult(data)
            onCheckedCrawlResultChange(data.data || []) // default select the crawl result
            setCrawlFailure(undefined)
          }
        }
      } catch (e) {
        setCrawlFailure({ error: e })
      } finally {
        setStep(Step.finished)
        setControlFoldOptions(Date.now())
      }
    },
    [checkValid, crawlOptions, onCheckedCrawlResultChange, onJobIdChange, waitForCrawlFinished],
  )
  return (
    <div>
      <Header
        onClickConfiguration={handleSetting}
        title={t(($) => $[`${I18N_PREFIX}.jinaReaderTitle`], { ns: 'datasetCreation' })}
        buttonText={t(($) => $[`${I18N_PREFIX}.configureJinaReader`], { ns: 'datasetCreation' })}
        docTitle={t(($) => $[`${I18N_PREFIX}.jinaReaderDoc`], { ns: 'datasetCreation' })}
        docLink="https://jina.ai/reader"
      />
      <div className="mt-2 rounded-xl border border-components-panel-border bg-background-default-subtle p-4 pb-0">
        <UrlInput onRun={handleRun} isRunning={isRunning} />
        <OptionsWrap className="mt-4" controlFoldOptions={controlFoldOptions}>
          <Options className="mt-2" payload={crawlOptions} onChange={onCrawlOptionsChange} />
        </OptionsWrap>

        {!isInit && (
          <div className="relative -inset-s-4 mt-3 w-[calc(100%+32px)] rounded-b-xl">
            {isRunning && (
              <Crawling
                className="mb-2"
                crawledNum={crawlResult?.current || 0}
                totalNum={
                  crawlResult?.total || Number.parseFloat(crawlOptions.limit as string) || 0
                }
              />
            )}
            {showError && (
              <ErrorMessage
                className="mx-4 mt-2 mb-4"
                title={t(($) => $[`${I18N_PREFIX}.exceptionErrorTitle`], { ns: 'datasetCreation' })}
                errorMsg={crawlErrorMessage}
              />
            )}
            {isCrawlFinished && !showError && (
              <CrawledResult
                className="mb-2"
                list={crawlResult?.data || []}
                checkedList={checkedCrawlResult}
                onSelectedChange={onCheckedCrawlResultChange}
                onPreview={onPreview}
                usedTime={Number.parseFloat(crawlResult?.time_consuming as string) || 0}
              />
            )}
          </div>
        )}
      </div>
    </div>
  )
}
export default memo(JinaReader)
