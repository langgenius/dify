import type { CredentialValue } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FormOption } from '@/app/components/base/form/types'
import type {
  ParametersSchema,
  PluginTriggerSubscriptionConstructor,
} from '@/app/components/plugins/types'
import type {
  TriggerLogEntity,
  TriggerOAuthClientParams,
  TriggerOAuthConfig,
  TriggerSubscription,
  TriggerSubscriptionBuilder,
  TriggerWithProvider,
} from '@/app/components/workflow/block-selector/types'
import { mutationOptions } from '@tanstack/react-query'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { CollectionType } from '@/app/components/tools/types'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { consoleClient, consoleQuery } from '@/service/console'
import {
  getNumber,
  getObjectString,
  getString,
  normalizeI18nObject,
  normalizeTriggerCredentialSchema,
  normalizeTriggerEvent,
  normalizeTriggerParameterSchema,
} from '@/service/plugin-normalizers'

type GeneratedProviderConfig =
  import('@dify/contracts/api/console/workspaces/types.gen').ProviderConfig
type GeneratedRequestLog = import('@dify/contracts/api/console/workspaces/types.gen').RequestLog
type GeneratedSubscriptionBuilder =
  import('@dify/contracts/api/console/workspaces/types.gen').SubscriptionBuilderApiEntity
type GeneratedTriggerCreationMethod =
  import('@dify/contracts/api/console/workspaces/types.gen').TriggerCreationMethod
type GeneratedTriggerOAuthConfig =
  import('@dify/contracts/api/console/workspaces/types.gen').TriggerOAuthClientResponse
type GeneratedTriggerProvider =
  import('@dify/contracts/api/console/workspaces/types.gen').TriggerProviderApiEntity
type GeneratedTriggerSubscription =
  import('@dify/contracts/api/console/workspaces/types.gen').TriggerProviderSubscriptionApiEntity
type TriggerProviderApiEntity =
  import('@/app/components/workflow/block-selector/types').TriggerProviderApiEntity

const normalizeProviderConfig = (schema: GeneratedProviderConfig): ParametersSchema =>
  normalizeTriggerParameterSchema(schema, { includeIcon: false })

const normalizeCredentialSchema = (schema: GeneratedProviderConfig) =>
  normalizeTriggerCredentialSchema(schema, { includeIcon: false })

const normalizeSupportedCreationMethod = (
  method: GeneratedTriggerCreationMethod,
): SupportedCreationMethods => {
  switch (method) {
    case SupportedCreationMethods.APIKEY:
      return SupportedCreationMethods.APIKEY
    case SupportedCreationMethods.MANUAL:
      return SupportedCreationMethods.MANUAL
    case SupportedCreationMethods.OAUTH:
      return SupportedCreationMethods.OAUTH
  }
  return SupportedCreationMethods.MANUAL
}

const normalizeSubscriptionConstructor = (
  constructor: GeneratedTriggerProvider['subscription_constructor'],
): PluginTriggerSubscriptionConstructor | null => {
  if (!constructor) return null

  return {
    credentials_schema: (constructor.credentials_schema ?? []).map(normalizeCredentialSchema),
    oauth_schema: {
      client_schema: (constructor.oauth_schema?.client_schema ?? []).map(normalizeCredentialSchema),
      credentials_schema: (constructor.oauth_schema?.credentials_schema ?? []).map(
        normalizeCredentialSchema,
      ),
    },
    parameters: (constructor.parameters ?? []).map((parameter) =>
      normalizeTriggerParameterSchema(parameter),
    ),
  }
}

export const normalizeTriggerProvider = (
  provider: GeneratedTriggerProvider,
): TriggerProviderApiEntity => {
  return {
    author: provider.author,
    name: provider.name,
    label: normalizeI18nObject(provider.label, provider.name),
    description: normalizeI18nObject(provider.description),
    icon: provider.icon ?? undefined,
    icon_dark: provider.icon_dark ?? undefined,
    tags: provider.tags ?? [],
    plugin_id: provider.plugin_id ?? undefined,
    plugin_unique_identifier: provider.plugin_unique_identifier ?? '',
    supported_creation_methods: (provider.supported_creation_methods ?? []).map(
      normalizeSupportedCreationMethod,
    ),
    subscription_constructor: normalizeSubscriptionConstructor(provider.subscription_constructor),
    subscription_schema: (provider.subscription_schema ?? []).map(normalizeProviderConfig),
    events: provider.events.map((event) => normalizeTriggerEvent(event)),
  }
}

const normalizeCredentialType = (
  credentialType: GeneratedTriggerSubscription['credential_type'],
): TriggerCredentialType => {
  switch (credentialType) {
    case TriggerCredentialType.ApiKey:
      return TriggerCredentialType.ApiKey
    case TriggerCredentialType.Oauth2:
      return TriggerCredentialType.Oauth2
    case TriggerCredentialType.Unauthorized:
      return TriggerCredentialType.Unauthorized
  }
  return TriggerCredentialType.Unauthorized
}

const normalizeTriggerSubscription = (
  subscription: GeneratedTriggerSubscription,
): TriggerSubscription => {
  return {
    id: subscription.id,
    name: subscription.name,
    provider: subscription.provider,
    credential_type: normalizeCredentialType(subscription.credential_type),
    credentials: subscription.credentials,
    endpoint: subscription.endpoint,
    parameters: subscription.parameters,
    properties: subscription.properties,
    workflows_in_use: subscription.workflows_in_use,
  }
}

const normalizeTriggerSubscriptionBuilder = (
  builder: GeneratedSubscriptionBuilder,
): TriggerSubscriptionBuilder => {
  return {
    id: builder.id,
    name: builder.name,
    provider: builder.provider,
    credential_type: normalizeCredentialType(builder.credential_type),
    credentials: builder.credentials,
    endpoint: builder.endpoint,
    parameters: builder.parameters,
    properties: builder.properties,
    workflows_in_use: 0,
  }
}

const normalizeStringRecord = (record: Record<string, unknown>) => {
  return Object.fromEntries(Object.entries(record).map(([key, value]) => [key, getString(value)]))
}

const normalizeTriggerOAuthConfig = (config: GeneratedTriggerOAuthConfig): TriggerOAuthConfig => {
  const params = normalizeStringRecord(config.params)

  return {
    configured: config.configured,
    custom_configured: config.custom_configured,
    custom_enabled: config.custom_enabled,
    redirect_uri: config.redirect_uri,
    oauth_client_schema: config.oauth_client_schema.map(normalizeProviderConfig),
    params: {
      ...params,
      client_id: params.client_id ?? '',
      client_secret: params.client_secret ?? '',
    },
    system_configured: config.system_configured,
  }
}

const normalizeDynamicOptionLabel = (label: unknown, fallback: string) => {
  if (typeof label === 'string') return label

  return normalizeI18nObject(label, fallback)
}

const normalizeDynamicOption = (option: unknown): FormOption | null => {
  if (!option || typeof option !== 'object') return null

  const value = getObjectString(option, 'value')
  if (!value) return null

  const label = Object.entries(option).find(([key]) => key === 'label')?.[1]
  const icon = getObjectString(option, 'icon')
  const normalizedOption: FormOption = {
    label: normalizeDynamicOptionLabel(label, value),
    value,
  }

  if (icon) normalizedOption.icon = icon

  return normalizedOption
}

const isFormOption = (option: FormOption | null): option is FormOption => {
  return option !== null
}

const normalizeDynamicOptionsResponse = (response: {
  options: unknown
}): { options: FormOption[] } => {
  return {
    options: Array.isArray(response.options)
      ? response.options.map(normalizeDynamicOption).filter(isFormOption)
      : [],
  }
}

const normalizeLogHeaders = (headers: unknown) => {
  return {
    Host: getObjectString(headers, 'Host'),
    'User-Agent': getObjectString(headers, 'User-Agent'),
    'Content-Length': getObjectString(headers, 'Content-Length'),
    Accept: getObjectString(headers, 'Accept'),
    'Content-Type': getObjectString(headers, 'Content-Type'),
    'X-Forwarded-For': getObjectString(headers, 'X-Forwarded-For'),
    'X-Forwarded-Host': getObjectString(headers, 'X-Forwarded-Host'),
    'X-Forwarded-Proto': getObjectString(headers, 'X-Forwarded-Proto'),
    'X-Github-Delivery': getObjectString(headers, 'X-Github-Delivery'),
    'X-Github-Event': getObjectString(headers, 'X-Github-Event'),
    'X-Github-Hook-Id': getObjectString(headers, 'X-Github-Hook-Id'),
    'X-Github-Hook-Installation-Target-Id': getObjectString(
      headers,
      'X-Github-Hook-Installation-Target-Id',
    ),
    'X-Github-Hook-Installation-Target-Type': getObjectString(
      headers,
      'X-Github-Hook-Installation-Target-Type',
    ),
    'Accept-Encoding': getObjectString(headers, 'Accept-Encoding'),
  }
}

const normalizeResponseHeaders = (headers: unknown) => {
  return {
    'Content-Type': getObjectString(headers, 'Content-Type'),
    'Content-Length': getObjectString(headers, 'Content-Length'),
  }
}

const normalizeTriggerLog = (log: GeneratedRequestLog): TriggerLogEntity => {
  return {
    id: log.id,
    endpoint: log.endpoint,
    created_at: log.created_at,
    request: {
      method: getString(log.request.method),
      url: getString(log.request.url),
      headers: normalizeLogHeaders(log.request.headers),
      data: getString(log.request.data),
    },
    response: {
      status_code: getNumber(log.response.status_code) ?? 0,
      headers: normalizeResponseHeaders(log.response.headers),
      data: getString(log.response.data),
    },
  }
}

export const convertToTriggerWithProvider = (
  provider: TriggerProviderApiEntity,
): TriggerWithProvider => {
  return {
    id: provider.plugin_id || provider.name,
    name: provider.name,
    author: provider.author,
    description: provider.description,
    icon: provider.icon || '',
    icon_dark: provider.icon_dark || '',
    label: provider.label,
    type: CollectionType.trigger,
    team_credentials: {},
    is_team_authorization: false,
    allow_delete: false,
    labels: provider.tags || [],
    plugin_id: provider.plugin_id,
    plugin_unique_identifier: provider.plugin_unique_identifier || '',
    events: provider.events.map((event) => ({
      name: event.name,
      author: provider.author,
      label: event.identity.label,
      description: event.description,
      parameters: event.parameters.map((param) => ({
        name: param.name,
        label: param.label,
        human_description: param.description || param.label,
        type: param.type,
        form: param.type,
        llm_description: JSON.stringify(param.description || {}),
        required: param.required || false,
        default: param.default ?? '',
        options:
          param.options?.map((option) => ({
            label: option.label,
            value: option.value,
          })) || [],
        multiple: param.multiple || false,
      })),
      labels: provider.tags || [],
      output_schema: event.output_schema || {},
    })),
    subscription_constructor: provider.subscription_constructor,
    subscription_schema: provider.subscription_schema,
    supported_creation_methods: provider.supported_creation_methods,
    meta: {
      version: '1.0',
    },
  }
}

const normalizeTriggerPlugins = (providers: GeneratedTriggerProvider[]): TriggerWithProvider[] => {
  return providers.map(normalizeTriggerProvider).map(convertToTriggerWithProvider)
}

const normalizeTriggerSubscriptions = (
  subscriptions: GeneratedTriggerSubscription[],
): TriggerSubscription[] => {
  return subscriptions.map(normalizeTriggerSubscription)
}

const normalizeTriggerLogsResponse = (response: {
  logs: GeneratedRequestLog[]
}): { logs: TriggerLogEntity[] } => {
  return {
    logs: response.logs.map(normalizeTriggerLog),
  }
}

export function allTriggerPluginsQueryOptions(enabled = true) {
  return consoleQuery.workspaces.current.triggers.get.queryOptions({
    input: {},
    select: normalizeTriggerPlugins,
    enabled,
  })
}

// ===== Trigger Subscriptions Management =====

export function triggerProviderInfoQueryOptions(provider: string, enabled = true) {
  return consoleQuery.workspaces.current.triggerProvider.byProvider.info.get.queryOptions({
    input: { params: { provider } },
    select: normalizeTriggerProvider,
    enabled: enabled && !!provider,
  })
}

export function triggerSubscriptionsQueryOptions(provider: string, enabled = true) {
  return consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.list.get.queryOptions(
    {
      input: { params: { provider } },
      select: normalizeTriggerSubscriptions,
      enabled: enabled && !!provider,
    },
  )
}

export function createTriggerSubscriptionBuilderMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.builder.create.post.mutationKey(),
    mutationFn: (payload: { provider: string; credential_type?: string }) => {
      const { provider, ...body } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.builder.create
        .post({
          params: { provider },
          body,
        })
        .then((response) => ({
          subscription_builder: normalizeTriggerSubscriptionBuilder(response.subscription_builder),
        }))
    },
  })
}

export function updateTriggerSubscriptionBuilderMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.builder.update.bySubscriptionBuilderId.post.mutationKey(),
    mutationFn: (payload: {
      provider: string
      subscriptionBuilderId: string
      name?: string
      properties?: Record<string, unknown>
      parameters?: Record<string, unknown>
      credentials?: Record<string, CredentialValue>
    }) => {
      const { provider, subscriptionBuilderId, ...body } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.builder.update.bySubscriptionBuilderId
        .post({
          params: { provider, subscription_builder_id: subscriptionBuilderId },
          body,
        })
        .then(normalizeTriggerSubscriptionBuilder)
    },
  })
}

export function verifyAndUpdateTriggerSubscriptionBuilderMutationOptions() {
  return mutationOptions({
    meta: { errorToast: false },
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.builder.verifyAndUpdate.bySubscriptionBuilderId.post.mutationKey(),
    mutationFn: (payload: {
      provider: string
      subscriptionBuilderId: string
      credentials?: Record<string, CredentialValue>
    }) => {
      const { provider, subscriptionBuilderId, credentials } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.builder.verifyAndUpdate.bySubscriptionBuilderId.post(
        {
          params: { provider, subscription_builder_id: subscriptionBuilderId },
          body: credentials === undefined ? {} : { credentials },
        },
      )
    },
  })
}

export function verifyTriggerSubscriptionMutationOptions() {
  return mutationOptions({
    meta: { errorToast: false },
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.verify.bySubscriptionId.post.mutationKey(),
    mutationFn: (payload: {
      provider: string
      subscriptionId: string
      credentials?: Record<string, CredentialValue>
    }) => {
      const { provider, subscriptionId, credentials } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.verify.bySubscriptionId.post(
        {
          params: { provider, subscription_id: subscriptionId },
          body: { credentials: credentials ?? {} },
        },
      )
    },
  })
}

export type BuildTriggerSubscriptionPayload = {
  provider: string
  subscriptionBuilderId: string
  name?: string
  parameters?: Record<string, unknown>
}

export function buildTriggerSubscriptionMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.builder.build.bySubscriptionBuilderId.post.mutationKey(),
    mutationFn: (payload: BuildTriggerSubscriptionPayload) => {
      const { provider, subscriptionBuilderId, ...body } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.builder.build.bySubscriptionBuilderId.post(
        {
          params: { provider, subscription_builder_id: subscriptionBuilderId },
          body,
        },
      )
    },
  })
}

export function deleteTriggerSubscriptionMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post.mutationKey(),
    mutationFn: (subscriptionId: string) => {
      return consoleClient.workspaces.current.triggerProvider.bySubscriptionId.subscriptions.delete.post(
        {
          params: { subscription_id: subscriptionId },
        },
      )
    },
  })
}

type UpdateTriggerSubscriptionPayload = {
  subscriptionId: string
  name?: string
  properties?: Record<string, unknown>
  parameters?: Record<string, unknown>
  credentials?: Record<string, CredentialValue>
}

export function updateTriggerSubscriptionMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.bySubscriptionId.subscriptions.update.post.mutationKey(),
    mutationFn: (payload: UpdateTriggerSubscriptionPayload) => {
      const { subscriptionId, ...body } = payload
      return consoleClient.workspaces.current.triggerProvider.bySubscriptionId.subscriptions.update.post(
        {
          params: { subscription_id: subscriptionId },
          body,
        },
      )
    },
  })
}

export function triggerSubscriptionBuilderLogsQueryOptions(
  provider: string,
  subscriptionBuilderId: string,
  enabled = true,
) {
  return consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.builder.logs.bySubscriptionBuilderId.get.queryOptions(
    {
      input: { params: { provider, subscription_builder_id: subscriptionBuilderId } },
      select: normalizeTriggerLogsResponse,
      enabled: enabled && !!provider && !!subscriptionBuilderId,
    },
  )
}

// ===== OAuth Management =====
export function triggerOAuthConfigQueryOptions(provider: string, enabled = true) {
  return consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.get.queryOptions({
    input: { params: { provider } },
    select: normalizeTriggerOAuthConfig,
    enabled: enabled && !!provider,
  })
}

export type ConfigureTriggerOAuthPayload = {
  provider: string
  client_params?: TriggerOAuthClientParams
  enabled: boolean
}

export function configureTriggerOAuthMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.post.mutationKey(),
    mutationFn: (payload: ConfigureTriggerOAuthPayload) => {
      const { provider, ...body } = payload
      return consoleClient.workspaces.current.triggerProvider.byProvider.oauth.client.post({
        params: { provider },
        body,
      })
    },
  })
}

export function deleteTriggerOAuthMutationOptions() {
  return mutationOptions({
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.oauth.client.delete.mutationKey(),
    mutationFn: (provider: string) => {
      return consoleClient.workspaces.current.triggerProvider.byProvider.oauth.client.delete({
        params: { provider },
      })
    },
  })
}

export function initiateTriggerOAuthMutationOptions() {
  return mutationOptions({
    meta: { errorToast: false },
    mutationKey:
      consoleQuery.workspaces.current.triggerProvider.byProvider.subscriptions.oauth.authorize.get.mutationKey(),
    mutationFn: async (provider: string) => {
      const response =
        await consoleClient.workspaces.current.triggerProvider.byProvider.subscriptions.oauth.authorize.get(
          {
            params: { provider },
          },
        )
      return {
        authorization_url: response.authorization_url,
        subscription_builder: normalizeTriggerSubscriptionBuilder(response.subscription_builder),
      }
    },
  })
}

// ===== Dynamic Options Support =====
type TriggerPluginDynamicOptionsPayload = {
  plugin_id: string
  provider: string
  action: string
  parameter: string
  credential_id: string
  credentials?: Record<string, CredentialValue>
  extra?: Record<string, unknown>
}

export function triggerPluginDynamicOptionsQueryOptions(
  payload: TriggerPluginDynamicOptionsPayload,
  enabled = true,
) {
  const isEnabled =
    enabled &&
    !!payload.plugin_id &&
    !!payload.provider &&
    !!payload.action &&
    !!payload.parameter &&
    !!payload.credential_id

  if (payload.credentials) {
    return consoleQuery.workspaces.current.plugin.parameters.dynamicOptionsWithCredentials.post.queryOptions(
      {
        input: {
          body: {
            action: payload.action,
            credential_id: payload.credential_id,
            credentials: payload.credentials,
            parameter: payload.parameter,
            plugin_id: payload.plugin_id,
            provider: payload.provider,
          },
        },
        meta: { errorToast: false },
        select: normalizeDynamicOptionsResponse,
        enabled: isEnabled,
        retry: 0,
      },
    )
  }

  return consoleQuery.workspaces.current.plugin.parameters.dynamicOptions.get.queryOptions({
    input: {
      query: {
        action: payload.action,
        credential_id: payload.credential_id,
        parameter: payload.parameter,
        plugin_id: payload.plugin_id,
        provider: payload.provider,
        provider_type: 'trigger',
      },
    },
    meta: { errorToast: false },
    select: normalizeDynamicOptionsResponse,
    enabled: isEnabled,
    retry: 0,
  })
}
