import type {
  ApiBasedExtensionPayload,
  ApiBasedExtensionResponse,
} from '@dify/contracts/api/console/api-based-extension/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'

type ApiBasedExtensionDialogContentProps = {
  /** The extension being edited; omit it to add one. */
  apiBasedExtension?: ApiBasedExtensionResponse
  onSaved: () => void
}

export function ApiBasedExtensionDialogContent(props: ApiBasedExtensionDialogContentProps) {
  return (
    <DialogContent className="w-160">
      <ApiBasedExtensionForm key={props.apiBasedExtension?.id} {...props} />
    </DialogContent>
  )
}

function ApiBasedExtensionForm({
  apiBasedExtension: currentExtension,
  onSaved,
}: ApiBasedExtensionDialogContentProps) {
  const { t } = useTranslation(['common'])
  // A refetch replaces the open dialog's extension, but the fields keep what they started from.
  const [apiBasedExtension] = useState(currentExtension)
  const docLink = useDocLink()
  const createApiBasedExtensionMutation = useMutation(
    consoleQuery.apiBasedExtension.post.mutationOptions(),
  )
  const updateApiBasedExtensionMutation = useMutation(
    consoleQuery.apiBasedExtension.byId.post.mutationOptions(),
  )
  const isSaving =
    createApiBasedExtensionMutation.isPending || updateApiBasedExtensionMutation.isPending
  const nameLabel = t(($) => $['apiBasedExtension.modal.name.title'], { ns: 'common' })
  const apiEndpointLabel = t(($) => $['apiBasedExtension.modal.apiEndpoint.title'], {
    ns: 'common',
  })
  const apiKeyLabel = t(($) => $['apiBasedExtension.modal.apiKey.title'], { ns: 'common' })

  const handleSubmit = (formValues: ApiBasedExtensionPayload) => {
    const body: ApiBasedExtensionPayload = {
      name: formValues.name,
      api_endpoint: formValues.api_endpoint,
      api_key: formValues.api_key,
    }

    if (apiBasedExtension) {
      updateApiBasedExtensionMutation.mutate(
        {
          params: {
            id: apiBasedExtension.id,
          },
          body: {
            ...body,
            api_key: apiBasedExtension.api_key === body.api_key ? '[__HIDDEN__]' : body.api_key,
          },
        },
        {
          onSuccess: onSaved,
        },
      )
      return
    }

    createApiBasedExtensionMutation.mutate(
      {
        body,
      },
      {
        onSuccess: onSaved,
      },
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {apiBasedExtension
            ? t(($) => $['apiBasedExtension.modal.editTitle'], { ns: 'common' })
            : t(($) => $['apiBasedExtension.modal.title'], { ns: 'common' })}
        </DialogTitle>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={isSaving}
        />
      </DialogHeader>
      <Form<ApiBasedExtensionPayload> className="contents" onFormSubmit={handleSubmit}>
        <DialogBody className="grid gap-4">
          <Field name="name">
            <FieldLabel>{nameLabel}</FieldLabel>
            <Input
              required
              defaultValue={apiBasedExtension?.name || ''}
              placeholder={t(($) => $['apiBasedExtension.modal.name.placeholder'], {
                ns: 'common',
              })}
            />
            <FieldError match="valueMissing">
              {t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: nameLabel })}
            </FieldError>
          </Field>

          <Field name="api_endpoint">
            <FieldLabel>{apiEndpointLabel}</FieldLabel>
            <Input
              required
              defaultValue={apiBasedExtension?.api_endpoint || ''}
              placeholder={t(($) => $['apiBasedExtension.modal.apiEndpoint.placeholder'], {
                ns: 'common',
              })}
            />
            <FieldDescription>
              <TextLink
                href={docLink('/use-dify/workspace/api-extension/api-extension')}
                target="_blank"
                className="w-fit"
              >
                {t(($) => $['apiBasedExtension.link'], { ns: 'common' })}
              </TextLink>
            </FieldDescription>
            <FieldError match="valueMissing">
              {t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: apiEndpointLabel })}
            </FieldError>
          </Field>

          <Field
            name="api_key"
            validate={(value) => {
              if (typeof value === 'string' && value.length > 0 && value.length < 5)
                return t(($) => $['apiBasedExtension.modal.apiKey.lengthError'], { ns: 'common' })

              return null
            }}
          >
            <FieldLabel>{apiKeyLabel}</FieldLabel>
            <Input
              required
              autoComplete="off"
              defaultValue={apiBasedExtension?.api_key || ''}
              placeholder={t(($) => $['apiBasedExtension.modal.apiKey.placeholder'], {
                ns: 'common',
              })}
            />
            <FieldError match="valueMissing">
              {t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: apiKeyLabel })}
            </FieldError>
            <FieldError match="customError" />
          </Field>
        </DialogBody>
        <DialogFooter>
          <DialogClose disabled={isSaving} render={<Button type="button" />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </DialogClose>
          <Button type="submit" variant="primary" disabled={isSaving}>
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        </DialogFooter>
      </Form>
    </>
  )
}
