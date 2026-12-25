import type { DatasourceProviderAuthListResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { InstalledSourceProviderOption, SourceProviderOption } from '../setup/provider-options'
import type { NewKnowledgeSourceDraft, NewKnowledgeSourceType } from '../setup/source-draft'
import type { SourceConnection as Connection, SourceProvider as Provider } from '../source-models'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SecretInput } from '@/app/components/base/secret-input'
import { buildIntegrationPath } from '@/app/components/integrations/routes'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { newKnowledgeDetailPath } from '../../routes'
import { useKnowledgeSpacePermission } from '../../space/context'
import {
  findSourceProviderConnection,
  isManagedSourceProviderFieldName,
  sourceConnectionMatchesDatasource,
  sourceConnectionStatusRank,
  sourceProviderUsesManagedConfiguration,
} from '../connections/model'
import {
  SourceProviderIcon,
  SourceProviderSelector,
  SourceSyncPolicyField,
  SourceTypeSelector,
} from '../setup/fields'
import {
  discoverSourceProviderOptions,
  sourceDraftForProviderOption,
  sourceProviderOptionForDraft,
} from '../setup/provider-options'
import {
  createNewKnowledgeSourceDraft,
  newKnowledgeSourceDraftStorageKey,
  parseNewKnowledgeSourceDraft,
} from '../setup/source-draft'
import {
  sourceConnectionFromApi,
  sourceConnectionListFromApi,
  sourceProviderListFromApi,
} from '../source-models'
import { ConnectedSourceWorkflow } from './connected-source-workflow'
import { WebsiteCrawlPreview } from './website-crawl-preview'

type ProviderField = Provider['configuration'][number]
type ConnectionAuthKind = 'api-key' | 'endpoint'
type SourceType = NewKnowledgeSourceType

const CONNECTION_PAGE_SIZE = 200
const WEBSITE_SOURCE_PROVIDER_ID = 'plugin-daemon-website'
function humanizeFieldName(name: string) {
  return name
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[-_]+/g, ' ')
    .replace(/^./, (character) => character.toUpperCase())
}

function fieldValue(value: string, type: ProviderField['type']) {
  if (type === 'boolean') return value === 'true'
  if (type === 'integer') return Number.parseInt(value, 10)
  return value.trim()
}

function websiteProviderIntegrationPath(provider?: SourceProviderOption) {
  const base = buildIntegrationPath('data-source')
  if (!provider) return base
  const query = new URLSearchParams({ 'package-ids': JSON.stringify([provider.packageId]) })
  return `${base}?${query.toString()}`
}

function findWebsiteSourceProvider(providers: Provider[]) {
  return providers.find((provider) => provider.id === WEBSITE_SOURCE_PROVIDER_ID)
}

type WebsiteDatasourceProvider = InstalledSourceProviderOption

function findDatasourceAuth(
  providers: DatasourceProviderAuthListResponse['result'],
  datasourceProvider: WebsiteDatasourceProvider | undefined,
) {
  if (!datasourceProvider) return undefined
  return providers.find(
    (provider) =>
      provider.plugin_id === datasourceProvider.plugin.plugin_id &&
      provider.provider === datasourceProvider.plugin.provider,
  )
}

function findDatasourceCredential(
  providers: DatasourceProviderAuthListResponse['result'],
  datasourceProvider: WebsiteDatasourceProvider | undefined,
) {
  const provider = findDatasourceAuth(providers, datasourceProvider)
  return (
    provider?.credentials_list.find((credential) => credential.is_default) ??
    provider?.credentials_list[0]
  )
}

function websiteDatasourceConfiguration(
  datasourceProvider: WebsiteDatasourceProvider,
  credentialId?: string,
) {
  return {
    ...(credentialId ? { credentialId } : {}),
    datasource: datasourceProvider.datasource.identity.name,
    pluginId: datasourceProvider.plugin.plugin_id,
    provider: datasourceProvider.plugin.provider,
    providerKind: 'website',
  }
}

function findConnectionById(connections: Connection[], connectionId: string) {
  return connections
    .filter((connection) => connection.id === connectionId)
    .sort(
      (left, right) =>
        right.version - left.version ||
        right.updatedAt.localeCompare(left.updatedAt) ||
        sourceConnectionStatusRank(left.status) - sourceConnectionStatusRank(right.status),
    )[0]
}

function normalizeSourceType(value: string | null): SourceType {
  if (value === 'onlineDocuments' || value === 'onlineDrive') return value
  return 'websiteCrawl'
}

function isDifyManagedProvider(provider: Provider) {
  return sourceProviderUsesManagedConfiguration(provider.configuration)
}

function getSupportedAuthKinds(provider: Provider, credentialId?: string) {
  if (isDifyManagedProvider(provider))
    return credentialId && provider.authKinds.includes('endpoint')
      ? (['endpoint'] satisfies ConnectionAuthKind[])
      : []

  const fields = provider.configuration.filter(
    (field) => !isManagedSourceProviderFieldName(field.name),
  )
  const supported: ConnectionAuthKind[] = []
  if (provider.authKinds.includes('api-key') && fields.some((field) => field.secret))
    supported.push('api-key')
  if (
    provider.authKinds.includes('endpoint') &&
    fields.some((field) => !field.secret && field.format === 'uri')
  )
    supported.push('endpoint')
  return supported
}

function ProviderFieldControl({
  field,
  setValues,
  values,
}: {
  field: ProviderField
  setValues: React.Dispatch<React.SetStateAction<Record<string, string>>>
  values: Record<string, string>
}) {
  const { t } = useTranslation(['knowledgeSources'])
  const generatedId = useId()
  const descriptionId = field.description ? `${generatedId}-description` : undefined
  const label = humanizeFieldName(field.name)
  const value = values[field.name] ?? ''
  const setValue = (nextValue: string) =>
    setValues((current) => ({ ...current, [field.name]: nextValue }))

  return (
    <Field name={field.name} className="gap-1.5">
      {field.type === 'boolean' ? (
        <Select<'true' | 'false' | null>
          name={field.name}
          required={field.required}
          value={value === 'true' || value === 'false' ? value : null}
          onValueChange={(nextValue) => setValue(nextValue ?? '')}
        >
          <SelectLabel>
            {label}
            {field.required && <span className="ms-0.5 text-text-destructive">*</span>}
          </SelectLabel>
          <SelectTrigger aria-describedby={descriptionId} size="lg">
            <SelectValue>
              {value === 'true'
                ? t(($) => $.booleanTrue, { ns: 'knowledgeSources' })
                : value === 'false'
                  ? t(($) => $.booleanFalse, { ns: 'knowledgeSources' })
                  : '—'}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={null}>
              <SelectItemText>—</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
            <SelectItem value="true">
              <SelectItemText>{t(($) => $.booleanTrue, { ns: 'knowledgeSources' })}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
            <SelectItem value="false">
              <SelectItemText>
                {t(($) => $.booleanFalse, { ns: 'knowledgeSources' })}
              </SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          </SelectContent>
        </Select>
      ) : (
        <>
          <FieldLabel>
            {label}
            {field.required && <span className="ms-0.5 text-text-destructive">*</span>}
          </FieldLabel>
          {field.secret ? (
            <SecretInput
              aria-describedby={descriptionId}
              required={field.required}
              value={value}
              onValueChange={setValue}
            />
          ) : (
            <Input
              aria-describedby={descriptionId}
              required={field.required}
              value={value}
              type={field.type === 'integer' ? 'number' : field.format === 'uri' ? 'url' : 'text'}
              inputMode={field.format === 'uri' ? 'url' : undefined}
              autoComplete="off"
              onValueChange={setValue}
            />
          )}
        </>
      )}
      {field.description && (
        <FieldDescription id={descriptionId}>{field.description}</FieldDescription>
      )}
    </Field>
  )
}

function ConnectionForm({
  datasourceProvider,
  knowledgeSpaceId,
  onConnected,
  onReconcile,
  provider,
  providerName,
  credentialId,
}: {
  datasourceProvider: WebsiteDatasourceProvider
  knowledgeSpaceId: string
  onConnected: (connection: Connection) => void
  onReconcile: () => Promise<Connection | undefined>
  provider: Provider
  providerName: string
  credentialId?: string
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources'])
  const describeRequestError = useRequestErrorDescriber()
  const connectButtonLabelId = useId()
  const supportedAuthKinds = getSupportedAuthKinds(provider, credentialId)
  const [authKind, setAuthKind] = useState<ConnectionAuthKind>(supportedAuthKinds[0] ?? 'api-key')
  const [configuration, setConfiguration] = useState<Record<string, string>>({})
  const [credentials, setCredentials] = useState<Record<string, string>>({})
  const [error, setError] = useState<{ error?: unknown } | false>(false)
  const [pending, setPending] = useState(false)
  const { mutateAsync: createConnection } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.post.mutationOptions({
      // A failed connection is reconciled first and then shown next to the connect button.
      meta: { errorToast: false },
    }),
  )
  const configurableFields = provider.configuration.filter(
    (field) => !isManagedSourceProviderFieldName(field.name),
  )
  const visibleFields = configurableFields.filter(
    (field) => authKind === 'api-key' || (!field.secret && field.format === 'uri'),
  )
  const changeAuthKind = (nextAuthKind: ConnectionAuthKind) => {
    if (nextAuthKind !== authKind) setCredentials({})
    setAuthKind(nextAuthKind)
  }

  const handleSubmit = async () => {
    if (pending) return

    const missingRequiredField = visibleFields.some((field) => {
      const values = field.secret ? credentials : configuration
      return field.required && !values[field.name]?.trim()
    })
    if (missingRequiredField) return

    setError(false)
    setPending(true)
    await runWithCleanup(
      async () => {
        try {
          const fixedValues: Record<string, string> = {
            ...websiteDatasourceConfiguration(datasourceProvider, credentialId),
          }
          const fixedConfiguration = Object.fromEntries(
            provider.configuration
              .filter((field) => isManagedSourceProviderFieldName(field.name))
              .flatMap((field) => {
                const value = fixedValues[field.name]
                return value === undefined ? [] : ([[field.name, value]] as const)
              }),
          )
          const safeConfiguration = {
            ...fixedConfiguration,
            ...Object.fromEntries(
              visibleFields
                .filter((field) => !field.secret && configuration[field.name]?.trim())
                .map((field) => [
                  field.name,
                  fieldValue(configuration[field.name] ?? '', field.type),
                ]),
            ),
          }
          const secretCredentials = Object.fromEntries(
            visibleFields
              .filter((field) => field.secret && credentials[field.name]?.trim())
              .map((field) => [field.name, fieldValue(credentials[field.name] ?? '', field.type)]),
          )
          const createdConnection = sourceConnectionFromApi(
            await createConnection({
              body: {
                authKind,
                configuration: safeConfiguration,
                credentials: secretCredentials,
                name: providerName,
                providerId: provider.id,
              },
              params: { control_space_id: knowledgeSpaceId },
            }),
          )
          setCredentials({})
          onConnected(createdConnection)
        } catch (connectionError) {
          setCredentials({})
          let reconciledConnection: Connection | undefined
          try {
            reconciledConnection = await onReconcile()
          } catch {
            reconciledConnection = undefined
          }
          if (!reconciledConnection) setError({ error: connectionError })
        }
      },
      () => {
        setPending(false)
      },
    )
  }

  return (
    <Form className="rounded-xl bg-background-section p-4" onFormSubmit={() => void handleSubmit()}>
      {supportedAuthKinds.length > 1 && (
        <Fieldset className="mb-4">
          <FieldsetLegend className="mb-1.5 system-xs-medium">
            {t(($) => $.authenticationMethod, { ns: 'knowledgeSources' })}
          </FieldsetLegend>
          <RadioGroup<ConnectionAuthKind>
            name="auth-kind"
            value={authKind}
            onValueChange={changeAuthKind}
          >
            {supportedAuthKinds.map((kind) => (
              <label
                key={kind}
                className="flex items-center gap-1.5 system-xs-regular text-text-secondary"
              >
                <Radio<ConnectionAuthKind> value={kind} />
                {t(($) => $[`authKind.${kind}`])}
              </label>
            ))}
          </RadioGroup>
        </Fieldset>
      )}
      <div className="space-y-3">
        {visibleFields.map((field) => (
          <ProviderFieldControl
            key={field.name}
            field={field}
            values={field.secret ? credentials : configuration}
            setValues={field.secret ? setCredentials : setConfiguration}
          />
        ))}
      </div>
      {error && (
        <p role="alert" className="mt-3 system-xs-regular text-text-destructive">
          {describeRequestError(
            error.error,
            t(($) => $.connectionFailed, { ns: 'knowledgeSources', provider: providerName }),
          )}
        </p>
      )}
      <Button
        type="submit"
        variant="primary"
        className="mt-4"
        loading={pending}
        aria-labelledby={connectButtonLabelId}
      >
        <span id={connectButtonLabelId}>
          {pending
            ? t(($) => $.connectingProvider, { ns: 'knowledgeSources' })
            : t(($) => $.connectProvider, { ns: 'knowledgeSources', provider: providerName })}
        </span>
      </Button>
    </Form>
  )
}

function ManagedProviderConnection({
  credentialId,
  datasourceProvider,
  knowledgeSpaceId,
  onConnected,
  onReconcile,
  provider,
  providerName,
}: {
  credentialId: string
  datasourceProvider: WebsiteDatasourceProvider
  knowledgeSpaceId: string
  onConnected: (connection: Connection) => void
  onReconcile: () => Promise<Connection | undefined>
  provider: Provider
  providerName: string
}) {
  const { t } = useTranslation(['knowledgeSources'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState<{ error?: unknown } | false>(false)
  const { mutateAsync: createConnection } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.post.mutationOptions({
      // A failed connection is reconciled first and then shown in this panel.
      meta: { errorToast: false },
    }),
  )
  const requestRef = useRef<
    | {
        key: string
        promise: Promise<Connection | undefined>
      }
    | undefined
  >(undefined)
  const requestKey = `${provider.id}:${datasourceProvider.plugin.plugin_id}:${datasourceProvider.datasource.identity.name}:${credentialId}:${attempt}`

  useEffect(() => {
    if (requestRef.current?.key !== requestKey) {
      requestRef.current = {
        key: requestKey,
        promise: (async () => {
          try {
            return sourceConnectionFromApi(
              await createConnection({
                body: {
                  authKind: 'endpoint',
                  configuration: {
                    ...websiteDatasourceConfiguration(datasourceProvider, credentialId),
                  },
                  credentials: {},
                  name: providerName,
                  providerId: provider.id,
                },
                params: { control_space_id: knowledgeSpaceId },
              }),
            )
          } catch (error) {
            // A failed reconcile still reports the create request's own failure.
            const reconciled = await onReconcile().catch(() => undefined)
            if (reconciled) return reconciled
            throw error
          }
        })(),
      }
    }

    let subscribed = true
    void requestRef.current.promise
      .then((connection) => {
        if (!subscribed) return
        if (connection) onConnected(connection)
        else setError({})
      })
      .catch((error: unknown) => {
        if (subscribed) setError({ error })
      })
    return () => {
      subscribed = false
    }
  }, [
    createConnection,
    credentialId,
    datasourceProvider,
    knowledgeSpaceId,
    onConnected,
    onReconcile,
    provider.id,
    providerName,
    requestKey,
  ])

  return (
    <div className="flex min-h-40 flex-col items-center justify-center rounded-xl bg-background-section p-4 text-center">
      {error ? (
        <>
          <span aria-hidden className="i-ri-error-warning-line size-5 text-text-destructive" />
          <p role="alert" className="mt-2 system-sm-semibold text-text-primary">
            {describeRequestError(
              error.error,
              t(($) => $.connectionFailed, { ns: 'knowledgeSources', provider: providerName }),
            )}
          </p>
          <Button
            className="mt-3"
            onClick={() => {
              requestRef.current = undefined
              setError(false)
              setAttempt((current) => current + 1)
            }}
          >
            {tCommon(($) => $['operation.retry'])}
          </Button>
        </>
      ) : (
        <>
          <Spinner aria-label={tCommon(($) => $.loading)} />
          <p role="status" className="mt-3 system-xs-medium text-text-secondary">
            {t(($) => $.connectingProvider, { ns: 'knowledgeSources' })}
          </p>
        </>
      )}
    </div>
  )
}

function UnconfiguredProvider({
  datasourceProvider,
  knowledgeSpaceId,
  onConnected,
  onConfigureManagedProvider,
  onReconcile,
  provider,
  providerOption,
  providerName,
  credentialId,
}: {
  datasourceProvider: WebsiteDatasourceProvider
  knowledgeSpaceId: string
  onConnected: (connection: Connection) => void
  onConfigureManagedProvider: () => void
  onReconcile: () => Promise<Connection | undefined>
  provider: Provider
  providerOption: InstalledSourceProviderOption
  providerName: string
  credentialId?: string
}) {
  const { t } = useTranslation(['knowledgeSources'])
  const [configuring, setConfiguring] = useState(false)
  const difyManaged = isDifyManagedProvider(provider)

  if (difyManaged && credentialId)
    return (
      <ManagedProviderConnection
        credentialId={credentialId}
        datasourceProvider={datasourceProvider}
        knowledgeSpaceId={knowledgeSpaceId}
        onConnected={onConnected}
        onReconcile={onReconcile}
        provider={provider}
        providerName={providerName}
      />
    )

  if (configuring)
    return (
      <ConnectionForm
        datasourceProvider={datasourceProvider}
        knowledgeSpaceId={knowledgeSpaceId}
        onConnected={onConnected}
        onReconcile={onReconcile}
        provider={provider}
        providerName={providerName}
      />
    )

  return (
    <div className="flex min-h-44 flex-col items-start gap-2.5 rounded-xl bg-background-section p-4">
      <span className="flex size-9 items-center justify-center rounded-lg border border-divider-subtle bg-background-default">
        <SourceProviderIcon
          framed={false}
          fallbackIcon={providerOption.fallbackIcon}
          icon={
            providerOption.datasource.identity.icon ||
            providerOption.plugin.declaration.identity.icon
          }
        />
      </span>
      <h3 className="system-sm-semibold text-text-primary">
        {t(($) => $.providerNotConfigured, { ns: 'knowledgeSources', provider: providerName })}
      </h3>
      <p className="system-xs-regular text-text-tertiary">
        {t(($) => $.providerNotConfiguredDescription, {
          ns: 'knowledgeSources',
          provider: providerName,
        })}
      </p>
      <Button
        className="mt-auto"
        variant="primary"
        onClick={() => (difyManaged ? onConfigureManagedProvider() : setConfiguring(true))}
      >
        {t(($) => $.configureProvider, { ns: 'knowledgeSources', provider: providerName })}
      </Button>
    </div>
  )
}

function ConnectionProblem({
  connection,
  knowledgeSpaceId,
  onConnected,
  onReconcile,
  providerName,
}: {
  connection: Connection
  knowledgeSpaceId: string
  onConnected: (connection: Connection) => void
  onReconcile: () => Promise<Connection | undefined>
  providerName: string
}) {
  const { t } = useTranslation(['knowledgeSources'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const refreshButtonLabelId = useId()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<{ error?: unknown } | false>(false)
  const { mutateAsync: refreshConnection } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.byConnectionId.refresh.post.mutationOptions(
      // A failed refresh is reconciled first and then shown next to the retry button.
      { meta: { errorToast: false } },
    ),
  )

  const refresh = async () => {
    if (pending) return
    setPending(true)
    setError(false)
    await runWithCleanup(
      async () => {
        try {
          const refreshed = sourceConnectionFromApi(
            await refreshConnection({
              body: { expectedVersion: connection.version },
              params: {
                connection_id: connection.id,
                control_space_id: knowledgeSpaceId,
              },
            }),
          )
          onConnected(refreshed)
        } catch (refreshError) {
          // Reconciling picks up a refresh whose response was lost; a connection that recovered
          // replaces this panel, so the failure stays visible only while it still needs attention.
          await onReconcile().catch(() => undefined)
          setError({ error: refreshError })
        }
      },
      () => {
        setPending(false)
      },
    )
  }

  return (
    <div className="rounded-xl border border-components-option-card-option-border bg-background-section p-4">
      <h3 className="system-sm-semibold text-text-primary">
        {t(($) => $.connectionNeedsAttention, { ns: 'knowledgeSources', provider: providerName })}
      </h3>
      <p className="mt-1 system-xs-regular text-text-tertiary">
        {t(($) => $.connectionNeedsAttentionDescription, { ns: 'knowledgeSources' })}
      </p>
      {error && (
        <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
          {describeRequestError(
            error.error,
            t(($) => $.connectionRefreshFailed, { ns: 'knowledgeSources' }),
          )}
        </p>
      )}
      <Button
        className="mt-4"
        onClick={() => void refresh()}
        loading={pending}
        aria-labelledby={refreshButtonLabelId}
      >
        <span id={refreshButtonLabelId}>
          {pending
            ? t(($) => $.refreshingConnection, { ns: 'knowledgeSources' })
            : tCommon(($) => $['operation.retry'])}
        </span>
      </Button>
    </div>
  )
}

function ProvisioningConnection({
  onReconcile,
  providerName,
}: {
  onReconcile: () => Promise<Connection | undefined>
  providerName: string
}) {
  const { t } = useTranslation(['knowledgeSources'])
  const describeRequestError = useRequestErrorDescriber()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<{ error?: unknown }>()

  const refresh = async () => {
    if (pending) return
    setPending(true)
    setError(undefined)
    try {
      const reconciledConnection = await onReconcile()
      if (!reconciledConnection) setError({})
    } catch (error) {
      setError({ error })
    }

    setPending(false)
  }

  return (
    <div className="rounded-xl bg-background-section p-4">
      <p className="system-sm-semibold text-text-primary">
        {t(($) => $.connectionProvisioning, { ns: 'knowledgeSources', provider: providerName })}
      </p>
      {error && (
        <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
          {describeRequestError(
            error.error,
            t(($) => $.connectionRefreshFailed, { ns: 'knowledgeSources' }),
          )}
        </p>
      )}
      <Button className="mt-3" loading={pending} onClick={() => void refresh()}>
        {t(($) => $.refreshConnectionStatus, { ns: 'knowledgeSources' })}
      </Button>
    </div>
  )
}

type AddSourcePageProps = {
  initialSourceDraft?: NewKnowledgeSourceDraft
  initialSourceProvider?: string
  initialSourceType?: string
  knowledgeSpaceId: string
  sourceDraftKey?: string
}

export function AddSourcePage(props: AddSourcePageProps) {
  const navigate = useNavigate()
  const canManageSources = useKnowledgeSpacePermission('knowledge_space_document_write')
  const detailPath = newKnowledgeDetailPath(props.knowledgeSpaceId)

  useEffect(() => {
    if (!canManageSources) void navigate(detailPath, { replace: true })
  }, [canManageSources, detailPath, navigate])

  if (!canManageSources)
    return (
      <div className="flex min-h-80 min-w-0 flex-1 items-center justify-center">
        <LoadingPlaceholder />
      </div>
    )

  return <AddSourcePageContent {...props} />
}

function AddSourcePageContent({
  initialSourceDraft,
  initialSourceProvider,
  initialSourceType,
  knowledgeSpaceId,
  sourceDraftKey,
}: AddSourcePageProps) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources'])
  const describeRequestError = useRequestErrorDescriber()
  const navigate = useNavigate()
  const initialDraftRef = useRefWithInit<NewKnowledgeSourceDraft>(
    () =>
      initialSourceDraft ??
      createNewKnowledgeSourceDraft(
        normalizeSourceType(initialSourceType ?? null),
        initialSourceProvider,
      ),
  )
  const [sourceDraft, setSourceDraft] = useState<NewKnowledgeSourceDraft>(initialDraftRef.current)
  const [sourceDraftResolved, setSourceDraftResolved] = useState(!sourceDraftKey)
  const [websiteSetupLocked, setWebsiteSetupLocked] = useState(false)
  const sourceDraftsRef = useRef<
    Partial<Record<NewKnowledgeSourceDraft['sourceType'], NewKnowledgeSourceDraft>>
  >({ [sourceDraft.sourceType]: sourceDraft })
  const sourceType = sourceDraft.sourceType
  const websiteSourceSelected = sourceDraft.sourceType === 'websiteCrawl'
  const detailPath = newKnowledgeDetailPath(knowledgeSpaceId)
  const updateSourceDraft = (draft: NewKnowledgeSourceDraft) => {
    sourceDraftsRef.current[draft.sourceType] = draft
    setSourceDraft(draft)
  }

  useEffect(() => {
    if (!sourceDraftKey) return undefined
    let active = true
    globalThis.queueMicrotask(() => {
      if (!active) return
      let draft: NewKnowledgeSourceDraft | undefined
      try {
        const storageKey = newKnowledgeSourceDraftStorageKey(sourceDraftKey)
        const storedDraft = globalThis.sessionStorage.getItem(storageKey)
        if (storedDraft) draft = parseNewKnowledgeSourceDraft(storedDraft)
      } catch {
        // Continue without the optional draft when browser storage is unavailable.
      }
      if (active) {
        const nextDraft =
          draft ??
          createNewKnowledgeSourceDraft(
            normalizeSourceType(initialSourceType ?? null),
            initialSourceProvider,
          )
        sourceDraftsRef.current[nextDraft.sourceType] = nextDraft
        setSourceDraft(nextDraft)
        setSourceDraftResolved(true)
      }
    })
    return () => {
      active = false
    }
  }, [initialSourceProvider, initialSourceType, sourceDraftKey])
  const clearStoredSourceDraft = useCallback(() => {
    if (!sourceDraftKey) return
    try {
      globalThis.sessionStorage.removeItem(newKnowledgeSourceDraftStorageKey(sourceDraftKey))
    } catch {
      // The draft remains scoped to this browser session when storage cleanup is unavailable.
    }
  }, [sourceDraftKey])
  const providersQuery = useQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceProviders.get.queryOptions({
      // Failures, including a failed next page, are shown inline with a retry.
      meta: { errorToast: false },
      input: { params: { control_space_id: knowledgeSpaceId } },
      enabled: websiteSourceSelected,
      retry: false,
      select: sourceProviderListFromApi,
    }),
  )
  const datasourceAuthQuery = useQuery(
    consoleQuery.auth.plugin.datasource.defaultList.get.queryOptions({
      // Failures, including a failed next page, are shown inline with a retry.
      meta: { errorToast: false },
      enabled: websiteSourceSelected,
      retry: false,
    }),
  )
  const datasourcePluginsQuery = useQuery(
    consoleQuery.rag.pipelines.datasourcePlugins.get.queryOptions({
      enabled: websiteSourceSelected,
    }),
  )
  const connectionsQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.get.infiniteOptions({
      // Failures, including a failed next page, are shown inline with a retry.
      meta: { errorToast: false },
      enabled: websiteSourceSelected,
      input: (pageParam) => ({
        params: { control_space_id: knowledgeSpaceId },
        query: {
          limit: CONNECTION_PAGE_SIZE,
          ...(typeof pageParam === 'string' ? { cursor: pageParam } : {}),
        },
      }),
      getNextPageParam: (lastPage) => lastPage.next_cursor,
      initialPageParam: null as string | null,
      retry: false,
    }),
  )
  const provider = findWebsiteSourceProvider(providersQuery.data ?? [])
  const websiteProviderOptions = useMemo(
    () => discoverSourceProviderOptions('websiteCrawl', datasourcePluginsQuery.data ?? []),
    [datasourcePluginsQuery.data],
  )
  const websiteProviderOption = sourceProviderOptionForDraft(websiteProviderOptions, sourceDraft)
  const providerDraft = useMemo(
    () =>
      sourceDraft.sourceType === 'websiteCrawl' && websiteProviderOption
        ? sourceDraftForProviderOption(sourceDraft, websiteProviderOption)
        : sourceDraft,
    [sourceDraft, websiteProviderOption],
  )
  const websiteProviderName = websiteProviderOption?.label ?? providerDraft.provider
  const datasourceProvider = websiteProviderOption
  const datasourceProviders = datasourceAuthQuery.data?.result ?? []
  const datasourceCredential = findDatasourceCredential(datasourceProviders, datasourceProvider)
  const difyManagedProvider = provider ? isDifyManagedProvider(provider) : false
  const managedCredentialId = difyManagedProvider ? datasourceCredential?.id : undefined
  const datasourceIdentity = useMemo(
    () =>
      datasourceProvider
        ? websiteDatasourceConfiguration(datasourceProvider, managedCredentialId)
        : undefined,
    [datasourceProvider, managedCredentialId],
  )
  const remoteConnections =
    connectionsQuery.data?.pages.flatMap((page) => sourceConnectionListFromApi(page).items) ?? []
  const remoteConnection = findSourceProviderConnection(
    remoteConnections,
    provider?.id,
    datasourceIdentity,
  )
  const [connectionOverride, setConnectionOverride] = useState<Connection>()
  const matchingRemoteConnection = connectionOverride
    ? remoteConnections.find((candidate) => candidate.id === connectionOverride.id)
    : undefined
  const connection = useMemo(() => {
    const localConnection = connectionOverride
    if (
      !localConnection ||
      localConnection.providerId !== provider?.id ||
      !sourceConnectionMatchesDatasource(localConnection, datasourceIdentity)
    )
      return remoteConnection
    if (!matchingRemoteConnection) return localConnection
    if (matchingRemoteConnection.id === localConnection.id) {
      if (matchingRemoteConnection.version > localConnection.version)
        return matchingRemoteConnection
      if (matchingRemoteConnection.version < localConnection.version) return localConnection
      if (matchingRemoteConnection.updatedAt > localConnection.updatedAt)
        return matchingRemoteConnection
      if (matchingRemoteConnection.updatedAt < localConnection.updatedAt) return localConnection
      if (
        sourceConnectionStatusRank(matchingRemoteConnection.status) <
        sourceConnectionStatusRank(localConnection.status)
      )
        return matchingRemoteConnection
    }
    return localConnection
  }, [
    connectionOverride,
    datasourceIdentity,
    matchingRemoteConnection,
    provider?.id,
    remoteConnection,
  ])
  const activeConnection =
    connection?.status === 'active' &&
    (!difyManagedProvider || datasourceCredential?.id === connection.configuration.credentialId)
      ? connection
      : undefined
  const supportsDirectConnection = provider
    ? difyManagedProvider
      ? Boolean(datasourceProvider) && provider.authKinds.includes('endpoint')
      : getSupportedAuthKinds(provider).length > 0
    : false
  const {
    fetchNextPage: fetchNextConnectionPage,
    hasNextPage: hasNextConnectionPage,
    isFetchingNextPage: isFetchingNextConnectionPage,
    refetch: refetchConnections,
  } = connectionsQuery
  const { refetch: refetchProviders } = providersQuery
  const { refetch: refetchDatasourceAuth } = datasourceAuthQuery
  const { refetch: refetchDatasourcePlugins } = datasourcePluginsQuery

  useEffect(() => {
    if (!websiteSourceSelected) return
    const refetch = () => {
      void Promise.all([
        refetchProviders(),
        refetchDatasourcePlugins(),
        refetchDatasourceAuth(),
        refetchConnections(),
      ])
    }
    globalThis.addEventListener('focus', refetch)
    return () => globalThis.removeEventListener('focus', refetch)
  }, [
    refetchConnections,
    refetchDatasourceAuth,
    refetchDatasourcePlugins,
    refetchProviders,
    websiteSourceSelected,
  ])

  useEffect(() => {
    if (
      websiteSourceSelected &&
      hasNextConnectionPage &&
      !isFetchingNextConnectionPage &&
      !connectionsQuery.isFetchNextPageError
    )
      void fetchNextConnectionPage()
  }, [
    connectionsQuery.isFetchNextPageError,
    fetchNextConnectionPage,
    hasNextConnectionPage,
    isFetchingNextConnectionPage,
    websiteSourceSelected,
  ])

  const rememberConnection = setConnectionOverride

  const reconcileConnection = useCallback(async () => {
    if (connection) setConnectionOverride(connection)
    const refreshed = await refetchConnections()
    if (refreshed.error) throw refreshed.error
    const refreshedConnections =
      refreshed.data?.pages.flatMap((page) => sourceConnectionListFromApi(page).items) ?? []
    const refreshedCurrentConnection = connection
      ? findConnectionById(refreshedConnections, connection.id)
      : undefined
    const updatedConnection = connection
      ? refreshedCurrentConnection
        ? findConnectionById([connection, refreshedCurrentConnection], connection.id)
        : undefined
      : findSourceProviderConnection(refreshedConnections, provider?.id, datasourceIdentity)
    if (updatedConnection) setConnectionOverride(updatedConnection)
    return updatedConnection
  }, [connection, datasourceIdentity, provider?.id, refetchConnections, setConnectionOverride])

  const loadingConnections =
    connectionsQuery.isPending ||
    (!connectionsQuery.isFetchNextPageError &&
      (connectionsQuery.hasNextPage || connectionsQuery.isFetchingNextPage))
  const queryError =
    providersQuery.error ||
    datasourcePluginsQuery.error ||
    // A failed refresh keeps the loaded connections; the action that refreshed reports it.
    (connectionsQuery.error && !connectionsQuery.data) ||
    connectionsQuery.isFetchNextPageError ||
    (difyManagedProvider ? datasourceAuthQuery.error : null)
  const websiteReady = Boolean(
    websiteSourceSelected &&
    !queryError &&
    Boolean(datasourceProvider) &&
    provider?.available &&
    supportsDirectConnection &&
    activeConnection,
  )
  const websitePreviewReady = sourceDraftResolved && websiteReady
  const requestExit = () => {
    clearStoredSourceDraft()
    void navigate(detailPath, { replace: true })
  }

  if (
    !sourceDraftResolved ||
    (websiteSourceSelected &&
      (providersQuery.isPending ||
        datasourcePluginsQuery.isPending ||
        datasourceAuthQuery.isPending ||
        loadingConnections))
  )
    return (
      <div className="flex min-h-0 min-w-0 flex-1 items-center justify-center">
        <LoadingPlaceholder />
      </div>
    )

  return (
    <>
      <div className="h-full min-h-0 w-full min-w-0 flex-1 overflow-y-auto px-6 pt-3 pb-6 sm:pb-8">
        <header>
          <h2 className="system-xl-semibold text-text-primary">{t(($) => $.addSource)}</h2>
          <p className="mt-1 system-xs-regular text-text-tertiary">
            {t(($) => $.addSourceDescription, { ns: 'knowledgeSources' })}
          </p>
        </header>
        <div className="mt-4.5 flex w-full max-w-160 flex-col gap-4">
          <SourceTypeSelector
            disabled={websiteSetupLocked}
            value={sourceType}
            onChange={(value) => {
              sourceDraftsRef.current[providerDraft.sourceType] = providerDraft
              updateSourceDraft(
                sourceDraftsRef.current[value] ?? createNewKnowledgeSourceDraft(value),
              )
            }}
          />
          {providerDraft.sourceType === 'websiteCrawl' ? (
            <>
              <SourceProviderSelector
                disabled={websiteSetupLocked}
                options={websiteProviderOptions}
                providerKey={websiteProviderOption?.key ?? ''}
                showEmptyState={!queryError && websiteProviderOptions.length === 0}
                onChange={(providerKey) => {
                  const nextProvider = websiteProviderOptions.find(
                    (option) => option.key === providerKey,
                  )
                  if (!nextProvider) return
                  updateSourceDraft(sourceDraftForProviderOption(providerDraft, nextProvider))
                }}
              />
              {queryError ? (
                <div className="rounded-xl bg-background-section p-4">
                  <p className="system-sm-semibold text-text-primary">
                    {describeRequestError(
                      queryError === true ? connectionsQuery.error : queryError,
                      t(($) => $.providerLoadFailed),
                    )}
                  </p>
                  <Button
                    className="mt-3"
                    onClick={() =>
                      void Promise.all([
                        providersQuery.refetch(),
                        datasourcePluginsQuery.refetch(),
                        datasourceAuthQuery.refetch(),
                        connectionsQuery.refetch(),
                      ])
                    }
                  >
                    {t(($) => $.retryProviderLoad)}
                  </Button>
                </div>
              ) : websiteProviderOptions.length === 0 ? null : !datasourceProvider || !provider ? (
                <div className="rounded-xl bg-background-section p-4 system-sm-regular text-text-tertiary">
                  {t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
                </div>
              ) : !provider.available || !supportsDirectConnection ? (
                <div className="rounded-xl bg-background-section p-4">
                  <p className="system-sm-semibold text-text-primary">{websiteProviderName}</p>
                  <p className="mt-1 system-xs-regular text-text-tertiary">
                    {provider.unavailableReason ??
                      t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
                  </p>
                </div>
              ) : activeConnection && websitePreviewReady ? (
                <WebsiteCrawlPreview
                  key={`${datasourceProvider.key}:${activeConnection.id}`}
                  connection={activeConnection}
                  initialDraft={providerDraft}
                  knowledgeSpaceId={knowledgeSpaceId}
                  onDraftFinished={clearStoredSourceDraft}
                  onInteractionLockChange={setWebsiteSetupLocked}
                  providerName={websiteProviderName}
                  providerOption={datasourceProvider}
                  syncPolicyField={
                    <SourceSyncPolicyField
                      disabled={websiteSetupLocked}
                      draft={providerDraft}
                      size="md"
                      triggerClassName="w-full sm:w-75.25"
                      onDraftChange={updateSourceDraft}
                    />
                  }
                />
              ) : activeConnection ? (
                <div className="flex min-h-64 items-center justify-center">
                  <LoadingPlaceholder />
                </div>
              ) : connection?.status === 'provisioning' ? (
                <ProvisioningConnection
                  onReconcile={reconcileConnection}
                  providerName={websiteProviderName}
                />
              ) : connection && connection.status !== 'active' ? (
                <ConnectionProblem
                  connection={connection}
                  knowledgeSpaceId={knowledgeSpaceId}
                  onConnected={rememberConnection}
                  onReconcile={reconcileConnection}
                  providerName={websiteProviderName}
                />
              ) : (
                <UnconfiguredProvider
                  key={`${websiteProviderName}:${datasourceProvider.plugin.plugin_id}`}
                  credentialId={datasourceCredential?.id}
                  datasourceProvider={datasourceProvider}
                  knowledgeSpaceId={knowledgeSpaceId}
                  onConnected={rememberConnection}
                  onConfigureManagedProvider={() =>
                    globalThis.open(
                      websiteProviderIntegrationPath(websiteProviderOption),
                      '_blank',
                      'noopener,noreferrer',
                    )
                  }
                  onReconcile={reconcileConnection}
                  provider={provider}
                  providerOption={datasourceProvider}
                  providerName={websiteProviderName}
                />
              )}
            </>
          ) : (
            <ConnectedSourceWorkflow
              draft={providerDraft}
              knowledgeSpaceId={knowledgeSpaceId}
              onCompleted={() => {
                clearStoredSourceDraft()
                void navigate(detailPath, { replace: true })
              }}
              onDraftChange={(draft) => {
                updateSourceDraft(draft)
              }}
              onExit={requestExit}
            />
          )}
          {sourceType === 'websiteCrawl' && !websiteReady && (
            <SourceSyncPolicyField
              draft={providerDraft}
              size="md"
              triggerClassName="w-full sm:w-75.25"
              onDraftChange={updateSourceDraft}
            />
          )}
          {sourceType === 'websiteCrawl' && !websiteReady && (
            <div className="flex justify-end gap-2 border-t border-divider-subtle pt-5">
              <Button type="button" onClick={requestExit}>
                {t(($) => $.cancelAddSource, { ns: 'knowledgeSources' })}
              </Button>
              <span id="add-source-selection-requirement" className="sr-only">
                {t(($) => $.addSourceRequiresSelection, { ns: 'knowledgeSources' })}
              </span>
              <Button
                variant="primary"
                disabled
                aria-describedby="add-source-selection-requirement"
              >
                {t(($) => $.addSource)}
              </Button>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
