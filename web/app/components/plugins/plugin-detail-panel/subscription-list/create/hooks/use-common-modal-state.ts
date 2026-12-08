'use client'
import type { SimpleDetail } from '../../../store'
import type { SchemaItem } from '../components/modal-steps'
import type { SchemaFormValues } from '@/app/components/base/schema-form/types'
import type {
  TriggerLogEntity,
  TriggerSubscriptionBuilder,
} from '@/app/components/workflow/block-selector/types'
import { useMutation, useQuery } from '@tanstack/react-query'
import { debounce } from 'es-toolkit/compat'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { toast } from '@/app/notifications'
import {
  buildTriggerSubscriptionMutationOptions,
  createTriggerSubscriptionBuilderMutationOptions,
  triggerSubscriptionBuilderLogsQueryOptions,
  updateTriggerSubscriptionBuilderMutationOptions,
  verifyAndUpdateTriggerSubscriptionBuilderMutationOptions,
} from '@/service/trigger-queries'
import { parsePluginErrorMessage } from '@/utils/error-parser'
import { usePluginStore } from '../../../store'
import { useSubscriptionList } from '../../use-subscription-list'
import {
  buildSubscriptionPayload,
  getConfirmButtonText,
  getFirstFieldName,
  toSchemaWithTooltip,
  useInitializeSubscriptionBuilder,
} from './use-common-modal-state.helpers'

// ============================================================================
// Types
// ============================================================================

export const ApiKeyStep = {
  Verify: 'verify',
  Configuration: 'configuration',
} as const

export type ApiKeyStep = (typeof ApiKeyStep)[keyof typeof ApiKeyStep]

const CREDENTIAL_TYPE_MAP: Record<SupportedCreationMethods, TriggerCredentialType> = {
  [SupportedCreationMethods.APIKEY]: TriggerCredentialType.ApiKey,
  [SupportedCreationMethods.OAUTH]: TriggerCredentialType.Oauth2,
  [SupportedCreationMethods.MANUAL]: TriggerCredentialType.Unauthorized,
}

export const MODAL_TITLE_KEY_MAP: Record<
  SupportedCreationMethods,
  'modal.apiKey.title' | 'modal.oauth.title' | 'modal.manual.title'
> = {
  [SupportedCreationMethods.APIKEY]: 'modal.apiKey.title',
  [SupportedCreationMethods.OAUTH]: 'modal.oauth.title',
  [SupportedCreationMethods.MANUAL]: 'modal.manual.title',
}

type UseCommonModalStateParams = {
  createType: SupportedCreationMethods
  builder?: TriggerSubscriptionBuilder
  onClose: () => void
}

type UseCommonModalStateReturn = {
  // State
  currentStep: ApiKeyStep
  subscriptionBuilder: TriggerSubscriptionBuilder | undefined
  isVerifyingCredentials: boolean
  isBuilding: boolean
  verifyErrors: Record<string, string>

  // Computed values
  detail: SimpleDetail | undefined
  manualPropertiesSchema: SchemaItem[]
  autoCommonParametersSchema: SchemaItem[]
  apiKeyCredentialsSchema: SchemaItem[]
  logData: { logs: TriggerLogEntity[] } | undefined
  confirmButtonText: string

  // Handlers
  handleVerify: (credentials: SchemaFormValues) => void
  handleCreate: (values: { subscriptionName: string; parameters?: SchemaFormValues }) => void
  handleManualPropertiesChange: (properties: SchemaFormValues) => void
}

// ============================================================================
// Hook Implementation
// ============================================================================

export const useCommonModalState = ({
  createType,
  builder,
  onClose,
}: UseCommonModalStateParams): UseCommonModalStateReturn => {
  const { t } = useTranslation(['pluginTrigger'])
  const detail = usePluginStore((state) => state.detail)
  const { refetch } = useSubscriptionList()

  // State
  const [currentStep, setCurrentStep] = useState<ApiKeyStep>(
    createType === SupportedCreationMethods.APIKEY ? ApiKeyStep.Verify : ApiKeyStep.Configuration,
  )
  const [subscriptionBuilder, setSubscriptionBuilder] = useState<
    TriggerSubscriptionBuilder | undefined
  >(builder)
  const [verifyErrors, setVerifyErrors] = useState<Record<string, string>>({})

  // Mutations
  const { mutate: verifyCredentials, isPending: isVerifyingCredentials } = useMutation(
    verifyAndUpdateTriggerSubscriptionBuilderMutationOptions(),
  )
  const { mutateAsync: createBuilder } = useMutation({
    ...createTriggerSubscriptionBuilderMutationOptions(),
    meta: { errorToast: false },
  })
  const { mutate: buildSubscription, isPending: isBuilding } = useMutation({
    ...buildTriggerSubscriptionMutationOptions(),
    meta: { errorToast: false },
  })
  const { mutate: updateBuilder } = useMutation({
    ...updateTriggerSubscriptionBuilderMutationOptions(),
    meta: { errorToast: false },
  })

  // Schemas
  const manualPropertiesSchema = detail?.declaration?.trigger?.subscription_schema || []
  const autoCommonParametersSchema =
    detail?.declaration.trigger?.subscription_constructor?.parameters || []

  const apiKeyCredentialsSchema = useMemo<SchemaItem[]>(() => {
    const rawSchema =
      detail?.declaration?.trigger?.subscription_constructor?.credentials_schema || []
    return toSchemaWithTooltip(rawSchema) as SchemaItem[]
  }, [detail?.declaration?.trigger?.subscription_constructor?.credentials_schema])

  // Log data for manual mode
  const { data: logData } = useQuery({
    ...triggerSubscriptionBuilderLogsQueryOptions(
      detail?.provider || '',
      subscriptionBuilder?.id || '',
      createType === SupportedCreationMethods.MANUAL,
    ),
    refetchInterval: 3000,
  })

  // Debounced update for manual properties
  const debouncedUpdate = useMemo(
    () =>
      debounce((provider: string, builderId: string, properties: Record<string, unknown>) => {
        updateBuilder(
          {
            provider,
            subscriptionBuilderId: builderId,
            properties,
          },
          {
            onError: (error: unknown) => {
              const errorMessage =
                parsePluginErrorMessage(error) ||
                t(($) => $['modal.errors.updateFailed'], { ns: 'pluginTrigger' })
              console.error('Failed to update subscription builder:', error)
              toast.error(errorMessage)
            },
          },
        )
      }, 500),
    [updateBuilder, t],
  )

  useInitializeSubscriptionBuilder({
    createBuilder,
    credentialType: CREDENTIAL_TYPE_MAP[createType],
    provider: detail?.provider,
    subscriptionBuilder,
    setSubscriptionBuilder,
    t,
  })

  // Cleanup debounced function
  useEffect(() => {
    return () => {
      debouncedUpdate.cancel()
    }
  }, [debouncedUpdate])

  // Handle manual properties change
  const handleManualPropertiesChange = useCallback(
    (properties: SchemaFormValues) => {
      if (!subscriptionBuilder || !detail?.provider) return

      debouncedUpdate(detail.provider, subscriptionBuilder.id, properties)
    },
    [subscriptionBuilder, detail?.provider, debouncedUpdate],
  )

  // Handle verify
  const handleVerify = useCallback(
    (credentials: SchemaFormValues) => {
      // Guard against uninitialized state
      if (!detail?.provider || !subscriptionBuilder?.id) {
        toast.error('Subscription builder not initialized')
        return
      }

      if (!Object.keys(credentials).length) {
        toast.error('Please fill in all required credentials')
        return
      }

      const credentialFieldName = getFirstFieldName(credentials, apiKeyCredentialsSchema)
      setVerifyErrors({})

      verifyCredentials(
        {
          provider: detail.provider,
          subscriptionBuilderId: subscriptionBuilder.id,
          credentials,
        },
        {
          onSuccess: () => {
            toast.success(t(($) => $['modal.apiKey.verify.success'], { ns: 'pluginTrigger' }))
            setCurrentStep(ApiKeyStep.Configuration)
          },
          onError: (error: unknown) => {
            const errorMessage =
              parsePluginErrorMessage(error) ||
              t(($) => $['modal.apiKey.verify.error'], { ns: 'pluginTrigger' })
            setVerifyErrors({ [credentialFieldName]: errorMessage })
          },
        },
      )
    },
    [apiKeyCredentialsSchema, detail?.provider, subscriptionBuilder?.id, verifyCredentials, t],
  )

  // Handle create
  const handleCreate = useCallback(
    ({
      subscriptionName,
      parameters,
    }: {
      subscriptionName: string
      parameters?: SchemaFormValues
    }) => {
      if (!subscriptionBuilder) {
        toast.error('Subscription builder not found')
        return
      }

      const params = buildSubscriptionPayload({
        provider: detail?.provider || '',
        subscriptionBuilderId: subscriptionBuilder.id,
        createType,
        subscriptionName,
        autoCommonParametersSchemaLength: autoCommonParametersSchema.length,
        autoCommonParameters: parameters,
      })

      buildSubscription(params, {
        onSuccess: () => {
          onClose()
          refetch?.()
        },
        onError: (error: unknown) => {
          const errorMessage =
            parsePluginErrorMessage(error) ||
            t(($) => $['subscription.createFailed'], { ns: 'pluginTrigger' })
          toast.error(errorMessage)
        },
      })
    },
    [
      subscriptionBuilder,
      detail?.provider,
      createType,
      autoCommonParametersSchema.length,
      buildSubscription,
      onClose,
      refetch,
      t,
    ],
  )

  // Confirm button text
  const confirmButtonText = useMemo(() => {
    return getConfirmButtonText({
      isVerifyStep: currentStep === ApiKeyStep.Verify,
      isVerifyingCredentials,
      isBuilding,
      t,
    })
  }, [currentStep, isVerifyingCredentials, isBuilding, t])

  return {
    currentStep,
    subscriptionBuilder,
    isVerifyingCredentials,
    isBuilding,
    verifyErrors,
    detail,
    manualPropertiesSchema,
    autoCommonParametersSchema,
    apiKeyCredentialsSchema,
    logData,
    confirmButtonText,
    handleVerify,
    handleCreate,
    handleManualPropertiesChange,
  }
}
