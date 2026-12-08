import type { Ref } from 'react'
import type {
  Credential,
  CustomConfigurationModelFixedFields,
  CustomModel,
  ModelProvider,
} from '../declarations'
import type { FormSchema, SchemaFormValues } from '@/app/components/base/schema-form/types'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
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
import { Form } from '@langgenius/dify-ui/form'
import { ORPCError } from '@orpc/client'
import { memo, useCallback, useId, useImperativeHandle, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { TextLink } from '@/app/components/base/text-link'
import { useAuth } from '@/app/components/header/account-setting/model-provider-page/model-auth/hooks/use-auth'
import { useCredentialData } from '@/app/components/header/account-setting/model-provider-page/model-auth/hooks/use-credential-data'
import ModelIcon from '@/app/components/header/account-setting/model-provider-page/model-icon'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { isAbortError } from '@/utils/is-abort-error'
import { ConfigurationMethodEnum, FormTypeEnum, ModelModalModeEnum } from '../declarations'
import { useLanguage } from '../hooks'
import CredentialSelector from '../model-auth/credential-selector'
import { useModelFormSchemas } from '../model-auth/hooks/use-model-form-schemas'
import { modelTypeFormat } from '../utils'

const ModelCredentialForm = ({
  formId,
  formSchemas,
  defaultValues,
  disabled,
  onSubmit,
}: {
  formId: string
  formSchemas: FormSchema[]
  defaultValues: SchemaFormValues
  disabled?: boolean
  onSubmit: (values: SchemaFormValues) => void
}) => {
  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(
    formSchemas,
    defaultValues,
  )

  return (
    <Form
      id={formId}
      className="space-y-4"
      onFormSubmit={() => {
        onSubmit(getSubmitValues({ maskPristineSecrets: true }))
      }}
    >
      <SchemaFormFields
        schemas={formSchemas}
        values={values}
        onValueChange={handleValueChange}
        disabled={disabled}
        labelClassName="h-6 mb-1"
        inputClassName="justify-start"
      />
    </Form>
  )
}

type ModelModalProps = {
  provider: ModelProvider
  configurateMethod: ConfigurationMethodEnum
  currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
  ref?: Ref<{ isPending: () => boolean }>
  onSuccess: (savedValues?: Record<string, unknown>) => void
  model?: CustomModel
  credential?: Credential
  isModelCredential?: boolean
  mode?: ModelModalModeEnum
}

const ModelModal = ({
  provider,
  configurateMethod,
  currentCustomConfigurationModelFixedFields,
  ref,
  onSuccess,
  model,
  credential,
  isModelCredential,
  mode = ModelModalModeEnum.configProviderCredential,
}: ModelModalProps) => {
  const renderI18nObject = useRenderI18nObject()
  const providerFormSchemaPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel
  const { isLoading, credentialData } = useCredentialData(
    provider,
    providerFormSchemaPredefined,
    isModelCredential,
    credential,
    model,
  )
  const {
    handleSaveCredential,
    handleConfirmDelete,
    deleteCredentialId,
    closeConfirmDelete,
    openConfirmDelete,
    doingAction,
    doingActionRef,
    handleActiveCredential,
  } = useAuth(provider, configurateMethod, currentCustomConfigurationModelFixedFields, {
    isModelCredential,
    mode,
  })
  const { credentials: formSchemasValue, available_credentials } = credentialData as any

  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const { t } = useTranslation(['common', 'modelProvider'])
  const language = useLanguage()
  const { formSchemas, formValues, modelNameAndTypeFormSchemas } = useModelFormSchemas(
    provider,
    providerFormSchemaPredefined,
    formSchemasValue,
    credential,
    model,
  )
  const [selectedCredential, setSelectedCredential] = useState<
    (Credential & { addNewCredential?: boolean }) | undefined
  >()
  const isEditMode =
    !!credential &&
    !!Object.keys(formSchemasValue || {}).filter((key) => {
      return key !== '__model_name' && key !== '__model_type' && !!formValues[key]
    }).length &&
    canManageCredential

  const formId = useId()
  useImperativeHandle(ref, () => ({ isPending: () => doingActionRef.current }), [doingActionRef])

  const finish = useCallback(
    async (request: Promise<void>, values?: Record<string, unknown>) => {
      try {
        await request
      } catch (error) {
        // The mutation cache reports failed requests; only a request that never got a response
        // is reported here.
        if (isAbortError(error) || error instanceof ORPCError) return
        toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
        return
      }
      onSuccess(values)
    },
    [onSuccess, t],
  )

  const handleActivateSelectedCredential = useCallback(() => {
    if (doingActionRef.current) return
    if (
      mode === ModelModalModeEnum.addCustomModelToModelList &&
      selectedCredential &&
      !selectedCredential?.addNewCredential
    ) {
      if (!canUseCredential) return

      void finish(handleActiveCredential(selectedCredential, model))
    }
  }, [
    mode,
    selectedCredential,
    model,
    canUseCredential,
    finish,
    doingActionRef,
    handleActiveCredential,
  ])

  const handleSaveCredentialForm = useCallback(
    (values: SchemaFormValues) => {
      if (doingActionRef.current) return
      const canSubmitCredentialForm = credential ? canManageCredential : canCreateCredential
      if (!canSubmitCredentialForm) return

      let modelNameAndTypeValues = values
      if (
        mode === ModelModalModeEnum.configModelCredential ||
        (mode === ModelModalModeEnum.addCustomModelToModelList &&
          selectedCredential?.addNewCredential)
      ) {
        const modelContext =
          model ??
          (currentCustomConfigurationModelFixedFields
            ? {
                model: currentCustomConfigurationModelFixedFields.__model_name,
                model_type: currentCustomConfigurationModelFixedFields.__model_type,
              }
            : undefined)
        if (!modelContext) return

        modelNameAndTypeValues = {
          __model_name: modelContext.model,
          __model_type: modelContext.model_type,
        }
      }
      const { __model_name, __model_type } = modelNameAndTypeValues
      const { __authorization_name__, ...rest } = values
      const shouldSaveModelCredential =
        mode === ModelModalModeEnum.configCustomModel ||
        mode === ModelModalModeEnum.configModelCredential ||
        (mode === ModelModalModeEnum.addCustomModelToModelList &&
          selectedCredential?.addNewCredential)
      if (shouldSaveModelCredential && (!__model_name || !__model_type)) return

      void finish(
        handleSaveCredential({
          credential_id: credential?.credential_id,
          credentials: rest,
          name: typeof __authorization_name__ === 'string' ? __authorization_name__ : undefined,
          ...(shouldSaveModelCredential
            ? { model: String(__model_name), model_type: String(__model_type) }
            : {}),
        }),
        values,
      )
    },
    [
      mode,
      selectedCredential,
      model,
      currentCustomConfigurationModelFixedFields,
      canCreateCredential,
      canManageCredential,
      finish,
      doingActionRef,
      handleSaveCredential,
      credential,
    ],
  )

  const modalTitle = useMemo(() => {
    let label: string = t(($) => $['modelProvider.auth.apiKeyModal.title'], { ns: 'modelProvider' })

    if (
      mode === ModelModalModeEnum.configCustomModel ||
      mode === ModelModalModeEnum.addCustomModelToModelList
    )
      label = t(($) => $['modelProvider.auth.addModel'], { ns: 'modelProvider' })
    if (mode === ModelModalModeEnum.configModelCredential) {
      if (credential)
        label = t(($) => $['modelProvider.auth.editModelCredential'], { ns: 'modelProvider' })
      else label = t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })
    }

    return <DialogTitle>{label}</DialogTitle>
  }, [t, mode, credential])

  const modalDesc = useMemo(() => {
    if (providerFormSchemaPredefined) {
      return (
        <DialogDescription>
          {t(($) => $['modelProvider.auth.apiKeyModal.desc'], { ns: 'modelProvider' })}
        </DialogDescription>
      )
    }

    return null
  }, [providerFormSchemaPredefined, t])

  const modalModel = useMemo(() => {
    if (mode === ModelModalModeEnum.configCustomModel) {
      return (
        <div className="mt-2 flex items-center">
          <ModelIcon size={16} className="me-2" provider={provider} />
          <div className="me-1 system-md-regular text-text-secondary">
            {renderI18nObject(provider.label)}
          </div>
        </div>
      )
    }
    if (
      model &&
      (mode === ModelModalModeEnum.configModelCredential ||
        mode === ModelModalModeEnum.addCustomModelToModelList)
    ) {
      return (
        <div className="mt-2 flex items-center">
          <ModelIcon size={16} className="me-2" provider={provider} modelName={model.model} />
          <div className="me-1 system-md-regular text-text-secondary">{model.model}</div>
          <Badge>{modelTypeFormat(model.model_type)}</Badge>
        </div>
      )
    }

    return null
  }, [model, provider, mode, renderI18nObject])

  const showCredentialForm = useMemo(() => {
    if (mode !== ModelModalModeEnum.addCustomModelToModelList) return true
    return selectedCredential?.addNewCredential
  }, [mode, selectedCredential])
  const saveButtonText = useMemo(() => {
    if (
      mode === ModelModalModeEnum.addCustomModelToModelList ||
      mode === ModelModalModeEnum.configCustomModel
    )
      return t(($) => $['operation.add'], { ns: 'common' })
    return t(($) => $['operation.save'], { ns: 'common' })
  }, [mode, t])
  const canSaveCredentialChange =
    mode === ModelModalModeEnum.addCustomModelToModelList &&
    selectedCredential &&
    !selectedCredential.addNewCredential
      ? canUseCredential
      : credential
        ? canManageCredential
        : canCreateCredential

  const fields =
    mode === ModelModalModeEnum.configCustomModel
      ? [...modelNameAndTypeFormSchemas, ...formSchemas]
      : formSchemas
  const notAllowCustomCredential = provider.allow_custom_token === false
  const isOfficialOpenAIProvider =
    provider.provider === ModelProviderQuotaGetPaid.OPENAI || provider.provider === 'openai'

  return (
    <>
      <DialogHeader>
        {modalTitle}
        {modalDesc}
        {modalModel}
        <DialogHeaderCloseButton
          disabled={doingAction}
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        />
      </DialogHeader>
      <DialogBody>
        {mode === ModelModalModeEnum.addCustomModelToModelList && (
          <CredentialSelector
            credentials={available_credentials || []}
            onSelect={setSelectedCredential}
            selectedCredential={selectedCredential}
            disabled={isLoading || doingAction}
            notAllowAddNewCredential={notAllowCustomCredential || !canCreateCredential}
          />
        )}
        {mode === ModelModalModeEnum.addCustomModelToModelList && showCredentialForm && (
          <div className="mt-6 mb-3 flex items-center system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['modelProvider.auth.modelCredential'], { ns: 'modelProvider' })}
            <div className="ms-2 h-px grow bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent rtl:bg-linear-to-l" />
          </div>
        )}
        {isLoading && (
          <div className="mt-3 flex items-center justify-center">
            <LoadingPlaceholder />
          </div>
        )}
        {!isLoading && showCredentialForm && (
          <ModelCredentialForm
            formId={formId}
            disabled={doingAction}
            onSubmit={handleSaveCredentialForm}
            formSchemas={
              fields.map((formSchema) => {
                return {
                  ...formSchema,
                  name: formSchema.variable,
                  showRadioUI: formSchema.type === FormTypeEnum.radio,
                  ...(isOfficialOpenAIProvider && formSchema.variable === 'api_protocol'
                    ? {
                        description: t(($) => $['modelProvider.auth.openAIResponsesAPITip'], {
                          ns: 'modelProvider',
                        }),
                      }
                    : {}),
                }
              }) as FormSchema[]
            }
            defaultValues={formValues}
          />
        )}
      </DialogBody>
      <DialogFooter>
        {provider.help && (provider.help.title || provider.help.url) && (
          <TextLink
            href={provider.help?.url[language] || provider.help?.url.en_US}
            target="_blank"
            className="me-auto inline-block align-middle system-xs-regular"
            onClick={(e) => !provider.help?.url && e.preventDefault()}
          >
            {provider.help.title?.[language] ||
              provider.help.url[language] ||
              provider.help.title?.en_US ||
              provider.help.url.en_US}
          </TextLink>
        )}
        {isEditMode && (
          <Button
            variant="primary"
            tone="destructive"
            disabled={doingAction}
            onClick={() => openConfirmDelete(credential, model)}
          >
            {t(($) => $['operation.remove'], { ns: 'common' })}
          </Button>
        )}
        <DialogClose render={<Button disabled={doingAction} />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          variant="primary"
          type={showCredentialForm ? 'submit' : 'button'}
          form={showCredentialForm ? formId : undefined}
          onClick={showCredentialForm ? undefined : handleActivateSelectedCredential}
          disabled={isLoading || doingAction || !canSaveCredentialChange}
        >
          {saveButtonText}
        </Button>
      </DialogFooter>
      {(mode === ModelModalModeEnum.configCustomModel ||
        mode === ModelModalModeEnum.configProviderCredential) && (
        <EncryptedBottom
          front={t(($) => $['modelProvider.encrypted.front'], { ns: 'modelProvider' })}
          back={t(($) => $['modelProvider.encrypted.back'], { ns: 'modelProvider' })}
        />
      )}

      <AlertDialog
        open={!!deleteCredentialId}
        onOpenChange={(open, details) => {
          if (open) return
          if (doingAction) details.cancel()
          else closeConfirmDelete()
        }}
      >
        <AlertDialogContent backdropProps={{ forceRender: true }}>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
            </AlertDialogTitle>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={doingAction}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              disabled={doingAction}
              onClick={() => {
                if (!doingActionRef.current) void finish(handleConfirmDelete())
              }}
            >
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

export default memo(ModelModal)
