import type {
  Credential,
  CustomConfigurationModelFixedFields,
  CustomModel,
  ModelProvider,
} from '../declarations'
import type { FormRefObject, FormSchema } from '@/app/components/base/form/types'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { ORPCError } from '@orpc/client'
import { memo, useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AuthForm from '@/app/components/base/form/form-scenarios/auth'
import { TextLink } from '@/app/components/base/text-link'
import { useAuthService } from '@/app/components/header/account-setting/model-provider-page/model-auth/hooks/use-auth-service'
import { useCredentialData } from '@/app/components/header/account-setting/model-provider-page/model-auth/hooks/use-credential-data'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { isAbortError } from '@/utils/is-abort-error'
import { ConfigurationMethodEnum, FormTypeEnum, ModelModalModeEnum } from '../declarations'
import { useLanguage, useRefreshModel } from '../hooks'
import CredentialSelector from '../model-auth/credential-selector'
import { useModelFormSchemas } from '../model-auth/hooks/use-model-form-schemas'
import { CredentialFieldsSkeleton, CredentialFormSkeleton } from './loading'

type ProviderCredentialOperationPayload = {
  credential_id: string
}

type ModelCredentialOperationPayload = {
  credential_id: string
  model: string
  model_type: CustomModel['model_type']
}

type SaveCredentialPayload = {
  credential_id?: string
  credentials: Record<string, unknown>
  name?: string
  model?: string
  model_type?: CustomModel['model_type']
}

type ModelModalProps = {
  provider: ModelProvider
  configurateMethod: ConfigurationMethodEnum
  currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
  onSuccess?: (savedValues?: Record<string, unknown>) => void
  onRunAction?: (run: () => Promise<void>) => void
  isPending?: boolean
  model?: CustomModel
  credential?: Credential
  isModelCredential?: boolean
  mode?: ModelModalModeEnum
}

const ModelModal = ({
  provider,
  configurateMethod,
  currentCustomConfigurationModelFixedFields,
  onSuccess,
  onRunAction,
  isPending = false,
  model,
  credential,
  isModelCredential,
  mode = ModelModalModeEnum.configProviderCredential,
}: ModelModalProps) => {
  const providerFormSchemaPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel
  const { isLoading, credentialData } = useCredentialData(
    provider,
    providerFormSchemaPredefined,
    isModelCredential,
    credential,
    model,
  )
  const {
    getDeleteCredentialService,
    getActiveCredentialService,
    getEditCredentialService,
    getAddCredentialService,
  } = useAuthService(provider.provider)
  const { handleRefreshModel } = useRefreshModel()
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const { credentials: formSchemasValue, available_credentials } = credentialData as {
    credentials?: Record<string, unknown>
    available_credentials?: Credential[]
  }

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
  const credentialFormRef = useRef<FormRefObject>(null)
  const isEditMode =
    !!credential &&
    !!Object.keys(formSchemasValue || {}).filter((key) => {
      return key !== '__model_name' && key !== '__model_type' && !!formValues[key]
    }).length &&
    canManageCredential

  const formId = useId()

  const resolveModelContext = useCallback(
    (targetModel?: CustomModel | null): CustomModel | undefined => {
      if (targetModel) return targetModel
      if (!currentCustomConfigurationModelFixedFields) return undefined
      return {
        model: currentCustomConfigurationModelFixedFields.__model_name,
        model_type: currentCustomConfigurationModelFixedFields.__model_type,
      }
    },
    [currentCustomConfigurationModelFixedFields],
  )

  const runAction = useCallback(
    (action: () => Promise<void>, values?: Record<string, unknown>) => {
      const run = async () => {
        try {
          await action()
        } catch (error) {
          // The mutation cache reports failed requests; only a request that never got a response
          // is reported here.
          if (!isAbortError(error) && !(error instanceof ORPCError))
            toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
          throw error
        }
        onSuccess?.(values)
      }

      if (onRunAction) onRunAction(run)
      else void run().catch(() => {})
    },
    [onRunAction, onSuccess, t],
  )

  const handleActiveCredential = useCallback(
    async (targetCredential: Credential, targetModel?: CustomModel) => {
      const modelContext = targetModel ?? (isModelCredential ? resolveModelContext() : undefined)
      if (modelContext) {
        const activeModelCredential = getActiveCredentialService(true) as (
          payload: ModelCredentialOperationPayload,
        ) => Promise<unknown>
        await activeModelCredential({
          credential_id: targetCredential.credential_id,
          model: modelContext.model,
          model_type: modelContext.model_type,
        })
      } else {
        const activeProviderCredential = getActiveCredentialService(false) as (
          payload: ProviderCredentialOperationPayload,
        ) => Promise<unknown>
        await activeProviderCredential({
          credential_id: targetCredential.credential_id,
        })
      }
      toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
      handleRefreshModel(provider, undefined, true)
    },
    [
      getActiveCredentialService,
      handleRefreshModel,
      isModelCredential,
      provider,
      resolveModelContext,
      t,
    ],
  )

  const handleSaveCredential = useCallback(
    async (payload: SaveCredentialPayload) => {
      const saveCredential = (
        payload.credential_id
          ? getEditCredentialService(!!isModelCredential)
          : getAddCredentialService(!!isModelCredential)
      ) as (body: SaveCredentialPayload) => Promise<{ result?: string }>
      const res = await saveCredential(payload)
      if (res.result === 'success') {
        toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
        handleRefreshModel(provider, undefined, !payload.credential_id)
      }
    },
    [
      getAddCredentialService,
      getEditCredentialService,
      handleRefreshModel,
      isModelCredential,
      provider,
      t,
    ],
  )

  const handleConfirmDelete = useCallback(() => {
    if (isPending) return
    if (!credential?.credential_id) {
      setConfirmDeleteOpen(false)
      return
    }
    const modelContext = isModelCredential ? resolveModelContext(model) : undefined
    if (isModelCredential && !modelContext) return

    runAction(async () => {
      if (modelContext) {
        const deleteModelCredential = getDeleteCredentialService(true) as (
          payload: ModelCredentialOperationPayload,
        ) => Promise<unknown>
        await deleteModelCredential({
          credential_id: credential.credential_id,
          model: modelContext.model,
          model_type: modelContext.model_type,
        })
      } else {
        const deleteProviderCredential = getDeleteCredentialService(false) as (
          payload: ProviderCredentialOperationPayload,
        ) => Promise<unknown>
        await deleteProviderCredential({
          credential_id: credential.credential_id,
        })
      }
      handleRefreshModel(provider, undefined, true)
      setConfirmDeleteOpen(false)
    })
  }, [
    credential,
    getDeleteCredentialService,
    handleRefreshModel,
    isModelCredential,
    isPending,
    model,
    provider,
    resolveModelContext,
    runAction,
  ])

  const handleSave = useCallback(() => {
    if (isPending) return
    if (
      mode === ModelModalModeEnum.addCustomModelToModelList &&
      selectedCredential &&
      !selectedCredential?.addNewCredential
    ) {
      if (!canUseCredential) return

      runAction(() => handleActiveCredential(selectedCredential, model))
      return
    }

    const canSubmitCredentialForm = credential ? canManageCredential : canCreateCredential
    if (!canSubmitCredentialForm) return

    const { isCheckValidated, values } = credentialFormRef.current?.getFormValues({
      needCheckValidatedValues: true,
      needTransformWhenSecretFieldIsPristine: true,
    }) || { isCheckValidated: false, values: {} }
    if (!isCheckValidated) return

    let modelNameAndTypeValues = values
    if (
      mode === ModelModalModeEnum.configModelCredential ||
      (mode === ModelModalModeEnum.addCustomModelToModelList &&
        selectedCredential?.addNewCredential)
    ) {
      const modelContext = resolveModelContext(model)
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

    const payload = {
      credential_id: credential?.credential_id,
      credentials: rest,
      name: __authorization_name__,
      ...(shouldSaveModelCredential ? { model: __model_name, model_type: __model_type } : {}),
    }

    runAction(() => handleSaveCredential(payload), values)
  }, [
    isPending,
    mode,
    selectedCredential,
    model,
    canUseCredential,
    canCreateCredential,
    canManageCredential,
    resolveModelContext,
    runAction,
    handleActiveCredential,
    handleSaveCredential,
    credential,
  ])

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
  const authFormSchemas = fields.map((formSchema) => ({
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
  })) as FormSchema[]

  return (
    <>
      <DialogBody>
        {mode === ModelModalModeEnum.addCustomModelToModelList &&
          (isLoading && !showCredentialForm ? (
            <CredentialFieldsSkeleton count={1} showLabels={false} />
          ) : (
            <CredentialSelector
              credentials={available_credentials || []}
              onSelect={setSelectedCredential}
              selectedCredential={selectedCredential}
              disabled={isLoading || isPending}
              notAllowAddNewCredential={notAllowCustomCredential || !canCreateCredential}
            />
          ))}
        {mode === ModelModalModeEnum.addCustomModelToModelList && showCredentialForm && (
          <div className="mt-6 mb-3 flex items-center system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['modelProvider.auth.modelCredential'], { ns: 'modelProvider' })}
            <div className="ms-2 h-px grow bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent rtl:bg-linear-to-l" />
          </div>
        )}
        {isLoading && showCredentialForm && (
          <CredentialFormSkeleton formSchemas={authFormSchemas} defaultValues={formValues} />
        )}
        {!isLoading && showCredentialForm && (
          <AuthForm
            disabled={isPending}
            id={formId}
            preventDefaultSubmit
            onSubmit={handleSave}
            formSchemas={authFormSchemas}
            defaultValues={formValues}
            inputClassName="justify-start"
            ref={credentialFormRef}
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
            disabled={isPending}
            onClick={() => setConfirmDeleteOpen(true)}
          >
            {t(($) => $['operation.remove'], { ns: 'common' })}
          </Button>
        )}
        <DialogClose render={<Button disabled={isPending} />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          variant="primary"
          type={showCredentialForm ? 'submit' : 'button'}
          form={showCredentialForm ? formId : undefined}
          onClick={showCredentialForm ? undefined : handleSave}
          disabled={isLoading || isPending || !canSaveCredentialChange}
        >
          {saveButtonText}
        </Button>
      </DialogFooter>

      <AlertDialog
        open={confirmDeleteOpen}
        onOpenChange={(open, details) => {
          if (open) return
          if (isPending) details.cancel()
          else setConfirmDeleteOpen(false)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
            </AlertDialogTitle>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={isPending}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton disabled={isPending} onClick={handleConfirmDelete}>
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

export default memo(ModelModal)
