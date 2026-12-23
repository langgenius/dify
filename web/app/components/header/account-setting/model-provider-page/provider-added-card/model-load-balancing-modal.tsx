import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type {
  Credential,
  ModelCredential,
  ModelItem,
  ModelLoadBalancingConfig,
  ModelLoadBalancingConfigEntry,
  ModelProvider,
} from '../declarations'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { ORPCError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import SwitchCredentialInLoadBalancing from '@/app/components/header/account-setting/model-provider-page/model-auth/switch-credential-in-load-balancing'
import { toast } from '@/app/notifications'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../atoms'
import { ConfigurationMethodEnum, FormTypeEnum } from '../declarations'
import ModelIcon from '../model-icon'
import ModelName from '../model-name'
import { modelProviderWrite } from '../write-options'
import ModelLoadBalancingConfigs from './model-load-balancing-configs'

export type ModelLoadBalancingModalProps = {
  provider: ModelProvider
  configurateMethod: ConfigurationMethodEnum
  model: ModelItem
  credential?: Credential
  open?: boolean
  onClose?: () => void
  onSave?: (provider: string) => void
}
// model balancing config modal
const ModelLoadBalancingModal = ({
  provider,
  configurateMethod,
  model,
  credential,
  open = false,
  onClose,
  onSave,
}: ModelLoadBalancingModalProps) => {
  const { t } = useTranslation(['common', 'modelProvider', 'requestErrors'])
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const modelCredentialLabelId = useId()
  const revealProviderModels = useRevealProviderModels()
  const deleteActionsRef = useRef<AlertDialogActions>(null)
  const modelDeletion = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.delete.mutationOptions(
      modelProviderWrite,
    ),
  )
  const isDeletingModel = modelDeletion.isPending
  const [loading, setLoading] = useState(false)
  const [showPlanSaveError, setShowPlanSaveError] = useState(false)
  const [pendingDraftSyncs, setPendingDraftSyncs] = useState(0)
  const [removedCredentialIds, setRemovedCredentialIds] = useState<string[]>([])
  const providerFormSchemaPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel
  const configFrom = providerFormSchemaPredefined ? 'predefined-model' : 'custom-model'
  const { data: hasLoadBalancingEntitlement, refetch: refreshEntitlement } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.model_load_balancing_enabled,
    }),
  )
  const canEditLoadBalancing = hasLoadBalancingEntitlement === true && !showPlanSaveError
  const restrictStaleLoadBalancingControls =
    showPlanSaveError && hasLoadBalancingEntitlement !== false
  const { data, refetch } = useQuery({
    ...consoleQuery.workspaces.current.modelProviders.byProvider.models.credentials.get.queryOptions(
      {
        input: {
          params: { provider: provider.provider },
          query: {
            model: model.model,
            model_type: model.model_type,
            config_from: configFrom,
            credential_id: credential?.credential_id,
          },
        },
      },
    ),
  })
  const modelCredential = useMemo<ModelCredential | undefined>(
    () =>
      data && {
        ...data,
        available_credentials: data.available_credentials.filter(
          (credential) => !removedCredentialIds.includes(credential.credential_id),
        ),
        current_credential_id: data.current_credential_id ?? undefined,
        current_credential_name: data.current_credential_name ?? undefined,
        load_balancing: {
          enabled: data.load_balancing.enabled,
          configs: data.load_balancing.configs.map((config) => ({
            ...config,
            credential_id: config.credential_id ?? undefined,
            // Credential values are untyped JSON form values in the console API response.
            credentials: config.credentials as ModelLoadBalancingConfigEntry['credentials'],
          })),
        },
      },
    [data, removedCredentialIds],
  )
  const { load_balancing, current_credential_id, available_credentials, current_credential_name } =
    modelCredential ?? {}
  const originalConfig = load_balancing
  const [draftConfig, setDraftConfig] = useState<ModelLoadBalancingConfig>()
  const originalConfigMap = useMemo(() => {
    if (!originalConfig) return {}
    return originalConfig?.configs.reduce(
      (prev, config) => {
        if (config.id) prev[config.id] = config
        return prev
      },
      {} as Record<string, ModelLoadBalancingConfigEntry>,
    )
  }, [originalConfig])
  const draftIdentity = JSON.stringify([
    provider.provider,
    model.model,
    model.model_type,
    configFrom,
    credential?.credential_id,
    open,
  ])
  const previousDraftIdentity = useRef(draftIdentity)
  useEffect(() => {
    const changed = previousDraftIdentity.current !== draftIdentity
    previousDraftIdentity.current = draftIdentity
    if (changed) setShowPlanSaveError(false)
    // Credential edits refetch the server configuration, but must preserve local edits.
    setDraftConfig((previous) => (changed ? originalConfig : (previous ?? originalConfig)))
  }, [originalConfig, draftIdentity])
  const toggleModalBalancing = useCallback(
    (enabled: boolean) => {
      if (canEditLoadBalancing && draftConfig) {
        setDraftConfig({
          ...draftConfig,
          enabled,
        })
      }
    },
    [draftConfig, canEditLoadBalancing],
  )
  const extendedSecretFormSchemas = useMemo(() => {
    if (providerFormSchemaPredefined) {
      return (
        provider.provider_credential_schema?.credential_form_schemas?.filter(
          ({ type }) => type === FormTypeEnum.secretInput,
        ) ?? []
      )
    }
    return (
      provider.model_credential_schema?.credential_form_schemas?.filter(
        ({ type }) => type === FormTypeEnum.secretInput,
      ) ?? []
    )
  }, [
    provider.model_credential_schema?.credential_form_schemas,
    provider.provider_credential_schema?.credential_form_schemas,
    providerFormSchemaPredefined,
  ])
  const encodeConfigEntrySecretValues = useCallback(
    (entry: ModelLoadBalancingConfigEntry) => {
      const result = { ...entry, credentials: { ...entry.credentials } }
      extendedSecretFormSchemas.forEach(({ variable }) => {
        if (
          entry.id &&
          result.credentials[variable] === originalConfigMap[entry.id]?.credentials?.[variable]
        )
          result.credentials[variable] = '[__HIDDEN__]'
      })
      return result
    },
    [extendedSecretFormSchemas, originalConfigMap],
  )
  const { mutateAsync: updateModelLoadBalancingConfig } = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const initialCustomModelCredential = useMemo(() => {
    if (!current_credential_id) return undefined
    return {
      credential_id: current_credential_id,
      credential_name: current_credential_name,
    }
  }, [current_credential_id, current_credential_name])
  const [customModelCredential, setCustomModelCredential] = useState<Credential | undefined>(
    initialCustomModelCredential,
  )
  const credentialIdToSave = customModelCredential?.credential_id || current_credential_id
  const loadBalancingReadOnly = hasLoadBalancingEntitlement === false || showPlanSaveError
  const loadBalancingSelected =
    canEditLoadBalancing &&
    (draftConfig === originalConfig ? data?.load_balancing.effective_enabled : draftConfig?.enabled)
  const canSaveModelSettings =
    canEditLoadBalancing || (loadBalancingReadOnly && !providerFormSchemaPredefined)
  const saveClosesDialog =
    deploymentEdition === 'CLOUD' &&
    hasLoadBalancingEntitlement === false &&
    providerFormSchemaPredefined
  const saveLabel = t(($) => $['operation.save'], { ns: 'common' })
  const saveBlockedByCredentialChange =
    isDeletingModel ||
    pendingDraftSyncs > 0 ||
    (!providerFormSchemaPredefined && !credentialIdToSave) ||
    Boolean(credentialIdToSave && removedCredentialIds.includes(credentialIdToSave))
  const handleSave = async () => {
    if (!canSaveModelSettings || saveBlockedByCredentialChange || loading || !draftConfig) return
    const shouldSaveLoadBalancing =
      canEditLoadBalancing &&
      (providerFormSchemaPredefined ||
        draftConfig.enabled ||
        draftConfig.configs.length > 0 ||
        originalConfig?.enabled ||
        Boolean(originalConfig?.configs.length))
    try {
      setLoading(true)
      const res = await updateModelLoadBalancingConfig({
        params: { provider: provider.provider },
        body: {
          credential_id: credentialIdToSave,
          config_from: configFrom,
          model: model.model,
          model_type: model.model_type,
          ...(shouldSaveLoadBalancing && {
            load_balancing: {
              configs: draftConfig.configs.map(encodeConfigEntrySecretValues),
              enabled: Boolean(draftConfig.enabled),
            },
          }),
        },
      })
      if (res.result === 'success') {
        toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
        onSave?.(provider.provider)
        onClose?.()
      } else {
        toast.error(
          (
            res as {
              error?: string
            }
          )?.error || t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      }
    } catch (error) {
      if (
        shouldSaveLoadBalancing &&
        error instanceof ORPCError &&
        error.status === 403 &&
        error.code === 'paid_plan_required'
      ) {
        setShowPlanSaveError(true)
        setDraftConfig(originalConfig)
        await refreshEntitlement()
        return
      }
      toast.error(
        error instanceof Error
          ? error.message
          : t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    } finally {
      setLoading(false)
    }
  }
  const syncCredentialDraft = useCallback(async (sync: () => Promise<void>) => {
    setPendingDraftSyncs((count) => count + 1)
    try {
      await sync()
    } finally {
      setPendingDraftSyncs((count) => count - 1)
    }
  }, [])
  const handleUpdate = useCallback(
    (modelCredential?: Credential, saved?: { name?: string | null }) =>
      syncCredentialDraft(async () => {
        const result = await refetch()
        const available_credentials = result.data?.available_credentials || []
        const credentialName = saved?.name
        if (!available_credentials.length) {
          onClose?.()
          return
        }
        if (!modelCredential) {
          const currentCredential = available_credentials.find(
            (c) => c.credential_name === credentialName,
          )
          if (currentCredential) {
            setDraftConfig((prev: any) => {
              if (!prev) return prev
              return {
                ...prev,
                configs: [
                  ...prev.configs,
                  {
                    credential_id: currentCredential.credential_id,
                    enabled: true,
                    name: currentCredential.credential_name,
                  },
                ],
              }
            })
          }
        } else {
          setDraftConfig((prev) => {
            if (!prev) return prev
            const newConfigs = [...prev.configs]
            const prevIndex = newConfigs.findIndex(
              (item) =>
                item.credential_id === modelCredential.credential_id && item.name !== '__inherit__',
            )
            const newIndex = available_credentials.findIndex(
              (c) => c.credential_id === modelCredential.credential_id,
            )
            if (newIndex > -1 && prevIndex > -1) {
              newConfigs[prevIndex] = {
                ...newConfigs[prevIndex]!,
                name: available_credentials[newIndex]!.credential_name || '',
              }
            }
            return {
              ...prev,
              configs: newConfigs,
            }
          })
        }
      }),
    [refetch, onClose, syncCredentialDraft],
  )
  const handleUpdateWhenSwitchCredential = useCallback(async () => {
    const result = await refetch()
    const available_credentials = result.data?.available_credentials || []
    if (!available_credentials.length) onClose?.()
  }, [refetch, onClose])
  const handleRemoveCredential = useCallback(
    (credentialId: string) => {
      setRemovedCredentialIds((previous) => [...previous, credentialId])
      setDraftConfig(
        (previous) =>
          previous && {
            ...previous,
            configs: previous.configs.filter((config) => config.credential_id !== credentialId),
          },
      )
      setCustomModelCredential((previous) =>
        previous?.credential_id === credentialId ? undefined : previous,
      )
      return syncCredentialDraft(handleUpdateWhenSwitchCredential)
    },
    [handleUpdateWhenSwitchCredential, syncCredentialDraft],
  )
  return (
    <>
      <Dialog
        open={Boolean(model) && open}
        disablePointerDismissal
        onOpenChange={(open, eventDetails) => {
          if (open) return
          if (loading) {
            eventDetails.cancel()
            return
          }
          onClose?.()
        }}
      >
        <DialogContent className="w-160">
          <DialogHeader>
            <DialogTitle>
              {loadBalancingSelected
                ? t(($) => $['modelProvider.auth.configLoadBalancing'], { ns: 'modelProvider' })
                : t(($) => $['modelProvider.auth.configModel'], { ns: 'modelProvider' })}
            </DialogTitle>
            {Boolean(model) && (
              <div className="flex h-5 items-center">
                <ModelIcon className="me-2 shrink-0" provider={provider} modelName={model.model} />
                <ModelName
                  className="grow system-md-regular text-text-secondary"
                  modelItem={model}
                  showModelType
                  showMode
                  showContextSize
                />
              </div>
            )}
          </DialogHeader>

          {!draftConfig ? (
            <DialogBody>
              <LoadingPlaceholder />
            </DialogBody>
          ) : (
            <>
              <DialogBody inert={loading}>
                <div
                  className={cn(
                    'relative isolate min-h-16 rounded-xl border bg-components-panel-bg transition-colors',
                    loading && 'opacity-60',
                    loadBalancingSelected
                      ? 'border-components-panel-border'
                      : 'cursor-default border-util-colors-blue-blue-600',
                  )}
                >
                  {loadBalancingSelected && (
                    <button
                      type="button"
                      className="absolute inset-0 z-10 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
                      aria-labelledby={modelCredentialLabelId}
                      onClick={() => toggleModalBalancing(false)}
                    />
                  )}
                  <div className="flex items-center gap-2 px-3.75 py-3 select-none">
                    <div className="flex size-8 shrink-0 grow-0 items-center justify-center rounded-lg border border-components-card-border bg-components-card-bg">
                      {Boolean(model) && (
                        <ModelIcon
                          className="shrink-0"
                          provider={provider}
                          modelName={model.model}
                        />
                      )}
                    </div>
                    <div className="grow">
                      <div id={modelCredentialLabelId} className="text-sm text-text-secondary">
                        {providerFormSchemaPredefined
                          ? t(($) => $['modelProvider.auth.providerManaged'], {
                              ns: 'modelProvider',
                            })
                          : t(($) => $['modelProvider.auth.specifyModelCredential'], {
                              ns: 'modelProvider',
                            })}
                      </div>
                      <div className="text-xs text-text-tertiary">
                        {providerFormSchemaPredefined
                          ? t(($) => $['modelProvider.auth.providerManagedTip'], {
                              ns: 'modelProvider',
                            })
                          : t(($) => $['modelProvider.auth.specifyModelCredentialTip'], {
                              ns: 'modelProvider',
                            })}
                      </div>
                    </div>
                    {!providerFormSchemaPredefined && (
                      <div className="relative z-20">
                        <SwitchCredentialInLoadBalancing
                          provider={provider}
                          customModelCredential={
                            customModelCredential ?? initialCustomModelCredential
                          }
                          setCustomModelCredential={setCustomModelCredential}
                          model={model}
                          credentials={available_credentials}
                          onUpdate={handleUpdateWhenSwitchCredential}
                          onRemove={handleRemoveCredential}
                        />
                      </div>
                    )}
                  </div>
                </div>
                {modelCredential && (
                  <div inert={restrictStaleLoadBalancingControls}>
                    <ModelLoadBalancingConfigs
                      {...{
                        draftConfig,
                        setDraftConfig,
                        provider,
                        configurationMethod: model.fetch_from,
                        className: cn(
                          'mt-2',
                          (loading || restrictStaleLoadBalancingControls) && 'opacity-60',
                        ),
                        modelCredential,
                        onUpdate: handleUpdate,
                        onRemove: handleRemoveCredential,
                        model: {
                          model: model.model,
                          model_type: model.model_type,
                        },
                      }}
                    />
                  </div>
                )}
              </DialogBody>

              {showPlanSaveError && (
                <p role="alert" className="px-6 system-sm-regular text-text-destructive">
                  {t(($) => $['code.paid_plan_required'], { ns: 'requestErrors' })}
                </p>
              )}
              <DialogFooter>
                {!providerFormSchemaPredefined && (
                  <AlertDialog
                    actionsRef={deleteActionsRef}
                    onOpenChange={(open, details) => {
                      if (!open && isDeletingModel && details.reason !== 'imperative-action')
                        details.cancel()
                    }}
                  >
                    <AlertDialogTrigger
                      render={
                        <Button
                          disabled={loading}
                          className="me-auto text-components-button-destructive-secondary-text"
                        />
                      }
                    >
                      {t(($) => $['modelProvider.auth.removeModel'], { ns: 'modelProvider' })}
                    </AlertDialogTrigger>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>
                          {t(($) => $['modelProvider.confirmDelete'], { ns: 'modelProvider' })}
                        </AlertDialogTitle>
                      </AlertDialogHeader>
                      <AlertDialogFooter>
                        <AlertDialogCancelButton disabled={isDeletingModel}>
                          {t(($) => $['operation.cancel'], { ns: 'common' })}
                        </AlertDialogCancelButton>
                        <AlertDialogConfirmButton
                          loading={isDeletingModel}
                          onClick={() =>
                            modelDeletion.mutate(
                              {
                                params: { provider: provider.provider },
                                query: { model: model.model, model_type: model.model_type },
                              },
                              {
                                onSuccess: () => {
                                  revealProviderModels(provider)
                                  deleteActionsRef.current?.close()
                                  onClose?.()
                                },
                              },
                            )
                          }
                        >
                          {t(($) => $['operation.confirm'], { ns: 'common' })}
                        </AlertDialogConfirmButton>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>
                )}
                <DialogClose render={<Button />} disabled={loading}>
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </DialogClose>
                {saveClosesDialog ? (
                  <DialogClose render={<Button variant="primary" />} disabled={loading}>
                    {saveLabel}
                  </DialogClose>
                ) : (
                  <Button
                    variant="primary"
                    onClick={handleSave}
                    loading={loading}
                    disabled={
                      !canSaveModelSettings ||
                      (canEditLoadBalancing &&
                        draftConfig.enabled &&
                        (draftConfig?.configs.filter((config) => config.enabled).length ?? 0) <
                          2) ||
                      saveBlockedByCredentialChange
                    }
                  >
                    {saveLabel}
                  </Button>
                )}
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
export default memo(ModelLoadBalancingModal)
