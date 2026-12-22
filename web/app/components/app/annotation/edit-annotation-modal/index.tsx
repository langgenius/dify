'use client'

import type { SheetActions } from '@langgenius/dify-ui/sheet'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
} from '@langgenius/dify-ui/sheet'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { AnnotationEditor } from './annotation-editor'
import { RemoveAnnotationDialog } from './remove-annotation-dialog'

export type EditAnnotationDialogProps = {
  appId: string
  annotationId: string
  question: string
  answer: string
  createdAt?: number
  onlyEditResponse?: boolean
  onEdited: (question: string, answer: string) => void
  onRemoved: () => void
}

export default function EditAnnotationDialog({
  appId,
  annotationId,
  question,
  answer,
  createdAt,
  onlyEditResponse,
  onEdited,
  onRemoved,
}: EditAnnotationDialogProps) {
  const { t } = useTranslation(['appAnnotation', 'appDebug', 'appLog', 'common'])
  const { formatTime } = useTimestamp()
  const actionsRef = useRef<SheetActions>(null)
  const removedRef = useRef(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const update = useMutation(
    consoleQuery.apps.byAppId.annotations.byAnnotationId.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  return (
    <Sheet
      actionsRef={actionsRef}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (open) removedRef.current = false
        if (!open && update.isPending && details.reason !== 'imperative-action') details.cancel()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) {
          update.reset()
          if (removedRef.current) onRemoved()
        }
      }}
    >
      <Tooltip>
        <SheetTrigger
          ref={triggerRef}
          render={
            <TooltipTrigger
              render={
                <IconButton aria-label={t(($) => $['feature.annotation.edit'], { ns: 'appDebug' })}>
                  <span aria-hidden className="i-ri-edit-line size-4" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>
          {t(($) => $['feature.annotation.edit'], { ns: 'appDebug' })}
        </TooltipContent>
      </Tooltip>
      <SheetContent
        finalFocus={() => {
          if (!removedRef.current) return true
          return (
            Array.from(
              triggerRef.current?.parentElement?.querySelectorAll<HTMLButtonElement>(
                'button:not([disabled])',
              ) ?? [],
            ).find((button) => button !== triggerRef.current) ?? true
          )
        }}
      >
        <SheetHeader>
          <SheetTitle>{t(($) => $['editModal.title'], { ns: 'appAnnotation' })}</SheetTitle>
          <SheetHeaderCloseButton
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            disabled={update.isPending}
          />
        </SheetHeader>
        <SheetBody>
          <AnnotationEditor
            question={question}
            answer={answer}
            onlyEditResponse={onlyEditResponse}
            isPending={update.isPending}
            error={update.error}
            onSave={(body, onSuccess) =>
              update.mutate(
                { params: { app_id: appId, annotation_id: annotationId }, body },
                {
                  onSuccess: () => {
                    onEdited(body.question, body.answer)
                    onSuccess()
                  },
                },
              )
            }
          />
        </SheetBody>
        <SheetFooter>
          <RemoveAnnotationDialog
            appId={appId}
            annotationId={annotationId}
            disabled={update.isPending}
            onRemoved={() => {
              removedRef.current = true
              actionsRef.current?.close()
            }}
          />
          {createdAt != null && (
            <span className="ms-auto system-xs-regular text-text-tertiary">
              {t(($) => $['editModal.createdAt'], { ns: 'appAnnotation' })}{' '}
              {formatTime(
                createdAt,
                t(($) => $.dateTimeFormat, { ns: 'appLog' }),
              )}
            </span>
          )}
        </SheetFooter>
      </SheetContent>
    </Sheet>
  )
}
