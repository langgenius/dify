import type {
  ModelCredentialResponse,
  ModelProviderSummaryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type {
  Credential,
  ModelCredential,
  ModelItem,
  ModelLoadBalancingConfig,
  ModelLoadBalancingConfigEntry,
  ModelProvider,
} from '../declarations'
import type { CredentialSaved } from '../model-modal/handle'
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
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { ORPCError } from '@orpc/client'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { useRevealProviderModels } from '../atoms'
import { ConfigurationMethodEnum, FormTypeEnum } from '../declarations'
import SwitchCredentialInLoadBalancing from '../model-auth/switch-credential-in-load-balancing'
import ModelIcon from '../model-icon'
import { CredentialLoadError } from '../model-modal/load-error'
import { modelProviderDetailsQueryOptions } from '../utils'
import { modelProviderWrite } from '../write-options'
import ModelLoadBalancingConfigs from './model-load-balancing-configs'
import { ModelLoadBalancingHeader, ModelLoadBalancingLoading } from './model-load-balancing-header'

const { models } = consoleQuery.workspaces.current.modelProviders.byProvider

const getConfigFrom = (model: ModelItem) =>
  model.fetch_from === ConfigurationMethodEnum.predefinedModel ? 'predefined-model' : 'custom-model'

type ModelLoadBalancingSessionProps = {
  provider: ModelProvider | ModelProviderSummaryResponse
  model: ModelItem
  /** Runs after a save, before `onClose`. */
  onSaved: () => void
  onClose: () => void
}

/** Loads what the settings of one model start from. */
export default function ModelLoadBalancingSession({
  provider,
  model,
  onSaved,
  onClose,
}: ModelLoadBalancingSessionProps) {
  const { t } = useTranslation(['common'])
  // The dialog may already show another model when a request of this session settles.
  const isMountedRef = useRef(false)
  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])
  const providersQuery = useQuery({
    ...modelProviderDetailsQueryOptions(),
    meta: { errorToast: false },
  })
  const credentialsQuery = useQuery(
    models.credentials.get.queryOptions({
      input: {
        params: { provider: provider.provider },
        query: {
          model: model.model,
          model_type: model.model_type,
          config_from: getConfigFrom(model),
        },
      },
      meta: { errorToast: false },
    }),
  )
  const providerDetail = providersQuery.data?.data.find(
    (item) => item.provider === provider.provider,
  )

  if (providerDetail && credentialsQuery.data)
    return (
      <ModelLoadBalancingForm
        provider={providerDetail}
        model={model}
        saved={credentialsQuery.data}
        onRefresh={async () => {
          const { data, error } = await credentialsQuery.refetch()
          if (error) reportRequestError(error)
          return data?.available_credentials ?? []
        }}
        onSaved={onSaved}
        onClose={() => {
          if (isMountedRef.current) onClose()
        }}
      />
    )

  // A query can succeed without the provider, so what is missing decides, not the query's status.
  const missingQueries = [
    ...(providerDetail ? [] : [providersQuery]),
    ...(credentialsQuery.data ? [] : [credentialsQuery]),
  ]
  const settledQueries = missingQueries.filter((query) => query.fetchStatus === 'idle')
  if (settledQueries.length)
    return (
      <>
        <ModelLoadBalancingHeader provider={provider} model={model} />
        <DialogBody>
          <CredentialLoadError
            error={settledQueries.find((query) => query.error)?.error ?? null}
            onRetry={() => settledQueries.forEach((query) => void query.refetch())}
          />
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </DialogClose>
        </DialogFooter>
      </>
    )

  return <ModelLoadBalancingLoading provider={provider} model={model} />
}

type ModelLoadBalancingFormProps = Pick<
  ModelLoadBalancingSessionProps,
  'model' | 'onSaved' | 'onClose'
> & {
  provider: ModelProvider
  saved: ModelCredentialResponse
  /** Reads the credentials again after one changed, and returns the available ones. */
  onRefresh: () => Promise<ModelCredentialResponse['available_credentials']>
}

const toLoadBalancingConfig = ({
  load_balancing,
}: ModelCredentialResponse): ModelLoadBalancingConfig => ({
  enabled: load_balancing.enabled,
  configs: load_balancing.configs.map((config) => ({
    ...config,
    credential_id: config.credential_id ?? undefined,
    // Credential values are untyped JSON form values in the console API response.
    credentials: config.credentials as ModelLoadBalancingConfigEntry['credentials'],
  })),
})

function ModelLoadBalancingForm({
  provider,
  model,
  saved,
  onRefresh,
  onSaved,
  onClose,
}: ModelLoadBalancingFormProps) {
  const { t } = useTranslation(['common', 'modelProvider', 'requestErrors'])
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const [showPlanSaveError, setShowPlanSaveError] = useState(false)
  const { data: hasLoadBalancingEntitlement, refetch: refreshEntitlement } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.model_load_balancing_enabled,
    }),
  )
  const canEditLoadBalancing = hasLoadBalancingEntitlement === true && !showPlanSaveError
  const restrictStaleLoadBalancingControls =
    showPlanSaveError && hasLoadBalancingEntitlement !== false
  const modelCredentialLabelId = useId()
  const revealProviderModels = useRevealProviderModels()
  const deleteActionsRef = useRef<AlertDialogActions>(null)
  // Credential edits refresh `saved`, but keep the local edits.
  const [initialConfig] = useState(() => toLoadBalancingConfig(saved))
  const [draftConfig, setDraftConfig] = useState(initialConfig)
  const [selectedCredential, setSelectedCredential] = useState<Credential>()
  const [pendingDraftSyncs, setPendingDraftSyncs] = useState(0)
  const [removedCredentialIds, setRemovedCredentialIds] = useState<string[]>([])
  const modelDeletion = useMutation(models.delete.mutationOptions(modelProviderWrite))
  const isDeletingModel = modelDeletion.isPending
  const save = useMutation(
    models.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: ({ result }) => {
        if (result === 'success')
          toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
        else toast.error(t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }))
      },
      onError: async (error, { body }) => {
        if (
          body.load_balancing &&
          error instanceof ORPCError &&
          error.status === 403 &&
          error.code === 'paid_plan_required'
        ) {
          setShowPlanSaveError(true)
          setDraftConfig(toLoadBalancingConfig(saved))
          await refreshEntitlement()
          return
        }
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )
  const loading = save.isPending

  const isPredefinedModel = model.fetch_from === ConfigurationMethodEnum.predefinedModel
  const savedConfig = toLoadBalancingConfig(saved)
  const modelCredential: ModelCredential = {
    ...saved,
    available_credentials: saved.available_credentials.filter(
      (credential) => !removedCredentialIds.includes(credential.credential_id),
    ),
    current_credential_id: saved.current_credential_id ?? undefined,
    current_credential_name: saved.current_credential_name ?? undefined,
    load_balancing: savedConfig,
  }
  const customModelCredential =
    selectedCredential ??
    (modelCredential.current_credential_id
      ? {
          credential_id: modelCredential.current_credential_id,
          credential_name: modelCredential.current_credential_name,
        }
      : undefined)
  const credentialIdToSave = customModelCredential?.credential_id
  const canSaveModelSettings =
    canEditLoadBalancing ||
    (!isPredefinedModel && (hasLoadBalancingEntitlement === false || showPlanSaveError))
  const saveClosesDialog =
    deploymentEdition === 'CLOUD' && hasLoadBalancingEntitlement === false && isPredefinedModel
  const loadBalancingSelected =
    canEditLoadBalancing &&
    (draftConfig === initialConfig ? saved.load_balancing.effective_enabled : draftConfig.enabled)
  const saveBlockedByCredentialChange =
    isDeletingModel ||
    pendingDraftSyncs > 0 ||
    (!isPredefinedModel && !credentialIdToSave) ||
    Boolean(credentialIdToSave && removedCredentialIds.includes(credentialIdToSave))

  const maskSavedSecrets = (entry: ModelLoadBalancingConfigEntry) => {
    const credentials = { ...entry.credentials }
    const savedEntry = savedConfig.configs.find(({ id }) => id && id === entry.id)
    const schema = isPredefinedModel
      ? provider.provider_credential_schema
      : provider.model_credential_schema
    for (const { type, variable } of schema?.credential_form_schemas ?? []) {
      if (
        type === FormTypeEnum.secretInput &&
        entry.id &&
        credentials[variable] === savedEntry?.credentials[variable]
      )
        credentials[variable] = '[__HIDDEN__]'
    }
    return { ...entry, credentials }
  }
  const handleSave = () => {
    if (!canSaveModelSettings || saveBlockedByCredentialChange || loading) return
    const shouldSaveLoadBalancing =
      canEditLoadBalancing &&
      (isPredefinedModel ||
        draftConfig.enabled ||
        draftConfig.configs.length > 0 ||
        savedConfig.enabled ||
        savedConfig.configs.length > 0)
    save.mutate(
      {
        params: { provider: provider.provider },
        body: {
          credential_id: credentialIdToSave,
          config_from: getConfigFrom(model),
          model: model.model,
          model_type: model.model_type,
          ...(shouldSaveLoadBalancing && {
            load_balancing: {
              enabled: draftConfig.enabled,
              configs: draftConfig.configs.map(maskSavedSecrets),
            },
          }),
        },
      },
      {
        onSuccess: ({ result }) => {
          if (result !== 'success') return
          onSaved()
          onClose()
        },
      },
    )
  }

  const syncCredentials = async (
    updateDraft?: (credentials: ModelCredentialResponse['available_credentials']) => void,
  ) => {
    setPendingDraftSyncs((count) => count + 1)
    try {
      const credentials = await onRefresh()
      if (credentials.length) updateDraft?.(credentials)
      else onClose()
    } finally {
      setPendingDraftSyncs((count) => count - 1)
    }
  }
  const handleCredentialSaved: CredentialSaved = (edited, { name }) => {
    void syncCredentials((credentials) => {
      if (edited) {
        const current = credentials.find((item) => item.credential_id === edited.credential_id)
        if (!current) return
        setDraftConfig((previous) => {
          const index = previous.configs.findIndex(
            (config) =>
              config.credential_id === edited.credential_id && config.name !== '__inherit__',
          )
          return {
            ...previous,
            configs: previous.configs.map((config, configIndex) =>
              configIndex === index ? { ...config, name: current.credential_name || '' } : config,
            ),
          }
        })
        return
      }
      const created = credentials.find((item) => item.credential_name === name)
      if (!created) return
      setDraftConfig((previous) => ({
        ...previous,
        configs: [
          ...previous.configs,
          {
            credential_id: created.credential_id,
            enabled: true,
            name: created.credential_name || '',
            credentials: {},
          },
        ],
      }))
    })
  }
  const handleCredentialRemoved = (credentialId: string) => {
    setRemovedCredentialIds((previous) => [...previous, credentialId])
    setDraftConfig((previous) => ({
      ...previous,
      configs: previous.configs.filter((config) => config.credential_id !== credentialId),
    }))
    setSelectedCredential((previous) =>
      previous?.credential_id === credentialId ? undefined : previous,
    )
    void syncCredentials()
  }

  return (
    <>
      <ModelLoadBalancingHeader
        provider={provider}
        model={model}
        isBalancing={loadBalancingSelected}
      />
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
              onClick={() => setDraftConfig({ ...draftConfig, enabled: false })}
            />
          )}
          <div className="flex items-center gap-2 px-3.75 py-3 select-none">
            <div className="flex size-8 shrink-0 grow-0 items-center justify-center rounded-lg border border-components-card-border bg-components-card-bg">
              <ModelIcon className="shrink-0" provider={provider} modelName={model.model} />
            </div>
            <div className="grow">
              <div id={modelCredentialLabelId} className="text-sm text-text-secondary">
                {isPredefinedModel
                  ? t(($) => $['modelProvider.auth.providerManaged'], {
                      ns: 'modelProvider',
                    })
                  : t(($) => $['modelProvider.auth.specifyModelCredential'], {
                      ns: 'modelProvider',
                    })}
              </div>
              <div className="text-xs text-text-tertiary">
                {isPredefinedModel
                  ? t(($) => $['modelProvider.auth.providerManagedTip'], {
                      ns: 'modelProvider',
                    })
                  : t(($) => $['modelProvider.auth.specifyModelCredentialTip'], {
                      ns: 'modelProvider',
                    })}
              </div>
            </div>
            {!isPredefinedModel && (
              <div className="relative z-20">
                <SwitchCredentialInLoadBalancing
                  provider={provider}
                  customModelCredential={customModelCredential}
                  setCustomModelCredential={setSelectedCredential}
                  model={model}
                  credentials={modelCredential.available_credentials}
                  onUpdate={() => void syncCredentials()}
                  onRemove={handleCredentialRemoved}
                />
              </div>
            )}
          </div>
        </div>
        <div inert={restrictStaleLoadBalancingControls}>
          <ModelLoadBalancingConfigs
            draftConfig={draftConfig}
            setDraftConfig={setDraftConfig}
            provider={provider}
            configurationMethod={model.fetch_from}
            className={cn('mt-2', (loading || restrictStaleLoadBalancingControls) && 'opacity-60')}
            modelCredential={modelCredential}
            onUpdate={handleCredentialSaved}
            onRemove={handleCredentialRemoved}
            model={{ model: model.model, model_type: model.model_type }}
          />
        </div>
      </DialogBody>
      {showPlanSaveError && (
        <p role="alert" className="px-6 system-sm-regular text-text-destructive">
          {t(($) => $['code.paid_plan_required'], { ns: 'requestErrors' })}
        </p>
      )}

      <DialogFooter>
        {!isPredefinedModel && (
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
                          onClose()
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
            {t(($) => $['operation.save'], { ns: 'common' })}
          </DialogClose>
        ) : (
          <Button
            variant="primary"
            onClick={handleSave}
            loading={loading}
            disabled={
              !canSaveModelSettings ||
              (loadBalancingSelected &&
                draftConfig.configs.filter((config) => config.enabled).length < 2) ||
              saveBlockedByCredentialChange
            }
          >
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        )}
      </DialogFooter>
    </>
  )
}
