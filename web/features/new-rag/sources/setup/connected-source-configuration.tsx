import type { ReactNode } from 'react'
import type {
  ConnectedDraft,
  ConnectedInitialSource,
  ConnectedSourceConfigurationBinding,
  ConnectedSourceSelection,
  PreviewResource,
} from './connected-source-selection'
import type { InstalledSourceProviderOption } from './provider-options'
import type { NewKnowledgeSourceDraft } from './source-draft'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { connectedInitialSource } from './connected-source-selection'
import { DatasourceParameterForm } from './datasource-parameter-form'
import {
  datasourceParameterSchemas,
  invalidDatasourceParameters,
  missingRequiredDatasourceParameters,
  withDatasourceParameterDefaults,
} from './datasource-parameter-model'
import { SourceNameField, SourceSyncPolicyField } from './fields'
import { InitialGitHubTreePreview } from './initial-github-tree-preview'

type NextPageRequest = {
  bucket?: string
  depth: number
  nextPage: Record<string, unknown>
  parentKey?: string
  prefix?: string
}

const MAX_SELECTION = 200
const ROOT_PAGE_SCOPE = 'root'
const SELECTION_LIMIT_ID = 'create-connected-source-selection-limit'

function isDriveContainer(file: Extract<PreviewResource, { kind: 'file' }>['file']) {
  return /bucket|directory|folder|workspace/i.test(file.type)
}

function resourceName(resource: PreviewResource) {
  return resource.kind === 'document' ? resource.document.name : resource.file.name
}

function resourceIcon(resource: PreviewResource) {
  if (resource.kind === 'file' && isDriveContainer(resource.file))
    return 'i-ri-folder-3-fill text-text-warning'
  return resource.kind === 'document'
    ? 'i-ri-file-text-line text-text-tertiary'
    : 'i-ri-file-3-line text-text-tertiary'
}

type ConnectedSourceConfigurationProps = {
  disabled: boolean
  draft: ConnectedDraft
  previewBinding: ConnectedSourceConfigurationBinding
  providerOption: InstalledSourceProviderOption
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
  selection: ConnectedSourceSelection
  onSelectionChange: (selection: ConnectedSourceSelection) => void
}

export function ConnectedSourceConfiguration(props: ConnectedSourceConfigurationProps) {
  return <ConnectedSourceConfigurationFields {...props} />
}

export function ConnectedSourceEditForm({
  disabled,
  initialDraft,
  previewBinding,
  providerOption,
  onCancel,
  onSubmit,
}: {
  disabled: boolean
  initialDraft: ConnectedDraft
  previewBinding: ConnectedSourceConfigurationBinding
  providerOption: InstalledSourceProviderOption
  onCancel: () => void
  onSubmit: (source: ConnectedInitialSource) => Promise<boolean>
}) {
  const { t: tCommon } = useTranslation(['common'])
  const [draft, setDraft] = useState(initialDraft)

  return (
    <ConnectedSourceConfigurationFields
      disabled={disabled}
      draft={draft}
      previewBinding={previewBinding}
      providerOption={providerOption}
      renderBoundary={(initialSource, fields) => (
        <form
          onSubmit={(event) => {
            event.preventDefault()
            if (initialSource && !disabled) void onSubmit(initialSource)
          }}
        >
          {fields}
          <div className="mt-6 flex justify-end gap-2">
            <Button disabled={disabled} onClick={onCancel} type="button">
              {tCommon(($) => $['operation.cancel'])}
            </Button>
            <Button disabled={!initialSource} loading={disabled} type="submit" variant="primary">
              {tCommon(($) => $['operation.save'])}
            </Button>
          </div>
        </form>
      )}
      onDraftChange={(nextDraft) => {
        if (nextDraft.sourceType === 'onlineDocuments' || nextDraft.sourceType === 'onlineDrive')
          setDraft(nextDraft)
      }}
    />
  )
}

function ConnectedSourceConfigurationFields({
  disabled,
  draft,
  previewBinding,
  providerOption,
  renderBoundary,
  onDraftChange,
  selection,
  onSelectionChange,
}: {
  disabled: boolean
  draft: ConnectedDraft
  previewBinding: ConnectedSourceConfigurationBinding
  providerOption: InstalledSourceProviderOption
  renderBoundary?: (source: ConnectedInitialSource | undefined, fields: ReactNode) => ReactNode
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
  selection?: ConnectedSourceSelection
  onSelectionChange?: (selection: ConnectedSourceSelection) => void
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources'])
  const describeRequestError = useRequestErrorDescriber()
  const { credentialId, datasource, pluginId, provider } = previewBinding
  const [resources, setResources] = useState<PreviewResource[]>([])
  const [localSelection, setLocalSelection] = useState<ConnectedSourceSelection>([])
  const selectedResources = selection ?? localSelection
  const selected = new Set(selectedResources.map((resource) => resource.key))
  const updateSelection = (keys: Set<string>) => {
    const next = resources.filter((resource) => keys.has(resource.key))
    if (onSelectionChange) onSelectionChange(next)
    else setLocalSelection(next)
  }
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const [loading, setLoading] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<{ error: unknown } | false>(false)
  const [previewed, setPreviewed] = useState(false)
  const [nextPageRequests, setNextPageRequests] = useState<Map<string, NextPageRequest>>(
    () => new Map(),
  )
  // Every response belongs to the parameter session that issued it; parameter edits and fresh
  // previews start a new session so pending root or pagination responses are discarded.
  const previewSessionRef = useRef(0)
  const driveTransport = providerOption.providerType === 'online_drive'
  const githubTreePreview =
    providerOption.plugin.plugin_id === 'langgenius/github_datasource' &&
    providerOption.datasource.identity.name === 'github'
  const parameterSchemas = useMemo(
    () => datasourceParameterSchemas(providerOption.datasource),
    [providerOption.datasource],
  )
  const parameters = useMemo(
    () => withDatasourceParameterDefaults(parameterSchemas, draft.parameters),
    [draft.parameters, parameterSchemas],
  )
  const parametersValid =
    !missingRequiredDatasourceParameters(parameterSchemas, parameters).length &&
    !invalidDatasourceParameters(parameterSchemas, parameters).length
  const selectionAtLimit = selected.size >= MAX_SELECTION
  const selectableResources = useMemo(
    () =>
      resources.filter(
        (resource) => resource.kind === 'document' || !isDriveContainer(resource.file),
      ),
    [resources],
  )
  const visibleResources = useMemo(() => {
    const byKey = new Map(resources.map((resource) => [resource.key, resource]))
    return resources.filter((resource) => {
      let parentKey = resource.parentKey
      while (parentKey) {
        if (!expanded.has(parentKey)) return false
        parentKey = byKey.get(parentKey)?.parentKey
      }
      return true
    })
  }, [expanded, resources])

  const initialSource = connectedInitialSource(
    draft,
    previewBinding,
    parameters,
    selectedResources,
    driveTransport,
  )

  const requestPreview = useCallback(
    async ({
      append = false,
      bucket,
      depth = 0,
      nextPage,
      parentKey,
      prefix,
    }: {
      append?: boolean
      bucket?: string
      depth?: number
      nextPage?: Record<string, unknown>
      parentKey?: string
      prefix?: string
    } = {}) => {
      if (!parametersValid) return
      if (!append) {
        previewSessionRef.current += 1
        if (onSelectionChange) onSelectionChange([])
        else setLocalSelection([])
      }
      const session = previewSessionRef.current
      append ? setLoadingMore(true) : setLoading(true)
      setError(false)
      return await runWithCleanup(
        async () => {
          try {
            const response = await consoleClient.knowledgeFs.sourceProviderPreview.post({
              body: {
                credentialId,
                datasource,
                kind: driveTransport ? 'online_drive' : 'online_document',
                parameters: {
                  ...parameters,
                  ...(bucket ? { bucket } : {}),
                  ...(prefix ? { prefix } : {}),
                  ...(nextPage ? { next_page_parameters: nextPage } : {}),
                },
                pluginId,
                provider,
              },
            })
            if (previewSessionRef.current !== session) return
            const nextResources: PreviewResource[] = driveTransport
              ? (response.files ?? []).map((file) => ({
                  depth,
                  file,
                  key: `file:${file.provider_item_id}`,
                  kind: 'file' as const,
                  parentKey,
                }))
              : (response.documents ?? []).map((document) => ({
                  depth,
                  document,
                  key: `document:${document.provider_item_id}`,
                  kind: 'document' as const,
                  parentKey,
                }))
            setResources((current) => {
              const next = new Map(
                (append ? current : []).map((resource) => [resource.key, resource]),
              )
              for (const resource of nextResources) next.set(resource.key, resource)
              return [...next.values()]
            })
            if (parentKey) setExpanded((current) => new Set(current).add(parentKey))
            setNextPageRequests((current) => {
              const next = append ? new Map(current) : new Map<string, NextPageRequest>()
              const scope = parentKey ?? ROOT_PAGE_SCOPE
              if (response.next_page_parameters) {
                next.set(scope, {
                  bucket,
                  depth,
                  nextPage: response.next_page_parameters,
                  parentKey,
                  prefix,
                })
              } else {
                next.delete(scope)
              }
              return next
            })
            setPreviewed(true)
          } catch (error) {
            if (previewSessionRef.current === session) setError({ error })
          }
        },
        () => {
          if (previewSessionRef.current === session) {
            setLoading(false)
            setLoadingMore(false)
          }
        },
      )
    },
    [
      driveTransport,
      parameters,
      parametersValid,
      credentialId,
      datasource,
      pluginId,
      provider,
      onSelectionChange,
    ],
  )

  const toggle = (key: string) => {
    const next = new Set(selected)
    if (next.has(key)) next.delete(key)
    else if (next.size < MAX_SELECTION) next.add(key)
    updateSelection(next)
  }
  const toggleAll = () => {
    const next = new Set(selected)
    const allSelected =
      selectableResources.length > 0 &&
      selectableResources.every((resource) => selected.has(resource.key))
    for (const resource of selectableResources) {
      if (allSelected) next.delete(resource.key)
      else {
        if (next.size >= MAX_SELECTION) break
        next.add(resource.key)
      }
    }
    updateSelection(next)
  }
  const expandContainer = (resource: Extract<PreviewResource, { kind: 'file' }>) => {
    if (expanded.has(resource.key)) {
      setExpanded((current) => {
        const next = new Set(current)
        next.delete(resource.key)
        return next
      })
      return
    }
    void requestPreview({
      append: true,
      bucket: resource.file.bucket ?? undefined,
      depth: resource.depth + 1,
      parentKey: resource.key,
      prefix: resource.file.id || undefined,
    })
  }
  const visibleNextPageRequests = [...nextPageRequests.entries()].filter(
    ([scope]) => scope === ROOT_PAGE_SCOPE || expanded.has(scope),
  )
  const handleDraftChange = (nextDraft: NewKnowledgeSourceDraft) => {
    if (nextDraft.sourceType !== draft.sourceType) return
    if (nextDraft.sourceType === 'onlineDocuments' || nextDraft.sourceType === 'onlineDrive')
      onDraftChange(nextDraft)
  }

  const fields = (
    <div className="space-y-4">
      <SourceNameField
        disabled={disabled}
        draft={draft}
        preventSubmitOnEnter={!renderBoundary}
        onDraftChange={handleDraftChange}
      />
      <DatasourceParameterForm
        disabled={disabled || loading}
        parameters={parameters}
        schemas={parameterSchemas}
        onChange={(nextParameters) => {
          previewSessionRef.current += 1
          setLoading(false)
          setLoadingMore(false)
          setError(false)
          setResources([])
          updateSelection(new Set())
          setExpanded(new Set())
          setNextPageRequests(new Map())
          setPreviewed(false)
          onDraftChange({ ...draft, parameters: nextParameters })
        }}
      />
      {githubTreePreview && (
        <InitialGitHubTreePreview
          key={JSON.stringify(parameters)}
          binding={previewBinding}
          disabled={disabled || !parametersValid}
          parameters={parameters}
          selectedResources={selectedResources}
          onSelectionChange={onSelectionChange ?? setLocalSelection}
        />
      )}
      {!githubTreePreview && !previewed && (
        <Button
          type="button"
          variant="primary"
          className="w-full"
          loading={loading}
          disabled={disabled || !parametersValid}
          onClick={() => void requestPreview()}
        >
          {t(($) => $.preview)}
        </Button>
      )}
      {!githubTreePreview && loading && (
        <div className="flex min-h-40 items-center justify-center rounded-lg border border-divider-subtle">
          <LoadingPlaceholder />
        </div>
      )}
      {!githubTreePreview && error && (
        <div role="alert" className="rounded-lg bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">
            {describeRequestError(
              error.error,
              t(($) => $.providerLoadFailed),
            )}
          </p>
          <Button className="mt-3" type="button" onClick={() => void requestPreview()}>
            {t(($) => $.retryProviderLoad)}
          </Button>
        </div>
      )}
      {!githubTreePreview && previewed && !loading && (
        <section className="overflow-hidden rounded-lg border border-divider-subtle bg-background-default">
          <div className="flex items-center gap-2 border-b border-divider-subtle px-3 py-2">
            <Checkbox
              aria-label={t(($) => $.selectAll, { ns: 'knowledgeSources' })}
              aria-describedby={selectionAtLimit ? SELECTION_LIMIT_ID : undefined}
              checked={
                selectableResources.length > 0 &&
                selectableResources.every((resource) => selected.has(resource.key))
              }
              disabled={
                disabled ||
                !selectableResources.length ||
                (selectionAtLimit &&
                  !selectableResources.every((resource) => selected.has(resource.key)))
              }
              indeterminate={
                selected.size > 0 &&
                !selectableResources.every((resource) => selected.has(resource.key))
              }
              onCheckedChange={toggleAll}
            />
            <span className="system-xs-medium text-text-secondary">
              {draft.sourceType === 'onlineDocuments'
                ? t(($) => $.selectPagesToSync, { ns: 'knowledgeSources' })
                : t(($) => $.selectFilesAndFolders, { ns: 'knowledgeSources' })}
            </span>
            <span role="status" className="ms-auto system-xs-regular text-text-tertiary">
              {t(($) => $.pagesSelected, { ns: 'knowledgeSources', count: selected.size })}
              {selectionAtLimit && (
                <span id={SELECTION_LIMIT_ID} className="ms-2 text-text-destructive">
                  {t(($) => $.maxPages, { ns: 'knowledgeSources' })}: {MAX_SELECTION}
                </span>
              )}
            </span>
          </div>
          <ul className="max-h-64 overflow-y-auto p-1.5">
            {visibleResources.map((resource) => {
              const container = resource.kind === 'file' && isDriveContainer(resource.file)
              return (
                <li
                  key={resource.key}
                  className="flex min-h-8 items-center gap-2 rounded-md px-2 hover:bg-state-base-hover"
                  style={{ paddingLeft: `${8 + resource.depth * 20}px` }}
                >
                  {container ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="size-5 px-0"
                      aria-label={resourceName(resource)}
                      aria-expanded={expanded.has(resource.key)}
                      disabled={disabled || loadingMore}
                      onClick={() => expandContainer(resource)}
                    >
                      <span
                        aria-hidden
                        className={`i-ri-arrow-right-s-line size-4 transition-transform motion-reduce:transition-none ${
                          expanded.has(resource.key) ? 'rotate-90' : ''
                        }`}
                      />
                    </Button>
                  ) : (
                    <Checkbox
                      aria-label={resourceName(resource)}
                      aria-describedby={
                        selectionAtLimit && !selected.has(resource.key)
                          ? SELECTION_LIMIT_ID
                          : undefined
                      }
                      checked={selected.has(resource.key)}
                      disabled={disabled || (selectionAtLimit && !selected.has(resource.key))}
                      onCheckedChange={() => toggle(resource.key)}
                    />
                  )}
                  <span aria-hidden className={`${resourceIcon(resource)} size-4 shrink-0`} />
                  <span className="min-w-0 flex-1 truncate system-xs-regular text-text-primary">
                    {resourceName(resource)}
                  </span>
                </li>
              )
            })}
          </ul>
          {visibleNextPageRequests.length > 0 && (
            <div className="flex flex-wrap justify-center gap-2 border-t border-divider-subtle px-3 py-2 text-center">
              {visibleNextPageRequests.map(([scope, request]) => {
                const parent =
                  scope === ROOT_PAGE_SCOPE ? undefined : resources.find(({ key }) => key === scope)
                return (
                  <Button
                    key={scope}
                    type="button"
                    size="sm"
                    variant="ghost"
                    loading={loadingMore}
                    onClick={() => void requestPreview({ append: true, ...request })}
                  >
                    {t(($) => $.loadMore)}
                    {parent ? ` · ${resourceName(parent)}` : ''}
                  </Button>
                )
              })}
            </div>
          )}
        </section>
      )}
      <SourceSyncPolicyField
        disabled={disabled}
        draft={draft}
        size="md"
        onDraftChange={handleDraftChange}
      />
    </div>
  )

  return renderBoundary ? renderBoundary(initialSource, fields) : fields
}
