import type { ComponentProps } from 'react'
import type { CredentialForm } from './lazy-form'
import {
  DialogBody,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'

type CredentialFormProps = ComponentProps<typeof CredentialForm>

export function CredentialDialogTitle({
  mode = ModelModalModeEnum.configProviderCredential,
  credential,
}: Pick<CredentialFormProps, 'mode' | 'credential'>) {
  const { t } = useTranslation(['modelProvider'])

  if (
    mode === ModelModalModeEnum.configCustomModel ||
    mode === ModelModalModeEnum.addCustomModelToModelList
  )
    return (
      <DialogTitle>
        {t(($) => $['modelProvider.auth.addModel'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  if (mode === ModelModalModeEnum.configModelCredential)
    return (
      <DialogTitle>
        {credential
          ? t(($) => $['modelProvider.auth.editModelCredential'], { ns: 'modelProvider' })
          : t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  return (
    <DialogTitle>
      {t(($) => $['modelProvider.auth.apiKeyModal.title'], { ns: 'modelProvider' })}
    </DialogTitle>
  )
}

export function CredentialDialogLoading({
  provider,
  configurateMethod,
  mode = ModelModalModeEnum.configProviderCredential,
  credential,
}: Pick<CredentialFormProps, 'provider' | 'configurateMethod' | 'mode' | 'credential'>) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const isPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel
  const schema = isPredefined
    ? provider.provider_credential_schema
    : provider.model_credential_schema
  // The credential name comes before the provider's own fields, and a new custom model adds its
  // name and type.
  const fieldCount =
    mode === ModelModalModeEnum.addCustomModelToModelList
      ? 1
      : (schema?.credential_form_schemas?.filter(({ show_on }) => !show_on?.length).length ?? 0) +
        (mode === ModelModalModeEnum.configCustomModel ? 3 : 1)

  return (
    <>
      <DialogHeader>
        <CredentialDialogTitle mode={mode} credential={credential} />
        {isPredefined && (
          <DialogDescription>
            {t(($) => $['modelProvider.auth.apiKeyModal.desc'], { ns: 'modelProvider' })}
          </DialogDescription>
        )}
        {mode !== ModelModalModeEnum.configProviderCredential && (
          <SkeletonRectangle className="mt-2 mb-0 h-5 w-32" />
        )}
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        <div
          role="status"
          aria-label={t(($) => $.loading, { ns: 'common' })}
          className="flex flex-col gap-4"
        >
          {Array.from({ length: fieldCount }, (_, index) => (
            <div key={index} className="flex flex-col gap-1">
              <div className="flex h-6 items-center">
                <SkeletonRectangle className="w-32" />
              </div>
              <SkeletonRectangle className="my-0 h-8 rounded-lg" />
            </div>
          ))}
        </div>
      </DialogBody>
      <DialogFooter>
        <SkeletonRectangle className="my-0 h-8 w-16 rounded-lg" />
        <SkeletonRectangle className="my-0 h-8 w-16 rounded-lg" />
      </DialogFooter>
      {(mode === ModelModalModeEnum.configCustomModel ||
        mode === ModelModalModeEnum.configProviderCredential) && (
        <EncryptedBottom
          front={t(($) => $['modelProvider.encrypted.front'], { ns: 'modelProvider' })}
          back={t(($) => $['modelProvider.encrypted.back'], { ns: 'modelProvider' })}
        />
      )}
    </>
  )
}
