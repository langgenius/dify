'use client'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQuery } from '@tanstack/react-query'
import { memo, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AnnotationFull from '@/app/components/billing/annotation-full'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { toast } from '@/app/notifications'
import { consoleClient, consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import CSVDownloader from './csv-downloader'
import CSVUploader from './csv-uploader'
import { ProcessStatus } from './types'

export type IBatchModalProps = {
  appId: string
  isShow: boolean
  onCancel: () => void
  onAdded: () => void
}

type BatchModalContentProps = {
  importStatus?: string
  onCancel: () => void
  onRunBatch: (csv: File) => void
}

const BatchModalContent = ({ importStatus, onCancel, onRunBatch }: BatchModalContentProps) => {
  const { t } = useTranslation(['appAnnotation', 'common'])
  const { data: annotationQuota } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (data) => getCountQuota(data.annotation_quota_limit),
    }),
  )
  const isAnnotationQuotaUnavailable = annotationQuota === undefined
  const isAnnotationFull = annotationQuota !== undefined && isQuotaReached(annotationQuota)
  const [currentCSV, setCurrentCSV] = useState<File>()
  const handleFile = (file?: File) => setCurrentCSV(file)

  const handleSend = () => {
    if (!currentCSV) return
    onRunBatch(currentCSV)
  }

  return (
    <DialogContent className="w-130">
      <DialogHeader>
        <DialogTitle>{t(($) => $['batchModal.title'], { ns: 'appAnnotation' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        <CSVUploader file={currentCSV} updateFile={handleFile} />
        <CSVDownloader />

        {isAnnotationFull && (
          <div className="mt-4">
            <AnnotationFull />
          </div>
        )}
      </DialogBody>
      <DialogFooter>
        <Button className="system-sm-medium text-text-tertiary" onClick={onCancel}>
          {t(($) => $['batchModal.cancel'], { ns: 'appAnnotation' })}
        </Button>
        <Button
          variant="primary"
          onClick={handleSend}
          disabled={isAnnotationQuotaUnavailable || isAnnotationFull || !currentCSV}
          loading={
            importStatus === ProcessStatus.PROCESSING || importStatus === ProcessStatus.WAITING
          }
        >
          {t(($) => $['batchModal.run'], { ns: 'appAnnotation' })}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

const BatchModal = ({ appId, isShow, onCancel, onAdded }: IBatchModalProps) => {
  const { t } = useTranslation(['appAnnotation', 'common'])
  const [importStatus, setImportStatus] = useState<string>()
  const pollTimeout = useTimeout()
  const isMountedRef = useRef(true)
  const isShowRef = useRef(isShow)

  useEffect(() => {
    isShowRef.current = isShow
  }, [isShow])

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  const checkProcess = async (jobID: string) => {
    try {
      const res = await consoleClient.apps.byAppId.annotations.batchImportStatus.byJobId.get({
        params: { app_id: appId, job_id: jobID },
      })
      if (!isMountedRef.current) return
      setImportStatus(res.job_status)
      if (res.job_status === ProcessStatus.WAITING || res.job_status === ProcessStatus.PROCESSING) {
        pollTimeout.start(2500, () => {
          void checkProcess(res.job_id)
        })
      }
      if (res.job_status === ProcessStatus.ERROR)
        toast.error(`${t(($) => $['batchModal.runError'], { ns: 'appAnnotation' })}`)
      if (res.job_status === ProcessStatus.COMPLETED) {
        toast.success(`${t(($) => $['batchModal.completed'], { ns: 'appAnnotation' })}`)
        onAdded()
        if (isShowRef.current) onCancel()
      }
    } catch (e: any) {
      if (!isMountedRef.current) return
      setImportStatus(ProcessStatus.ERROR)
      const reason = getErrorMessage(e)
      toast.error(
        `${t(($) => $['batchModal.runError'], { ns: 'appAnnotation' })}${reason ? `: ${reason}` : ''}`,
      )
    }
  }

  const runBatch = async (csv: File) => {
    try {
      const res = await consoleClient.apps.byAppId.annotations.batchImport.post({
        params: { app_id: appId },
        body: { file: csv },
      })
      if (!isMountedRef.current) return
      // A rejected CSV or quota check returns `error_msg` without a job to poll.
      if (!res.job_id) {
        setImportStatus(ProcessStatus.ERROR)
        toast.error(
          `${t(($) => $['batchModal.runError'], { ns: 'appAnnotation' })}${res.error_msg ? `: ${res.error_msg}` : ''}`,
        )
        return
      }
      setImportStatus(res.job_status ?? undefined)
      void checkProcess(res.job_id)
    } catch (e: any) {
      if (!isMountedRef.current) return
      setImportStatus(ProcessStatus.ERROR)
      const reason = getErrorMessage(e)
      toast.error(
        `${t(($) => $['batchModal.runError'], { ns: 'appAnnotation' })}${reason ? `: ${reason}` : ''}`,
      )
    }
  }

  return (
    <Dialog
      open={isShow}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onCancel()
      }}
    >
      {isShow ? (
        <BatchModalContent
          importStatus={importStatus}
          onCancel={onCancel}
          onRunBatch={(csv) => {
            void runBatch(csv)
          }}
        />
      ) : null}
    </Dialog>
  )
}
export default memo(BatchModal)
