'use client'
import type { TFunction } from 'i18next'
import type { Dispatch, SetStateAction } from 'react'
import type { TriggerSubscriptionBuilder } from '@/app/components/workflow/block-selector/types'
import type { BuildTriggerSubscriptionPayload } from '@/service/trigger-queries'
import { useEffect, useRef } from 'react'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'

export type PluginTriggerTranslate = TFunction<['pluginTrigger']>

type InitializeBuilderParams = {
  createBuilder: (params: {
    provider: string
    credential_type: string
  }) => Promise<{ subscription_builder: TriggerSubscriptionBuilder }>
  credentialType: string
  provider?: string
  subscriptionBuilder?: TriggerSubscriptionBuilder
  setSubscriptionBuilder: Dispatch<SetStateAction<TriggerSubscriptionBuilder | undefined>>
  t: PluginTriggerTranslate
}

type BuildPayloadParams = {
  provider: string
  subscriptionBuilderId: string
  createType: SupportedCreationMethods
  subscriptionName: string
  autoCommonParametersSchemaLength: number
  autoCommonParameters?: Record<string, unknown>
}

export const getFirstFieldName = (
  values: Record<string, unknown>,
  fallbackSchema: Array<{ name: string }>,
) => {
  return Object.keys(values)[0] || fallbackSchema[0]?.name || ''
}

export const toSchemaWithTooltip = <T extends { help?: unknown; name: string }>(
  schemas: T[] = [],
) => {
  return schemas.map((schema) => ({
    ...schema,
    tooltip: schema.help,
  }))
}

export const buildSubscriptionPayload = ({
  provider,
  subscriptionBuilderId,
  createType,
  subscriptionName,
  autoCommonParametersSchemaLength,
  autoCommonParameters,
}: BuildPayloadParams): BuildTriggerSubscriptionPayload => {
  const params: BuildTriggerSubscriptionPayload = {
    provider,
    subscriptionBuilderId,
    name: subscriptionName,
  }

  if (createType !== SupportedCreationMethods.MANUAL && autoCommonParametersSchemaLength > 0)
    params.parameters = autoCommonParameters

  return params
}

export const getConfirmButtonText = ({
  isVerifyStep,
  isVerifyingCredentials,
  isBuilding,
  t,
}: {
  isVerifyStep: boolean
  isVerifyingCredentials: boolean
  isBuilding: boolean
  t: PluginTriggerTranslate
}) => {
  if (isVerifyStep) {
    return isVerifyingCredentials
      ? t(($) => $['modal.common.verifying'], { ns: 'pluginTrigger' })
      : t(($) => $['modal.common.verify'], { ns: 'pluginTrigger' })
  }

  return isBuilding
    ? t(($) => $['modal.common.creating'], { ns: 'pluginTrigger' })
    : t(($) => $['modal.common.create'], { ns: 'pluginTrigger' })
}

export const useInitializeSubscriptionBuilder = ({
  createBuilder,
  credentialType,
  provider,
  subscriptionBuilder,
  setSubscriptionBuilder,
  t,
}: InitializeBuilderParams) => {
  const isInitializedRef = useRef(false)
  const describeRequestError = useRequestErrorDescriber()

  useEffect(() => {
    const initializeBuilder = async () => {
      isInitializedRef.current = true
      try {
        const response = await createBuilder({
          provider: provider || '',
          credential_type: credentialType,
        })
        setSubscriptionBuilder(response.subscription_builder)
      } catch (error) {
        console.error('createBuilder error:', error)
        toast.error(
          describeRequestError(
            error,
            t(($) => $['modal.errors.createFailed'], { ns: 'pluginTrigger' }),
          ),
        )
      }
    }

    if (!isInitializedRef.current && !subscriptionBuilder && provider) initializeBuilder()
  }, [
    subscriptionBuilder,
    provider,
    credentialType,
    createBuilder,
    setSubscriptionBuilder,
    t,
    describeRequestError,
  ])
}
