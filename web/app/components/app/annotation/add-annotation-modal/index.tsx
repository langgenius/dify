'use client'

import type { CreateAnnotationPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { SheetActions } from '@langgenius/dify-ui/sheet'
import type { RefObject } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '@langgenius/dify-ui/sheet'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AnnotationFull from '@/app/components/billing/annotation-full'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import robotAvatar from '../assets/robot-avatar.svg'

type AddAnnotationDialogProps = {
  appId: string
  onAdded: () => void
}

type AddAnnotationSheetContentProps = {
  questionRef: RefObject<HTMLTextAreaElement | null>
  isPending: boolean
  error: unknown
  onSave: (body: CreateAnnotationPayload, onSuccess: () => void) => void
  onClose: () => void
}

function AddAnnotationSheetContent({
  questionRef,
  isPending,
  error,
  onSave,
  onClose,
}: AddAnnotationSheetContentProps) {
  const { t } = useTranslation(['appAnnotation', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const quota = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (data) => getCountQuota(data.annotation_quota_limit),
    }),
  )
  const quotaUnavailable = quota.data === undefined
  const quotaFull = quota.data !== undefined && isQuotaReached(quota.data)
  const formId = useId()
  const formRef = useRef<HTMLFormElement>(null)
  const [createNext, setCreateNext] = useState(false)

  return (
    <>
      <SheetHeader>
        <SheetTitle>{t(($) => $['addModal.title'], { ns: 'appAnnotation' })}</SheetTitle>
        <SheetHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={isPending}
        />
      </SheetHeader>
      <Form<CreateAnnotationPayload>
        id={formId}
        ref={formRef}
        className="contents"
        onFormSubmit={(values) => {
          if (isPending || quotaUnavailable || quotaFull) return
          onSave(values, () => {
            if (createNext) {
              formRef.current?.reset()
              questionRef.current?.focus()
            } else {
              onClose()
            }
          })
        }}
      >
        <SheetBody className="space-y-6">
          <Field name="question">
            <FieldLabel className="flex items-center gap-2">
              <span aria-hidden className="i-custom-public-avatar-user size-6 shrink-0" />
              {t(($) => $['addModal.queryName'], { ns: 'appAnnotation' })}
            </FieldLabel>
            <Textarea
              ref={questionRef}
              defaultValue=""
              required
              readOnly={isPending}
              placeholder={t(($) => $['addModal.queryPlaceholder'], { ns: 'appAnnotation' })}
            />
            <FieldError match="valueMissing">
              {t(($) => $['errorMessage.queryRequired'], { ns: 'appAnnotation' })}
            </FieldError>
          </Field>
          <Field name="answer">
            <FieldLabel className="flex items-center gap-2">
              <img aria-hidden src={robotAvatar.src} alt="" width={24} height={24} />
              {t(($) => $['addModal.answerName'], { ns: 'appAnnotation' })}
            </FieldLabel>
            <Textarea
              defaultValue=""
              required
              readOnly={isPending}
              placeholder={t(($) => $['addModal.answerPlaceholder'], { ns: 'appAnnotation' })}
            />
            <FieldError match="valueMissing">
              {t(($) => $['errorMessage.answerRequired'], { ns: 'appAnnotation' })}
            </FieldError>
          </Field>
          {error != null && (
            <p role="alert" className="system-sm-regular text-text-destructive">
              {describeRequestError(
                error,
                t(($) => $['api.actionFailed'], { ns: 'common' }),
              )}
            </p>
          )}
          {quotaFull && <AnnotationFull />}
          {quotaUnavailable && quota.isError && (
            <div role="alert" className="space-y-2">
              <p className="system-sm-regular text-text-destructive">
                {t(($) => $['api.actionFailed'], { ns: 'common' })}
              </p>
              <Button loading={quota.isFetching} onClick={() => quota.refetch()}>
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          )}
        </SheetBody>
      </Form>
      <SheetFooter>
        <Field className="me-auto" disabled={isPending}>
          <FieldLabel className="flex items-center gap-2">
            <Checkbox checked={createNext} onCheckedChange={setCreateNext} />
            {t(($) => $['addModal.createNext'], { ns: 'appAnnotation' })}
          </FieldLabel>
        </Field>
        <SheetClose disabled={isPending} render={<Button />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </SheetClose>
        <Button
          type="submit"
          form={formId}
          variant="primary"
          loading={isPending}
          disabled={quotaUnavailable || quotaFull}
        >
          {t(($) => $['operation.add'], { ns: 'common' })}
        </Button>
      </SheetFooter>
    </>
  )
}

export default function AddAnnotationDialog({ appId, onAdded }: AddAnnotationDialogProps) {
  const { t } = useTranslation(['appAnnotation'])
  const actionsRef = useRef<SheetActions>(null)
  const questionRef = useRef<HTMLTextAreaElement>(null)
  const creation = useMutation(
    consoleQuery.apps.byAppId.annotations.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: onAdded,
    }),
  )

  return (
    <Sheet
      actionsRef={actionsRef}
      disablePointerDismissal
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && creation.isPending && details.reason !== 'imperative-action') {
          details.cancel()
        }
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) creation.reset()
      }}
    >
      <SheetTrigger render={<Button variant="primary" />}>
        <span aria-hidden className="i-ri-add-line size-4" />
        {t(($) => $['table.header.addAnnotation'], { ns: 'appAnnotation' })}
      </SheetTrigger>
      <SheetContent initialFocus={questionRef}>
        <AddAnnotationSheetContent
          questionRef={questionRef}
          isPending={creation.isPending}
          error={creation.error}
          onSave={(body, onSuccess) => {
            creation.mutate({ params: { app_id: appId }, body }, { onSuccess })
          }}
          onClose={() => actionsRef.current?.close()}
        />
      </SheetContent>
    </Sheet>
  )
}
