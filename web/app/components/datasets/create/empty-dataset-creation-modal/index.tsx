'use client'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import s from './index.module.css'

type EmptyDatasetCreationContentProps = {
  onCreated: () => void
  onPendingChange: (pending: boolean) => void
}
const EmptyDatasetCreationContent = ({
  onCreated,
  onPendingChange,
}: EmptyDatasetCreationContentProps) => {
  const [inputValue, setInputValue] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const { t } = useTranslation(['common', 'datasetCreation'])
  const router = useRouter()
  const describeRequestError = useRequestErrorDescriber()
  const queryClient = useQueryClient()
  const invalidDatasetList = useCallback(() => {
    void invalidateQueryKeys(queryClient, [consoleQuery.datasets.get.key()])
  }, [queryClient])
  // The handler reports the failure itself.
  const { mutateAsync: createEmptyDataset } = useMutation(
    consoleQuery.datasets.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const submit = async () => {
    if (isSubmitting) return

    if (!inputValue) {
      toast.error(t(($) => $['stepOne.modal.nameNotEmpty'], { ns: 'datasetCreation' }))
      return
    }
    if (inputValue.length > 40) {
      toast.error(t(($) => $['stepOne.modal.nameLengthInvalid'], { ns: 'datasetCreation' }))
      return
    }
    onPendingChange(true)
    setIsSubmitting(true)
    try {
      const dataset = await createEmptyDataset({ body: { name: inputValue } })
      invalidDatasetList()
      trackEvent('create_empty_datasets', {
        name: inputValue,
        dataset_id: dataset.id,
      })
      onCreated()
      router.push(`/datasets/${dataset.id}/documents`)
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          t(($) => $['stepOne.modal.failed'], { ns: 'datasetCreation' }),
        ),
      )
    } finally {
      onPendingChange(false)
      setIsSubmitting(false)
    }
  }
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['stepOne.modal.title'], { ns: 'datasetCreation' })}</DialogTitle>
        <DialogDescription>
          {t(($) => $['stepOne.modal.tip'], { ns: 'datasetCreation' })}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <Form className="contents" onFormSubmit={() => void submit()}>
        <DialogBody>
          <Field name="datasetName">
            <FieldLabel className={s.label}>
              {t(($) => $['stepOne.modal.input'], { ns: 'datasetCreation' })}
            </FieldLabel>
            <Input
              value={inputValue}
              placeholder={t(($) => $['stepOne.modal.placeholder'], { ns: 'datasetCreation' })}
              onValueChange={setInputValue}
            />
          </Field>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button type="button" className="w-24" />}>
            {t(($) => $['stepOne.modal.cancelButton'], { ns: 'datasetCreation' })}
          </DialogClose>
          <Button type="submit" className="w-24" variant="primary" loading={isSubmitting}>
            {t(($) => $['stepOne.modal.confirmButton'], { ns: 'datasetCreation' })}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}
export default EmptyDatasetCreationContent
