import type {
  DatasourceCredentialResponse,
  DatasourceProviderAuthResponse,
} from '@dify/contracts/api/console/auth/types.gen'
import type {
  KnowledgeFsSourceFileResponse,
  KnowledgeFsSourcePageResponse,
} from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type {
  DatasourceParameters,
  DatasourceParameterSchema,
} from '../setup/datasource-parameter-model'
import type { SourceProviderOption } from '../setup/provider-options'
import type {
  NewKnowledgeOnlineDocumentsSourceDraft,
  NewKnowledgeOnlineDriveSourceDraft,
  NewKnowledgeSourceDraft,
} from '../setup/source-draft'
import type { Source, SourceConnection, SourceProvider } from '../source-models'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Spinner } from '@langgenius/dify-ui/spinner'
import {
  infiniteQueryOptions,
  queryOptions,
  skipToken,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { buildIntegrationPath } from '@/app/components/integrations/routes'
import { isUnansweredRequest } from '@/service/client-error'
import { consoleClient, consoleQuery } from '@/service/console'
import { getRequestErrorMessage } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { formatFileSize } from '@/utils/format'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { throwError } from '@/utils/throw-error'
import { createRequestId } from '../../request-id'
import {
  findSourceProviderConnection,
  sourceConnectionMatchesDatasource,
  sourceProviderUsesManagedConfiguration,
} from '../connections/model'
import { DatasourceParameterForm } from '../setup/datasource-parameter-form'
import {
  datasourceParameterSchemas,
  invalidDatasourceParameters,
  missingRequiredDatasourceParameters,
  withDatasourceParameterDefaults,
} from '../setup/datasource-parameter-model'
import {
  SourceNameField,
  SourceProviderCredentialRequiredCard,
  SourceProviderIcon,
  SourceProviderSelector,
  SourceSyncPolicyField,
} from '../setup/fields'
import {
  discoverSourceProviderOptions,
  normalizeSourceProviderName,
  sourceDraftForProviderOption,
  sourceProviderOptionForDraft,
} from '../setup/provider-options'
import { NEW_KNOWLEDGE_SOURCE_NAME_MAX_LENGTH } from '../setup/source-draft'
import {
  sourceConnectionFromApi,
  sourceConnectionListFromApi,
  sourceFromApi,
  sourceHasPendingAsyncImport,
  sourceProviderListFromApi,
  sourceWorkflowFromApi,
} from '../source-models'

type ConnectedSourceDraft =
  | NewKnowledgeOnlineDocumentsSourceDraft
  | NewKnowledgeOnlineDriveSourceDraft
type ConnectedSourceWorkflowProps = {
  draft: ConnectedSourceDraft
  knowledgeSpaceId: string
  onCompleted: () => void
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
  onExit: () => void
}
type PageResource = {
  ancestorKeys: string[]
  depth: number
  descendantKeys: string[]
  groupId: string
  groupName: string
  hasChildren: boolean
  key: string
  kind: 'page'
  page: KnowledgeFsSourcePageResponse
}
type FileResource = {
  ancestorKeys: string[]
  bucket?: string
  depth: number
  file: KnowledgeFsSourceFileResponse
  key: string
  kind: 'file'
}
type SelectableResource = FileResource | PageResource
type FilePageParam = { bucket?: string; continuationToken: string } | null
type DriveBranch = {
  children: FileResource[]
  error: boolean
  loaded: boolean
  loading: boolean
}
type PageBranchRequest = { parentId: string; cursors: (string | null)[] }
type PageBranch = {
  error: boolean
  loading: boolean
  nextCursor: string | null
}

const CONNECTION_PAGE_SIZE = 200
const RESOURCE_PAGE_SIZE = 200
const GITHUB_ROOT_PAGE_SIZE = 10
const GITHUB_CHILD_PAGE_SIZE = 30
const GITHUB_DIRECTORY_PAGE_SIZE = 100
const MAX_SELECTION = 200
const MAX_SOURCE_CURSOR_PAGES = 100

function usesDriveTransport(draft: ConnectedSourceDraft) {
  return draft.sourceType === 'onlineDrive' || draft.provider === 'Google Docs'
}

function providerForDraft(
  providers: SourceProvider[],
  draft: ConnectedSourceDraft,
  option?: SourceProviderOption,
) {
  const capability = usesDriveTransport(draft) ? 'online-drive' : 'online-document'
  const aliases = new Set(
    [draft.provider, option?.label ?? ''].map(normalizeSourceProviderName).filter(Boolean),
  )
  const capableProviders = providers.filter((provider) =>
    provider.capabilities.includes(capability),
  )
  return (
    capableProviders.find((provider) => {
      const names = [provider.id, provider.displayName].map(normalizeSourceProviderName)
      return names.some(
        (name) =>
          aliases.has(name) ||
          [...aliases].some((alias) => name.includes(alias) || alias.includes(name)),
      )
    }) ??
    capableProviders.find((provider) => {
      return sourceProviderUsesManagedConfiguration(provider.configuration)
    })
  )
}

function datasourceProviderForOption(option?: SourceProviderOption) {
  return option
    ? {
        datasource: option.datasource,
        plugin: option.plugin,
      }
    : undefined
}

function datasourceProviderIcon(
  datasourceProvider: ReturnType<typeof datasourceProviderForOption>,
) {
  return datasourceProvider?.plugin.declaration.identity.icon
}

function credentialRegion(credential: DatasourceCredentialResponse | undefined) {
  const region = Object.entries(credential?.credential ?? {}).find(
    ([key, value]) =>
      ['awsregion', 'region', 'regionname'].includes(normalizeSourceProviderName(key)) &&
      typeof value === 'string' &&
      value.trim(),
  )?.[1]
  return typeof region === 'string' ? region.trim() : undefined
}

function datasourceAuthForProvider(
  providers: DatasourceProviderAuthResponse[],
  datasourceProvider: ReturnType<typeof datasourceProviderForOption>,
) {
  if (!datasourceProvider) return undefined
  return providers.find(
    (provider) =>
      provider.plugin_id === datasourceProvider.plugin.plugin_id &&
      provider.provider === datasourceProvider.plugin.provider,
  )
}

function preferredCredential(provider?: DatasourceProviderAuthResponse) {
  return (
    provider?.credentials_list.find((credential) => credential.is_default) ??
    provider?.credentials_list[0]
  )
}

function providerIntegrationPath(option?: SourceProviderOption) {
  const base = buildIntegrationPath('data-source')
  if (!option) return base
  const query = new URLSearchParams({ 'package-ids': JSON.stringify([option.packageId]) })
  return `${base}?${query.toString()}`
}

function providerScheme(providerName: string) {
  const normalized = normalizeSourceProviderName(providerName)
  if (normalized.includes('notion')) return 'notion'
  if (normalized.includes('googledocs')) return 'gdocs'
  if (normalized.includes('googledrive')) return 'gdrive'
  if (normalized.includes('onedrive')) return 'onedrive'
  if (normalized.includes('confluence')) return 'confluence'
  if (normalized.includes('s3')) return 's3'
  return 'connector'
}

function sourceUri(
  provider: SourceProvider,
  connection: SourceConnection,
  draft: ConnectedSourceDraft,
) {
  const scheme = providerScheme(`${draft.provider} ${provider.id} ${provider.displayName}`)
  if (scheme === 's3') {
    const bucket = Object.entries(connection.configuration).find(([key]) =>
      ['bucket', 'bucketname'].includes(normalizeSourceProviderName(key)),
    )?.[1]
    if (typeof bucket === 'string' && bucket.trim()) return `s3://${bucket.trim()}`
  }
  return `${scheme}://${connection.id}`
}

function sourceType() {
  return 'connector' as const
}

async function findSourceByClientRequestId(knowledgeSpaceId: string, clientRequestId: string) {
  const seenCursors = new Set<string>()
  let cursor: string | undefined
  let pages = 0
  do {
    pages += 1
    if (pages > MAX_SOURCE_CURSOR_PAGES) throw new Error('Source cursor limit exceeded')
    const response = await consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.get({
      params: { control_space_id: knowledgeSpaceId },
      query: cursor ? { cursor } : {},
    })
    const match = response.data
      .map((source) => sourceFromApi(source))
      .find((source) => source.metadata.clientRequestId === clientRequestId)
    if (match) return match
    const nextCursor = response.next_cursor ?? undefined
    if (!nextCursor || seenCursors.has(nextCursor)) return undefined
    seenCursors.add(nextCursor)
    cursor = nextCursor
  } while (cursor)
  return undefined
}

async function deleteSourceBestEffort(knowledgeSpaceId: string, source?: Source) {
  if (!source?.version) return
  try {
    await consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.delete({
      body: { expectedRevision: source.version },
      headers: { 'Idempotency-Key': createRequestId() },
      params: { control_space_id: knowledgeSpaceId, source_id: source.id },
      query: { documents: 'cascade' },
    })
  } catch {
    // Cleanup is best effort; a failed cleanup remains visible and recoverable in Sources.
  }
}

function connectionLabel(
  connection: SourceConnection,
  resources: SelectableResource[],
  providerRegion?: string,
) {
  if (resources[0]?.kind === 'page') return resources[0].groupName
  if (resources[0]?.kind === 'file' && resources[0].bucket)
    return `s3://${resources[0].bucket}${providerRegion ? ` · ${providerRegion}` : ''}`
  const email = Object.values(connection.configuration).find(
    (value) => typeof value === 'string' && value.includes('@'),
  )
  return typeof email === 'string' ? email : connection.name
}

function fileResource(
  file: KnowledgeFsSourceFileResponse,
  bucket: string | undefined,
  parent?: FileResource,
): FileResource {
  return {
    ancestorKeys: parent ? [...parent.ancestorKeys, parent.key] : [],
    bucket,
    depth: parent ? parent.depth + 1 : 0,
    file,
    key: `file:${bucket ?? ''}:${file.id}`,
    kind: 'file',
  }
}

function resourceName(resource: SelectableResource) {
  return resource.kind === 'page' ? resource.page.page_name : resource.file.name
}

function resourceType(resource: SelectableResource) {
  return resource.kind === 'page' ? resource.page.type : resource.file.type
}

function isFolder(resource: SelectableResource) {
  return (
    isGitHubPreviewContainer(resource) || /folder|directory|workspace/i.test(resourceType(resource))
  )
}

function isGitHubPreviewContainer(resource: SelectableResource) {
  return (
    resource.kind === 'page' &&
    (resource.page.type === 'github_collection' || resource.page.type === 'github_directory')
  )
}

function isBucket(resource: SelectableResource) {
  return resource.kind === 'file' && /bucket/i.test(resource.file.type)
}

function isDriveContainer(resource: SelectableResource) {
  return resource.kind === 'file' && (isBucket(resource) || isFolder(resource))
}

function isExpandableResource(resource: SelectableResource) {
  return resource.kind === 'page' ? resource.hasChildren : isDriveContainer(resource)
}

function isSelectableResource(resource: SelectableResource) {
  return resource.kind === 'page'
    ? !isGitHubPreviewContainer(resource)
    : !isDriveContainer(resource)
}

function hasDriveFolderCheckbox(resource: SelectableResource) {
  return resource.kind === 'file' && isFolder(resource)
}

function resourceIcon(resource: SelectableResource) {
  if (resource.kind === 'page' && resource.page.type === 'repository')
    return 'i-ri-folder-3-fill text-text-warning'
  if (isFolder(resource) || isBucket(resource)) return 'i-ri-folder-3-fill text-text-warning'
  if (resource.kind === 'page' && /database/i.test(resource.page.type))
    return 'i-ri-database-2-line text-text-accent'
  if (resource.kind === 'page') return 'i-ri-file-text-line text-text-tertiary'
  return 'i-ri-file-3-line text-text-tertiary'
}

function ResourceList({
  collapsed,
  connection,
  driveBranches,
  driveDescendantLeafKeys,
  expandedDriveContainers,
  expandedPageKeys,
  folderSelectionIntents,
  hasMore,
  loadingMore,
  onLoadMore,
  onLoadMorePageBranch,
  onRetryPageBranch,
  onToggle,
  onToggleAll,
  onToggleExpanded,
  providerRegion,
  pageBranches,
  resources,
  selectionAtLimit,
  selectionLimitId,
  selectionLimitVisible,
  selectionPending,
  selectionScope,
  selected,
  treePreview,
}: {
  collapsed: ReadonlySet<string>
  connection: SourceConnection
  driveBranches: ReadonlyMap<string, DriveBranch>
  driveDescendantLeafKeys: ReadonlyMap<string, string[]>
  expandedDriveContainers: ReadonlySet<string>
  expandedPageKeys: ReadonlySet<string>
  folderSelectionIntents: ReadonlySet<string>
  hasMore: boolean
  loadingMore: boolean
  onLoadMore: () => void
  onLoadMorePageBranch: (resource: PageResource) => void
  onRetryPageBranch: (resource: PageResource) => void
  onToggle: (resource: SelectableResource) => void
  onToggleAll: () => void
  onToggleExpanded: (resource: SelectableResource) => void
  providerRegion?: string
  pageBranches: ReadonlyMap<string, PageBranch>
  resources: SelectableResource[]
  selectionAtLimit: boolean
  selectionLimitId: string
  selectionLimitVisible: boolean
  selectionPending: boolean
  selectionScope: SelectableResource[]
  selected: ReadonlyMap<string, SelectableResource>
  treePreview: boolean
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources', 'common'])
  const selectableResources = selectionScope.filter(isSelectableResource)
  const selectableKeys = new Set(selectableResources.map((resource) => resource.key))
  const driveContainers = selectionScope.filter(isDriveContainer)
  const allDriveContainersLoaded = driveContainers.every(
    (resource) => driveBranches.get(resource.key)?.loaded,
  )
  const hasSelectionCandidates =
    selectableResources.length > 0 ||
    driveContainers.some((resource) => !driveBranches.get(resource.key)?.loaded)
  const allSelected =
    selectableResources.length > 0 &&
    allDriveContainersLoaded &&
    selectableResources.every((item) => selected.has(item.key))
  const someSelected = selectableResources.some((item) => selected.has(item.key))
  const lastVisibleChildByParent = new Map<string, string>()
  const branchLoadMoreAfter = new Map<string, PageResource[]>()
  if (treePreview) {
    // Place each branch continuation after its last visible descendant, even when nested folders are open.
    for (const resource of resources) {
      if (resource.kind !== 'page') continue
      for (const ancestorKey of resource.ancestorKeys)
        lastVisibleChildByParent.set(ancestorKey, resource.key)
    }
    for (const resource of resources) {
      if (resource.kind !== 'page') continue
      const branch = pageBranches.get(resource.key)
      if (
        !expandedPageKeys.has(resource.key) ||
        branch?.loading ||
        branch?.error ||
        !branch?.nextCursor
      )
        continue
      const lastChildKey = lastVisibleChildByParent.get(resource.key) ?? resource.key
      const rows = branchLoadMoreAfter.get(lastChildKey) ?? []
      rows.unshift(resource)
      branchLoadMoreAfter.set(lastChildKey, rows)
    }
  }

  return (
    <div className="flex h-78 flex-col overflow-hidden rounded-xl border border-divider-regular">
      <div className="flex h-7.5 shrink-0 items-center gap-2 border-b border-divider-subtle px-3">
        <Checkbox
          aria-label={t(($) => $.selectAll, { ns: 'knowledgeSources' })}
          aria-describedby={selectionLimitVisible && !allSelected ? selectionLimitId : undefined}
          checked={allSelected}
          disabled={
            selectionPending || !hasSelectionCandidates || (selectionAtLimit && !allSelected)
          }
          indeterminate={!allSelected && someSelected}
          onCheckedChange={onToggleAll}
        />
        <span className="system-xs-medium text-text-primary">
          {t(($) => $.selectAll, { ns: 'knowledgeSources' })}
        </span>
        <span className="ms-auto truncate system-xs-regular text-text-tertiary">
          {connectionLabel(connection, resources, providerRegion)}
        </span>
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto py-1" aria-live="polite">
        {resources.map((resource) => {
          const expandable = isExpandableResource(resource)
          const selectionKeys =
            resource.kind === 'page'
              ? [resource.key, ...resource.descendantKeys].filter((key) => selectableKeys.has(key))
              : isDriveContainer(resource)
                ? (driveDescendantLeafKeys.get(resource.key) ?? [])
                : [resource.key]
          const hasSelectionKeys = selectionKeys.length > 0
          const folderSelectionPending =
            resource.kind === 'file' && folderSelectionIntents.has(resource.key)
          const checked =
            folderSelectionPending ||
            (hasSelectionKeys && selectionKeys.every((key) => selected.has(key)))
          const indeterminate = !checked && selectionKeys.some((key) => selected.has(key))
          const driveBranch = resource.kind === 'file' ? driveBranches.get(resource.key) : undefined
          const pageBranch = resource.kind === 'page' ? pageBranches.get(resource.key) : undefined
          const emptyDriveFolder =
            hasDriveFolderCheckbox(resource) && driveBranch?.loaded && !selectionKeys.length
          const githubPreviewContainer = isGitHubPreviewContainer(resource)
          const selectionBlocked = selectionAtLimit && !checked
          const checkboxDisabled =
            selectionBlocked ||
            emptyDriveFolder ||
            Boolean(driveBranch?.loading) ||
            (githubPreviewContainer && !hasSelectionKeys)
          const expanded =
            resource.kind === 'page'
              ? treePreview
                ? expandedPageKeys.has(resource.key)
                : !collapsed.has(resource.key)
              : expandedDriveContainers.has(resource.key)
          const rendersCheckbox =
            hasDriveFolderCheckbox(resource) ||
            githubPreviewContainer ||
            isSelectableResource(resource)
          return (
            <Fragment key={resource.key}>
              <li
                className={cn('flex items-center gap-2 pe-3', expandable ? 'h-8.5' : 'h-7.5')}
                style={{ paddingInlineStart: `${12 + resource.depth * 26}px` }}
              >
                {expandable ? (
                  <button
                    type="button"
                    aria-label={resourceName(resource)}
                    aria-expanded={expanded}
                    className="flex size-5 items-center justify-center rounded text-text-tertiary hover:bg-state-base-hover"
                    onClick={() => onToggleExpanded(resource)}
                  >
                    <span
                      aria-hidden
                      className={cn(
                        'i-ri-arrow-right-s-line size-4 transition-transform motion-reduce:transition-none',
                        expanded && 'rotate-90',
                      )}
                    />
                  </button>
                ) : (
                  <span className="size-5" />
                )}
                {rendersCheckbox ? (
                  <Checkbox
                    aria-label={resourceName(resource)}
                    aria-describedby={
                      selectionLimitVisible && !checked ? selectionLimitId : undefined
                    }
                    checked={checked}
                    disabled={checkboxDisabled}
                    indeterminate={indeterminate}
                    onCheckedChange={() => onToggle(resource)}
                  />
                ) : (
                  <span className="size-4 shrink-0" />
                )}
                <span aria-hidden className={`${resourceIcon(resource)} size-4 shrink-0`} />
                <span className="min-w-0 flex-1 truncate system-xs-regular text-text-primary">
                  {resourceName(resource)}
                </span>
                {expanded && pageBranch?.loading && (
                  <span
                    role="status"
                    aria-label={t(($) => $.loading, { ns: 'common' })}
                    className="i-ri-loader-4-line size-4 animate-spin text-text-tertiary"
                  />
                )}
                {expanded && pageBranch?.error && resource.kind === 'page' && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => onRetryPageBranch(resource)}
                  >
                    {t(($) => $.retryProviderLoad)}
                  </Button>
                )}
                {resource.kind === 'file' && resource.file.size != null && (
                  <span className="system-xs-regular text-text-quaternary">
                    {formatFileSize(resource.file.size)}
                  </span>
                )}
              </li>
              {branchLoadMoreAfter.get(resource.key)?.map((parent) => (
                <li
                  key={`load-more:${parent.key}`}
                  className="flex h-8.5 items-center pe-3"
                  style={{ paddingInlineStart: `${12 + (parent.depth + 1) * 26}px` }}
                >
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => onLoadMorePageBranch(parent)}
                  >
                    {t(($) => $.loadMore)}
                  </Button>
                </li>
              ))}
            </Fragment>
          )
        })}
      </ul>
      {hasMore && (
        <div className="border-t border-divider-subtle px-3 py-2 text-center">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            loading={loadingMore}
            onClick={onLoadMore}
          >
            {t(($) => $.loadMore)}
          </Button>
        </div>
      )}
    </div>
  )
}

function ConnectedSourceSyncPolicyField({
  draft,
  onDraftChange,
}: {
  draft: ConnectedSourceDraft
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
}) {
  return (
    <SourceSyncPolicyField draft={draft} triggerClassName="w-75.25" onDraftChange={onDraftChange} />
  )
}

type PreviewSourceSession = {
  active: boolean
  committed: boolean
  source?: Source
  submission?: Promise<void>
}

function ResourceConfiguration({
  connection,
  draft,
  githubTreePreview,
  knowledgeSpaceId,
  onCompleted,
  onDraftChange,
  onExit,
  parameters,
  provider,
  providerRegion,
}: {
  connection: SourceConnection
  draft: ConnectedSourceDraft
  githubTreePreview: boolean
  knowledgeSpaceId: string
  onCompleted: () => void
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
  onExit: () => void
  parameters: DatasourceParameters
  provider: SourceProvider
  providerRegion?: string
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources'])
  const describeRequestError = useRequestErrorDescriber()
  const queryClient = useQueryClient()
  // A failed submission is reconciled first and then shown next to the submit button.
  const { mutateAsync: updateSource } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: importSourceItems } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.asyncImport.post.mutationOptions(
      {
        meta: { errorToast: false },
      },
    ),
  )
  const previewRequestIdRef = useRef(createRequestId())
  const importRequestRef = useRef<{ fingerprint: string; requestId: string } | undefined>(undefined)
  const sessionRef = useRef<PreviewSourceSession>({ active: false, committed: false })
  const sourceNameInitializedRef = useRef(Boolean(draft.sourceName.trim()))
  const [previewSource, setPreviewSource] = useState<Source>()
  const [previewError, setPreviewError] = useState<{ error: unknown } | false>(false)
  const [selected, setSelected] = useState<Map<string, SelectableResource>>(() => new Map())
  const selectedRef = useRef<Map<string, SelectableResource>>(new Map())
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())
  const [expandedPageKeys, setExpandedPageKeys] = useState<Set<string>>(() => new Set())
  const [pageBranchRequests, setPageBranchRequests] = useState<Map<string, PageBranchRequest>>(
    () => new Map(),
  )
  const [driveBranches, setDriveBranches] = useState<Map<string, DriveBranch>>(() => new Map())
  const [expandedDriveContainers, setExpandedDriveContainers] = useState<Set<string>>(
    () => new Set(),
  )
  const [folderSelectionIntents, setFolderSelectionIntents] = useState<Set<string>>(() => new Set())
  const [selectingAll, setSelectingAll] = useState(false)
  const [selectionLimitError, setSelectionLimitError] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  // A failed reconcile read describes the submission failure when the submission error does not.
  const [submitError, setSubmitError] = useState<
    { error: unknown; reconcileFailure?: { error: unknown } } | false
  >(false)
  const driveBranchesRef = useRef<Map<string, DriveBranch>>(new Map())
  const driveLoadPromisesRef = useRef<Map<string, Promise<FileResource[]>>>(new Map())
  const driveTransport = usesDriveTransport(draft)
  const previewUri = sourceUri(provider, connection, draft)
  const selectionAtLimit = selected.size >= MAX_SELECTION
  const selectionLimitVisible = selectionAtLimit || selectionLimitError
  const selectionPending = selectingAll || folderSelectionIntents.size > 0
  const selectionLimitId = 'connected-source-selection-limit'

  const updateSelected = useCallback(
    (
      update: (current: ReadonlyMap<string, SelectableResource>) => Map<string, SelectableResource>,
    ) => {
      const next = update(selectedRef.current)
      selectedRef.current = next
      setSelected(next)
    },
    [],
  )

  useEffect(() => {
    const session: PreviewSourceSession = { active: true, committed: false }
    sessionRef.current = session
    let source: Source | undefined
    const createPreviewSource = async () => {
      await Promise.resolve()
      if (!session.active) return
      setPreviewError(false)
      setPreviewSource(undefined)
      try {
        const clientRequestId = previewRequestIdRef.current
        try {
          source = sourceFromApi(
            await consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.post({
              body: {
                connectionId: connection.id,
                metadata: {
                  clientRequestId,
                  datasourceParameterMode: 'exact',
                  parameters,
                  preview: true,
                  providerId: provider.id,
                  providerKind: driveTransport ? 'online-drive' : 'online-document',
                  providerName: draft.provider,
                  sourceType: draft.sourceType,
                },
                name: draft.provider,
                permissionScope: [],
                status: 'disabled',
                type: sourceType(),
                uri: previewUri,
              },
              params: { control_space_id: knowledgeSpaceId },
            }),
          )
        } catch (error) {
          source = await findSourceByClientRequestId(knowledgeSpaceId, clientRequestId)
          if (!source) throwError(error)
        }
        if (!session.active) {
          await deleteSourceBestEffort(knowledgeSpaceId, source)
          return
        }
        session.source = source
        setPreviewSource(source)
      } catch (error) {
        if (session.active) setPreviewError({ error })
      }
    }
    void createPreviewSource()
    return () => {
      session.active = false
      // A pending submission may still rename or commit the source; clean up only after it
      // settles, against the last revision it confirmed.
      const cleanup = () => {
        if (!session.committed) void deleteSourceBestEffort(knowledgeSpaceId, session.source)
      }
      if (session.submission) void session.submission.then(cleanup)
      else cleanup()
    }
  }, [
    connection.id,
    draft.provider,
    draft.sourceType,
    driveTransport,
    knowledgeSpaceId,
    parameters,
    previewUri,
    provider.id,
  ])

  const pagesQuery = useInfiniteQuery(
    infiniteQueryOptions({
      queryKey: [
        'new-rag',
        'connected-source-pages',
        knowledgeSpaceId,
        previewSource?.id,
        githubTreePreview,
      ],
      queryFn: previewSource
        ? ({ pageParam }) =>
            consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.pages.get({
              params: { control_space_id: knowledgeSpaceId, source_id: previewSource.id },
              query: {
                limit: githubTreePreview ? GITHUB_ROOT_PAGE_SIZE : RESOURCE_PAGE_SIZE,
                ...(githubTreePreview ? { view: 'tree' as const } : {}),
                ...(typeof pageParam === 'string' ? { cursor: pageParam } : {}),
              },
            })
        : skipToken,
      enabled: !driveTransport,
      getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
      initialPageParam: null as string | null,
      retry: false,
    }),
  )
  const pageBranchEntries = useMemo(
    () =>
      [...pageBranchRequests].flatMap(([resourceKey, request]) =>
        request.cursors.map((cursor) => ({ cursor, parentId: request.parentId, resourceKey })),
      ),
    [pageBranchRequests],
  )
  const pageBranchQueries = useQueries({
    queries: pageBranchEntries.map(({ cursor, parentId }) =>
      queryOptions({
        queryKey: [
          'new-rag',
          'connected-source-page-branch',
          knowledgeSpaceId,
          previewSource?.id,
          parentId,
          cursor,
        ],
        queryFn: previewSource
          ? () =>
              consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.pages.get({
                params: { control_space_id: knowledgeSpaceId, source_id: previewSource.id },
                query: {
                  limit:
                    parentId.startsWith('contents:') || parentId.startsWith('dir:')
                      ? GITHUB_DIRECTORY_PAGE_SIZE
                      : GITHUB_CHILD_PAGE_SIZE,
                  parentId,
                  view: 'tree',
                  ...(cursor ? { cursor } : {}),
                },
              })
          : skipToken,
        enabled: githubTreePreview,
        retry: false,
      }),
    ),
  })
  const pageBranches = (() => {
    const branches = new Map<string, PageBranch>()
    pageBranchEntries.forEach(({ resourceKey }, index) => {
      const query = pageBranchQueries[index]
      if (!query) return
      const current = branches.get(resourceKey)
      const nextCursor = query.data
        ? (query.data.next_cursor ?? null)
        : (current?.nextCursor ?? null)
      branches.set(resourceKey, {
        error: Boolean(current?.error || query.isError),
        loading: Boolean(current?.loading || query.isPending || query.isFetching),
        nextCursor:
          nextCursor && !pageBranchRequests.get(resourceKey)?.cursors.includes(nextCursor)
            ? nextCursor
            : null,
      })
    })
    return branches
  })()
  const filesQuery = useInfiniteQuery(
    infiniteQueryOptions({
      queryKey: ['new-rag', 'connected-source-files', knowledgeSpaceId, previewSource?.id],
      queryFn: previewSource
        ? ({ pageParam }) =>
            consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.files.get({
              params: { control_space_id: knowledgeSpaceId, source_id: previewSource.id },
              query: {
                maxKeys: RESOURCE_PAGE_SIZE,
                ...(pageParam?.bucket ? { bucket: pageParam.bucket } : {}),
                ...(pageParam?.continuationToken
                  ? { continuationToken: pageParam.continuationToken }
                  : {}),
              },
            })
        : skipToken,
      enabled: driveTransport,
      getNextPageParam: (lastPage, _allPages, _lastPageParam, allPageParams) => {
        const candidate = lastPage.buckets.find(
          (bucket) => bucket.is_truncated && bucket.continuation_token,
        )
        if (!candidate?.continuation_token) return undefined
        const next: FilePageParam = {
          bucket: candidate.bucket ?? undefined,
          continuationToken: candidate.continuation_token,
        }
        return allPageParams.some(
          (page) =>
            page?.bucket === next.bucket && page?.continuationToken === next.continuationToken,
        )
          ? undefined
          : next
      },
      initialPageParam: null as FilePageParam,
      retry: false,
    }),
  )

  const pageResources: PageResource[] = (() => {
    const groups = new Map<
      string,
      { name: string; pages: Map<string, KnowledgeFsSourcePageResponse> }
    >()
    const responses = [
      ...(pagesQuery.data?.pages ?? []),
      ...pageBranchQueries.flatMap((query) => (query.data ? [query.data] : [])),
    ]
    for (const response of responses) {
      for (const workspace of response.workspaces) {
        const groupId = workspace.workspace_id?.trim() || 'workspace'
        const group = groups.get(groupId) ?? {
          name: workspace.workspace_name?.trim() || connection.name,
          pages: new Map<string, KnowledgeFsSourcePageResponse>(),
        }
        for (const page of workspace.pages) group.pages.set(page.page_id, page)
        groups.set(groupId, group)
      }
    }
    return [...groups].flatMap(([groupId, group]) => {
      const children = new Map<string, string[]>()
      for (const page of group.pages.values()) {
        const parentId = page.parent_id?.trim()
        if (!parentId || !group.pages.has(parentId)) continue
        children.set(parentId, [...(children.get(parentId) ?? []), page.page_id])
      }
      const keyFor = (pageId: string) => `page:${groupId}:${pageId}`
      const ancestorsFor = (page: KnowledgeFsSourcePageResponse) => {
        const ancestors: string[] = []
        const seen = new Set<string>([page.page_id])
        let parentId = page.parent_id?.trim()
        while (parentId && group.pages.has(parentId) && !seen.has(parentId)) {
          seen.add(parentId)
          ancestors.unshift(keyFor(parentId))
          parentId = group.pages.get(parentId)?.parent_id?.trim()
        }
        return ancestors
      }
      const descendantsFor = (pageId: string) => {
        const descendants: string[] = []
        const pending = [...(children.get(pageId) ?? [])]
        const seen = new Set<string>()
        while (pending.length) {
          const childId = pending.shift()
          if (!childId || seen.has(childId)) continue
          seen.add(childId)
          descendants.push(keyFor(childId))
          pending.push(...(children.get(childId) ?? []))
        }
        return descendants
      }
      const orderedPages = [...group.pages.values()]
      if (githubTreePreview) {
        const byId = group.pages
        const visited = new Set<string>()
        const treeOrder: KnowledgeFsSourcePageResponse[] = []
        const visit = (page: KnowledgeFsSourcePageResponse) => {
          if (visited.has(page.page_id)) return
          visited.add(page.page_id)
          treeOrder.push(page)
          for (const childId of children.get(page.page_id) ?? []) {
            const child = byId.get(childId)
            if (child) visit(child)
          }
        }
        for (const page of orderedPages) {
          if (!page.parent_id || !byId.has(page.parent_id)) visit(page)
        }
        for (const page of orderedPages) visit(page)
        orderedPages.splice(0, orderedPages.length, ...treeOrder)
      }
      return orderedPages.map((page) => {
        const ancestorKeys = ancestorsFor(page)
        return {
          ancestorKeys,
          depth: ancestorKeys.length,
          descendantKeys: descendantsFor(page.page_id),
          groupId,
          groupName: group.name,
          hasChildren: Boolean(page.has_children || children.get(page.page_id)?.length),
          key: keyFor(page.page_id),
          kind: 'page' as const,
          page,
        }
      })
    })
  })()
  const rootFileResources = useMemo<FileResource[]>(() => {
    const resourcesByKey = new Map<string, FileResource>()
    for (const response of filesQuery.data?.pages ?? []) {
      for (const bucket of response.buckets) {
        const bucketName = bucket.bucket ?? undefined
        if (bucketName && bucket.files.length === 0) {
          const resource: FileResource = {
            ancestorKeys: [],
            bucket: bucketName,
            depth: 0,
            file: {
              id: '',
              name: bucketName,
              type: 'bucket',
            },
            key: `bucket:${bucketName}`,
            kind: 'file',
          }
          resourcesByKey.set(resource.key, resource)
          continue
        }
        for (const file of bucket.files) {
          const resource = fileResource(file, bucketName)
          resourcesByKey.set(resource.key, resource)
        }
      }
    }
    return [...resourcesByKey.values()]
  }, [filesQuery.data?.pages])

  const commitDriveBranch = useCallback((key: string, branch: DriveBranch) => {
    const next = new Map(driveBranchesRef.current)
    next.set(key, branch)
    driveBranchesRef.current = next
    setDriveBranches(next)
  }, [])

  const previewSourceId = previewSource?.id
  const loadDriveChildren = useCallback(
    async (parent: FileResource) => {
      const cached = driveBranchesRef.current.get(parent.key)
      if (cached?.loaded) return cached.children
      const pending = driveLoadPromisesRef.current.get(parent.key)
      if (pending) return pending

      const request = (async () => {
        commitDriveBranch(parent.key, {
          children: cached?.children ?? [],
          error: false,
          loaded: false,
          loading: true,
        })
        try {
          if (!previewSourceId) throwError(new Error('Source preview is not ready'))
          const childrenByKey = new Map<string, FileResource>()
          const seenContinuationTokens = new Set<string>()
          let continuationToken: string | undefined
          let pageCount = 0
          do {
            pageCount += 1
            if (pageCount > MAX_SOURCE_CURSOR_PAGES)
              throwError(new Error('Drive folder cursor limit exceeded'))
            const response =
              await consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.files.get({
                params: {
                  control_space_id: knowledgeSpaceId,
                  source_id: previewSourceId,
                },
                query: {
                  maxKeys: RESOURCE_PAGE_SIZE,
                  ...(parent.bucket ? { bucket: parent.bucket } : {}),
                  ...(!isBucket(parent) && parent.file.id ? { prefix: parent.file.id } : {}),
                  ...(continuationToken ? { continuationToken } : {}),
                },
              })
            for (const bucket of response.buckets) {
              const bucketName = bucket.bucket ?? parent.bucket
              for (const file of bucket.files) {
                const resource = fileResource(file, bucketName, parent)
                childrenByKey.set(resource.key, resource)
              }
            }
            const nextPage = response.buckets.find(
              (bucket) => bucket.is_truncated && bucket.continuation_token,
            )?.continuation_token
            if (!nextPage || seenContinuationTokens.has(nextPage)) break
            seenContinuationTokens.add(nextPage)
            continuationToken = nextPage
          } while (continuationToken)

          const children = [...childrenByKey.values()]
          commitDriveBranch(parent.key, {
            children,
            error: false,
            loaded: true,
            loading: false,
          })
          return children
        } catch (error) {
          commitDriveBranch(parent.key, {
            children: cached?.children ?? [],
            error: true,
            loaded: false,
            loading: false,
          })
          throw error
        }
      })()
      driveLoadPromisesRef.current.set(parent.key, request)
      return await runWithCleanup(
        async () => {
          return await request
        },
        () => {
          driveLoadPromisesRef.current.delete(parent.key)
        },
      )
    },
    [commitDriveBranch, knowledgeSpaceId, previewSourceId],
  )

  const loadDriveDescendantLeaves = useCallback(
    async (container: FileResource) => {
      const visit = async (parent: FileResource, seen: Set<string>): Promise<FileResource[]> => {
        if (seen.has(parent.key)) return []
        seen.add(parent.key)
        const children = await loadDriveChildren(parent)
        const leaves = children.filter((child) => !isDriveContainer(child))
        const nestedLeaves = await Promise.all(
          children.filter((child) => isDriveContainer(child)).map((child) => visit(child, seen)),
        )
        return [...leaves, ...nestedLeaves.flat()]
      }
      const leaves = await visit(container, new Set())
      return [...new Map(leaves.map((leaf) => [leaf.key, leaf])).values()]
    },
    [loadDriveChildren],
  )

  const allDriveResources = useMemo(() => {
    const resourcesByKey = new Map(rootFileResources.map((resource) => [resource.key, resource]))
    for (const branch of driveBranches.values()) {
      for (const resource of branch.children) resourcesByKey.set(resource.key, resource)
    }
    return [...resourcesByKey.values()]
  }, [driveBranches, rootFileResources])

  const visibleDriveResources = useMemo(() => {
    const visible: FileResource[] = []
    const append = (resource: FileResource, seen: Set<string>) => {
      if (seen.has(resource.key)) return
      seen.add(resource.key)
      visible.push(resource)
      if (!expandedDriveContainers.has(resource.key)) return
      for (const child of driveBranches.get(resource.key)?.children ?? []) append(child, seen)
    }
    const seen = new Set<string>()
    for (const resource of rootFileResources) append(resource, seen)
    return visible
  }, [driveBranches, expandedDriveContainers, rootFileResources])

  const driveDescendantLeafKeys = useMemo(() => {
    const result = new Map<string, string[]>()
    const collect = (container: FileResource, seen: Set<string>): string[] => {
      if (seen.has(container.key)) return []
      seen.add(container.key)
      const leaves: string[] = []
      for (const child of driveBranches.get(container.key)?.children ?? []) {
        if (isDriveContainer(child)) leaves.push(...collect(child, seen))
        else leaves.push(child.key)
      }
      result.set(container.key, leaves)
      return leaves
    }
    for (const resource of allDriveResources) {
      if (isDriveContainer(resource)) collect(resource, new Set())
    }
    return result
  }, [allDriveResources, driveBranches])

  const resources: SelectableResource[] = driveTransport ? allDriveResources : pageResources
  const visibleResources = useMemo(
    () =>
      driveTransport
        ? visibleDriveResources
        : pageResources.filter(
            (resource) =>
              !resource.ancestorKeys.some((ancestorKey) =>
                githubTreePreview ? !expandedPageKeys.has(ancestorKey) : collapsed.has(ancestorKey),
              ),
          ),
    [
      collapsed,
      driveTransport,
      expandedPageKeys,
      githubTreePreview,
      pageResources,
      visibleDriveResources,
    ],
  )
  const queryPending = driveTransport ? filesQuery.isPending : pagesQuery.isPending
  const queryError = driveTransport ? filesQuery.error : pagesQuery.error
  const hasMore = driveTransport ? Boolean(filesQuery.hasNextPage) : Boolean(pagesQuery.hasNextPage)
  const loadingMore = driveTransport ? filesQuery.isFetchingNextPage : pagesQuery.isFetchingNextPage

  useEffect(() => {
    if (sourceNameInitializedRef.current) return
    if (draft.sourceName.trim()) {
      sourceNameInitializedRef.current = true
      return
    }
    const suggestedName =
      pageResources[0]?.groupName ??
      rootFileResources[0]?.bucket ??
      connection.name ??
      provider.displayName
    if (suggestedName) {
      sourceNameInitializedRef.current = true
      onDraftChange({ ...draft, sourceName: suggestedName })
    }
  }, [
    connection.name,
    draft,
    onDraftChange,
    pageResources,
    provider.displayName,
    rootFileResources,
  ])

  const toggleDriveFolder = async (resource: FileResource) => {
    const descendantKeys = driveDescendantLeafKeys.get(resource.key) ?? []
    const fullySelected =
      folderSelectionIntents.has(resource.key) ||
      (descendantKeys.length > 0 && descendantKeys.every((key) => selected.has(key)))
    if (fullySelected) {
      const descendantContainers = allDriveResources
        .filter(
          (candidate) =>
            isDriveContainer(candidate) &&
            (candidate.key === resource.key || candidate.ancestorKeys.includes(resource.key)),
        )
        .map((candidate) => candidate.key)
      setFolderSelectionIntents((current) => {
        const next = new Set(current)
        for (const key of descendantContainers) next.delete(key)
        return next
      })
      updateSelected((current) => {
        const next = new Map(current)
        for (const key of descendantKeys) next.delete(key)
        return next
      })
      setSelectionLimitError(false)
      return
    }
    if (selectionAtLimit) return

    setFolderSelectionIntents((current) => new Set(current).add(resource.key))
    return await runWithCleanup(
      async () => {
        try {
          const leaves = await loadDriveDescendantLeaves(resource)
          const missingLeaves = leaves.filter((leaf) => !selectedRef.current.has(leaf.key))
          if (selectedRef.current.size + missingLeaves.length > MAX_SELECTION) {
            setSelectionLimitError(true)
            return
          }
          updateSelected((current) => {
            const next = new Map(current)
            for (const leaf of leaves) next.set(leaf.key, leaf)
            return next
          })
          setSelectionLimitError(false)
        } catch {
          // The branch keeps an inline retry state; leave the current selection unchanged.
        }
      },
      () => {
        setFolderSelectionIntents((current) => {
          const next = new Set(current)
          next.delete(resource.key)
          return next
        })
      },
    )
  }

  const toggle = (resource: SelectableResource) => {
    if (resource.kind === 'file' && hasDriveFolderCheckbox(resource)) {
      void toggleDriveFolder(resource)
      return
    }
    if (!isSelectableResource(resource) && !isGitHubPreviewContainer(resource)) return
    const removingResource = selectedRef.current.has(resource.key)
    if (resource.kind === 'file' && removingResource)
      setFolderSelectionIntents((intents) => {
        const nextIntents = new Set(intents)
        for (const ancestorKey of resource.ancestorKeys) nextIntents.delete(ancestorKey)
        return nextIntents
      })
    const resourcesToToggle =
      resource.kind === 'page'
        ? [
            ...(isSelectableResource(resource) ? [resource] : []),
            ...pageResources.filter(
              (candidate) =>
                resource.descendantKeys.includes(candidate.key) && isSelectableResource(candidate),
            ),
          ]
        : [resource]
    if (!resourcesToToggle.length) return
    updateSelected((current) => {
      const next = new Map(current)
      const removing = resourcesToToggle.every((candidate) => next.has(candidate.key))
      if (removing) resourcesToToggle.forEach((candidate) => next.delete(candidate.key))
      else {
        for (const candidate of resourcesToToggle) {
          if (next.size >= MAX_SELECTION) break
          next.set(candidate.key, candidate)
        }
      }
      return next
    })
    setSelectionLimitError(false)
  }

  const toggleAllDriveResources = async () => {
    if (selectingAll) return
    const knownLeaves = allDriveResources.filter(isSelectableResource)
    const allKnownSelected =
      knownLeaves.length > 0 && knownLeaves.every((resource) => selected.has(resource.key))
    const allContainersLoaded = allDriveResources
      .filter(isDriveContainer)
      .every((resource) => driveBranches.get(resource.key)?.loaded)
    if (allKnownSelected && allContainersLoaded) {
      updateSelected((current) => {
        const next = new Map(current)
        for (const resource of knownLeaves) next.delete(resource.key)
        return next
      })
      setFolderSelectionIntents(new Set())
      setSelectionLimitError(false)
      return
    }
    if (selectionAtLimit) return

    setSelectingAll(true)
    const rootLeaves = rootFileResources.filter(isSelectableResource)
    const rootContainers = rootFileResources.filter(isDriveContainer)
    return await runWithCleanup(
      async () => {
        try {
          const nestedLeaves = await Promise.all(
            rootContainers.map((resource) => loadDriveDescendantLeaves(resource)),
          )
          const leaves = [
            ...new Map(
              [...rootLeaves, ...nestedLeaves.flat()].map((resource) => [resource.key, resource]),
            ).values(),
          ]
          const missingLeaves = leaves.filter((leaf) => !selectedRef.current.has(leaf.key))
          if (selectedRef.current.size + missingLeaves.length > MAX_SELECTION) {
            setSelectionLimitError(true)
            return
          }
          updateSelected((current) => {
            const next = new Map(current)
            for (const leaf of leaves) next.set(leaf.key, leaf)
            return next
          })
          setSelectionLimitError(false)
        } catch {
          // Failed branches stay visible and can be retried from their disclosure button.
        }
      },
      () => {
        setSelectingAll(false)
      },
    )
  }

  const toggleAll = () => {
    if (driveTransport) {
      void toggleAllDriveResources()
      return
    }
    const selectableResources = resources.filter(isSelectableResource)
    updateSelected((current) => {
      const next = new Map(current)
      const allSelected =
        selectableResources.length > 0 && selectableResources.every((item) => next.has(item.key))
      if (allSelected) selectableResources.forEach((item) => next.delete(item.key))
      else {
        for (const item of selectableResources) {
          if (next.size >= MAX_SELECTION) break
          next.set(item.key, item)
        }
      }
      return next
    })
    setSelectionLimitError(false)
  }

  const toggleExpanded = (resource: SelectableResource) => {
    if (resource.kind === 'page') {
      if (githubTreePreview) {
        const expanding = !expandedPageKeys.has(resource.key)
        setExpandedPageKeys((current) => {
          const next = new Set(current)
          if (expanding) next.add(resource.key)
          else next.delete(resource.key)
          return next
        })
        if (expanding) {
          setPageBranchRequests((current) => {
            if (current.has(resource.key)) return current
            return new Map(current).set(resource.key, {
              parentId: resource.page.page_id,
              cursors: [null],
            })
          })
        }
        return
      }
      setCollapsed((current) => {
        const next = new Set(current)
        if (next.has(resource.key)) next.delete(resource.key)
        else next.add(resource.key)
        return next
      })
      return
    }
    const expanding = !expandedDriveContainers.has(resource.key)
    setExpandedDriveContainers((current) => {
      const next = new Set(current)
      if (next.has(resource.key)) next.delete(resource.key)
      else next.add(resource.key)
      return next
    })
    if (expanding) void loadDriveChildren(resource).catch(() => undefined)
  }

  const loadMorePageBranch = (resource: PageResource) => {
    const nextCursor = pageBranches.get(resource.key)?.nextCursor
    if (!nextCursor) return
    setPageBranchRequests((current) => {
      const request = current.get(resource.key)
      if (!request || request.cursors.includes(nextCursor)) return current
      return new Map(current).set(resource.key, {
        ...request,
        cursors: [...request.cursors, nextCursor],
      })
    })
  }

  const retryPageBranch = (resource: PageResource) => {
    pageBranchEntries.forEach(({ resourceKey }, index) => {
      if (resourceKey === resource.key && pageBranchQueries[index]?.isError)
        void pageBranchQueries[index].refetch()
    })
  }

  const loadMore = () => {
    if (driveTransport) void filesQuery.fetchNextPage()
    else void pagesQuery.fetchNextPage()
  }

  const submitInSession = async (session: PreviewSourceSession) => {
    setSubmitting(true)
    setSubmitError(false)
    const completeSubmission = () => {
      session.committed = true
      if (session.active) onCompleted()
    }
    try {
      const selectedResources = [...selected.values()]
      const selectedPages = selectedResources.filter(
        (resource): resource is PageResource => resource.kind === 'page',
      )
      const selectedFiles = selectedResources
        .filter((resource): resource is FileResource => resource.kind === 'file')
        .filter((resource) => !isDriveContainer(resource))
      const currentSource = session.source
      if (!currentSource?.version) throwError(new Error('Source has no version'))
      const finalSource = sourceFromApi(
        await updateSource({
          body: {
            expectedVersion: currentSource.version,
            name: draft.sourceName.trim(),
          },
          params: {
            control_space_id: knowledgeSpaceId,
            source_id: currentSource.id,
          },
        }),
      )
      if (!finalSource.version) throwError(new Error('Final source has no version'))
      session.source = finalSource
      if (!session.active) return
      setPreviewSource(finalSource)
      const policy =
        draft.syncPolicy === 'manual'
          ? ({ enabled: false, mode: 'manual' } as const)
          : draft.syncPolicy === 'custom'
            ? ({
                customIntervalSeconds: draft.customIntervalSeconds,
                enabled: true,
                mode: 'custom',
              } as const)
            : ({ enabled: true, mode: 'interval' } as const)
      const requestFingerprint = JSON.stringify({
        policy,
        selected: [...selected.keys()].sort(),
        sourceId: finalSource.id,
      })
      if (importRequestRef.current?.fingerprint !== requestFingerprint) {
        importRequestRef.current = {
          fingerprint: requestFingerprint,
          requestId: createRequestId(),
        }
      }
      const importWorkflow = sourceWorkflowFromApi(
        await (!driveTransport
          ? importSourceItems({
              body: {
                items: selectedPages.map((resource) => ({
                  lastEditedTime: resource.page.last_edited_time ?? undefined,
                  name: resource.page.page_name,
                  pageId: resource.page.page_id,
                  providerItemId: JSON.stringify([resource.groupId, resource.page.page_id]),
                  type: resource.page.type,
                  workspaceId: resource.groupId,
                })),
                kind: 'online-document-import',
                syncPolicy: policy,
              },
              headers: { 'Idempotency-Key': importRequestRef.current.requestId },
              params: {
                control_space_id: knowledgeSpaceId,
                source_id: finalSource.id,
              },
            })
          : importSourceItems({
              body: {
                items: selectedFiles.map((resource) => ({
                  bucket: resource.bucket,
                  id: resource.file.id,
                  mimeType: resource.file.type.includes('/') ? resource.file.type : undefined,
                  name: resource.file.name,
                  providerItemId: JSON.stringify([resource.bucket ?? '', resource.file.id]),
                })),
                kind: 'online-drive-import',
                syncPolicy: policy,
              },
              headers: { 'Idempotency-Key': importRequestRef.current.requestId },
              params: {
                control_space_id: knowledgeSpaceId,
                source_id: finalSource.id,
              },
            })),
      )
      const importKind = driveTransport ? 'online-drive-import' : 'online-document-import'
      const committedSource: Source = {
        ...finalSource,
        metadata: {
          ...finalSource.metadata,
          pendingImport: {
            kind: importKind,
            syncPolicy: policy,
            workflowId: importWorkflow.id,
          },
          preview: false,
        },
        status: 'syncing',
      }
      session.source = committedSource
      session.committed = true
      if (session.active) setPreviewSource(committedSource)
      completeSubmission()
    } catch (submissionError) {
      let reconcileFailure: { error: unknown } | undefined
      try {
        if (session.source) {
          const reconciledSource = sourceFromApi(
            await consoleClient.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.get({
              params: {
                control_space_id: knowledgeSpaceId,
                source_id: session.source.id,
              },
            }),
          )
          session.source = reconciledSource
          if (
            reconciledSource.metadata.preview === false &&
            (reconciledSource.status !== 'disabled' ||
              sourceHasPendingAsyncImport(reconciledSource))
          ) {
            // The import went through although its request failed, so the fallback did not
            // refresh the source and document lists.
            await invalidateQueryKeys(
              queryClient,
              [
                consoleQuery.knowledgeFs.spaces.byControlSpaceId.sources.get.key(),
                consoleQuery.knowledgeFs.spaces.byControlSpaceId.documents.get.key(),
              ],
              { refetchType: 'none' },
            )
            completeSubmission()
            return
          }
          if (!session.active) return
          setPreviewSource(reconciledSource)
        }
      } catch (error) {
        // Keep the last known source so the visible retry path remains available.
        reconcileFailure = { error }
      }
      if (session.active) {
        // A refused read explains more than a submission that got no answer.
        setSubmitError(
          reconcileFailure && isUnansweredRequest(submissionError)
            ? reconcileFailure
            : { error: submissionError, reconcileFailure },
        )
      }
    }
  }

  const addSourceFailed = t(($) => $.addSourceFailed, { ns: 'knowledgeSources' })

  const submit = () => {
    const session = sessionRef.current
    if (
      !session.active ||
      session.submission ||
      submitting ||
      !draft.sourceName.trim() ||
      draft.sourceName.trim().length > NEW_KNOWLEDGE_SOURCE_NAME_MAX_LENGTH ||
      !selected.size
    )
      return
    const submission = submitInSession(session).finally(() => {
      if (session.submission === submission) session.submission = undefined
      if (session.active) setSubmitting(false)
    })
    session.submission = submission
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault()
        submit()
      }}
    >
      {!previewSource && !previewError ? (
        <div className="flex min-h-44 items-center justify-center">
          <LoadingPlaceholder />
        </div>
      ) : previewError ? (
        <div className="rounded-xl bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">
            {describeRequestError(
              previewError.error,
              t(($) => $.providerLoadFailed),
            )}
          </p>
          <Button type="button" className="mt-3" onClick={() => globalThis.location.reload()}>
            {t(($) => $.retryProviderLoad)}
          </Button>
        </div>
      ) : (
        <>
          <section aria-labelledby="connected-source-selection-heading">
            <div className="mb-2.5 flex h-4 items-center gap-3">
              <h3
                id="connected-source-selection-heading"
                className="min-w-0 flex-1 system-xs-semibold text-text-primary"
              >
                {driveTransport && draft.provider !== 'Google Docs'
                  ? t(($) => $.selectFilesAndFolders, { ns: 'knowledgeSources' })
                  : draft.provider === 'Google Docs'
                    ? t(($) => $.selectFoldersAndDocsToSync, { ns: 'knowledgeSources' })
                    : t(($) => $.selectPagesToSync, { ns: 'knowledgeSources' })}
              </h3>
              <span role="status" className="system-xs-regular text-text-tertiary">
                {t(($) => $.pagesSelected, { ns: 'knowledgeSources', count: selected.size })}
                {selectionLimitVisible && (
                  <span id={selectionLimitId} className="ms-2 text-text-destructive">
                    {t(($) => $.maxPages, { ns: 'knowledgeSources' })}: {MAX_SELECTION}
                  </span>
                )}
              </span>
            </div>
            {queryPending ? (
              <div className="flex min-h-44 items-center justify-center rounded-xl border border-divider-regular">
                <LoadingPlaceholder />
              </div>
            ) : queryError ? (
              <div className="rounded-xl bg-background-section p-4">
                <p className="system-sm-semibold text-text-primary">
                  {t(($) => $.providerLoadFailed)}
                </p>
                <Button
                  type="button"
                  className="mt-3"
                  onClick={() =>
                    void (driveTransport ? filesQuery.refetch() : pagesQuery.refetch())
                  }
                >
                  {t(($) => $.retryProviderLoad)}
                </Button>
              </div>
            ) : (
              <ResourceList
                collapsed={collapsed}
                connection={connection}
                driveBranches={driveBranches}
                driveDescendantLeafKeys={driveDescendantLeafKeys}
                expandedDriveContainers={expandedDriveContainers}
                expandedPageKeys={expandedPageKeys}
                folderSelectionIntents={folderSelectionIntents}
                hasMore={hasMore}
                loadingMore={loadingMore}
                onLoadMore={loadMore}
                onLoadMorePageBranch={loadMorePageBranch}
                onRetryPageBranch={retryPageBranch}
                onToggle={toggle}
                onToggleAll={toggleAll}
                onToggleExpanded={toggleExpanded}
                providerRegion={providerRegion}
                pageBranches={pageBranches}
                resources={visibleResources}
                selectionAtLimit={selectionAtLimit}
                selectionLimitId={selectionLimitId}
                selectionLimitVisible={selectionLimitVisible}
                selectionPending={selectionPending}
                selectionScope={resources}
                selected={selected}
                treePreview={githubTreePreview}
              />
            )}
          </section>
          <SourceNameField draft={draft} name="connectedSourceName" onDraftChange={onDraftChange} />
        </>
      )}
      <ConnectedSourceSyncPolicyField draft={draft} onDraftChange={onDraftChange} />
      {submitError && (
        <p role="alert" className="system-xs-regular text-text-destructive">
          {describeRequestError(
            submitError.error,
            submitError.reconcileFailure
              ? describeRequestError(submitError.reconcileFailure.error, addSourceFailed)
              : addSourceFailed,
          )}
        </p>
      )}
      <div className="mt-1 flex justify-end gap-2 border-t border-divider-subtle pt-4.75">
        <Button type="button" onClick={onExit}>
          {t(($) => $.cancelAddSource, { ns: 'knowledgeSources' })}
        </Button>
        <Button
          type="submit"
          variant="primary"
          loading={submitting}
          disabled={
            selectionPending ||
            !previewSource ||
            !selected.size ||
            !draft.sourceName.trim() ||
            Boolean(queryError)
          }
        >
          {t(($) => $.addSource)}
        </Button>
      </div>
    </form>
  )
}

function AppliedResourceConfiguration({
  connection,
  draft,
  githubTreePreview,
  knowledgeSpaceId,
  onCompleted,
  onDraftChange,
  onExit,
  parameters,
  parametersValid,
  parameterSchemas,
  provider,
  providerRegion,
}: {
  connection: SourceConnection
  draft: ConnectedSourceDraft
  githubTreePreview: boolean
  knowledgeSpaceId: string
  onCompleted: () => void
  onDraftChange: (draft: NewKnowledgeSourceDraft) => void
  onExit: () => void
  parameters: DatasourceParameters
  parametersValid: boolean
  parameterSchemas: DatasourceParameterSchema[]
  provider: SourceProvider
  providerRegion?: string
}) {
  const { t } = useTranslation(['knowledgeSpace'])
  const [appliedParameters, setAppliedParameters] = useState<DatasourceParameters | undefined>(() =>
    parametersValid ? parameters : undefined,
  )
  const parametersApplied =
    appliedParameters !== undefined &&
    JSON.stringify(appliedParameters) === JSON.stringify(parameters)

  return (
    <>
      <DatasourceParameterForm
        parameters={parameters}
        schemas={parameterSchemas}
        onChange={(nextParameters) =>
          onDraftChange({
            ...draft,
            parameters: nextParameters,
          })
        }
      />
      {parametersValid && !parametersApplied && (
        <Button
          type="button"
          variant="primary"
          className="w-full"
          onClick={() => setAppliedParameters(parameters)}
        >
          {t(($) => $.preview)}
        </Button>
      )}
      {!parametersApplied && (
        <ConnectedSourceSyncPolicyField draft={draft} onDraftChange={onDraftChange} />
      )}
      {parametersApplied && appliedParameters && (
        <ResourceConfiguration
          connection={connection}
          draft={draft}
          githubTreePreview={githubTreePreview}
          knowledgeSpaceId={knowledgeSpaceId}
          onCompleted={onCompleted}
          onDraftChange={onDraftChange}
          onExit={onExit}
          parameters={appliedParameters}
          provider={provider}
          providerRegion={providerRegion}
        />
      )}
    </>
  )
}

export function ConnectedSourceWorkflow(props: ConnectedSourceWorkflowProps) {
  const { draft, onDraftChange } = props
  const datasourcePluginsQuery = useQuery(
    consoleQuery.rag.pipelines.datasourcePlugins.get.queryOptions({}),
  )
  const datasourceAuthQuery = useQuery(
    consoleQuery.auth.plugin.datasource.list.get.queryOptions({ retry: 0 }),
  )
  const providerOptions = useMemo(
    () => discoverSourceProviderOptions(draft.sourceType, datasourcePluginsQuery.data ?? []),
    [datasourcePluginsQuery.data, draft.sourceType],
  )
  const providerOption = sourceProviderOptionForDraft(providerOptions, draft)
  const providerDraft = useMemo(
    () => (providerOption ? sourceDraftForProviderOption(draft, providerOption) : draft),
    [draft, providerOption],
  )
  const datasourceProvider = datasourceProviderForOption(providerOption)
  const datasourceAuth = datasourceAuthForProvider(
    datasourceAuthQuery.data?.result ?? [],
    datasourceProvider,
  )
  const credential = preferredCredential(datasourceAuth)
  const sessionKey = [
    draft.sourceType,
    providerOption?.key ?? 'no-provider',
    providerOption?.plugin.plugin_unique_identifier ?? 'no-plugin-version',
    credential?.id ?? 'no-credential',
  ].join(':')

  const selectProvider = (providerKey: string) => {
    const nextProvider = providerOptions.find((option) => option.key === providerKey)
    if (!nextProvider) return
    onDraftChange(sourceDraftForProviderOption(providerDraft, nextProvider))
  }

  return (
    <div className="flex flex-col gap-4">
      <SourceProviderSelector
        options={providerOptions}
        providerKey={providerOption?.key ?? ''}
        showEmptyState={
          !datasourcePluginsQuery.error &&
          !datasourcePluginsQuery.isPending &&
          providerOptions.length === 0
        }
        onChange={selectProvider}
      />
      {/* The session is keyed by provider and credential; mounting it before both are known would
          start a preview source for a key that is replaced as soon as they load. */}
      {datasourcePluginsQuery.isPending || datasourceAuthQuery.isPending ? (
        <div className="flex min-h-20 items-center justify-center">
          <LoadingPlaceholder />
        </div>
      ) : (
        <ConnectedSourceWorkflowSession key={sessionKey} {...props} />
      )}
    </div>
  )
}

function ConnectedSourceWorkflowSession({
  draft,
  knowledgeSpaceId,
  onCompleted,
  onDraftChange,
  onExit,
}: ConnectedSourceWorkflowProps) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSources', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const { mutateAsync: createConnection, isPending: isCreatingConnection } = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.post.mutationOptions({
      // A failed provision is reconciled first and then shown inline with a retry.
      meta: { errorToast: false },
    }),
  )
  const providersQuery = useQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceProviders.get.queryOptions({
      // Failures, including a failed next page, are shown inline with a retry.
      meta: { errorToast: false },
      input: { params: { control_space_id: knowledgeSpaceId } },
      retry: false,
      select: sourceProviderListFromApi,
    }),
  )
  const datasourcePluginsQuery = useQuery(
    consoleQuery.rag.pipelines.datasourcePlugins.get.queryOptions({}),
  )
  const datasourceAuthQuery = useQuery(
    consoleQuery.auth.plugin.datasource.list.get.queryOptions({ retry: 0 }),
  )
  const connectionsQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.sourceConnections.get.infiniteOptions({
      // Failures, including a failed next page, are shown inline with a retry.
      meta: { errorToast: false },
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
  const providerOptions = useMemo(
    () => discoverSourceProviderOptions(draft.sourceType, datasourcePluginsQuery.data ?? []),
    [datasourcePluginsQuery.data, draft.sourceType],
  )
  const providerOption = sourceProviderOptionForDraft(providerOptions, draft)
  const providerDraft = useMemo(
    () => (providerOption ? sourceDraftForProviderOption(draft, providerOption) : draft),
    [draft, providerOption],
  )
  const installedProviderOption = providerOption
  const parameterSchemas = useMemo(
    () =>
      installedProviderOption ? datasourceParameterSchemas(installedProviderOption.datasource) : [],
    [installedProviderOption],
  )
  const parameters = useMemo(
    () => withDatasourceParameterDefaults(parameterSchemas, providerDraft.parameters),
    [parameterSchemas, providerDraft.parameters],
  )
  const parametersValid =
    !missingRequiredDatasourceParameters(parameterSchemas, parameters).length &&
    !invalidDatasourceParameters(parameterSchemas, parameters).length
  const provider = providerForDraft(providersQuery.data ?? [], providerDraft, providerOption)
  const driveTransport = usesDriveTransport(providerDraft)
  const datasourceProvider = datasourceProviderForOption(installedProviderOption)
  const datasourceAuth = datasourceAuthForProvider(
    datasourceAuthQuery.data?.result ?? [],
    datasourceProvider,
  )
  const credential = preferredCredential(datasourceAuth)
  const datasourceIdentity = useMemo(
    () =>
      datasourceProvider && credential
        ? {
            credentialId: credential.id,
            datasource: datasourceProvider.datasource.identity.name,
            pluginId: datasourceProvider.plugin.plugin_id,
            provider: datasourceProvider.plugin.provider,
          }
        : undefined,
    [credential, datasourceProvider],
  )
  const connections =
    connectionsQuery.data?.pages.flatMap((page) => sourceConnectionListFromApi(page).items) ?? []
  const remoteConnection = findSourceProviderConnection(
    connections,
    provider?.id,
    datasourceIdentity,
  )
  const [connectionOverride, setConnectionOverride] = useState<SourceConnection>()
  const [isReconcilingConnection, setIsReconcilingConnection] = useState(false)
  const [provisionErrorState, setProvisionErrorState] = useState<{
    attemptKey: string
    message?: string
  } | null>(null)
  const provisioningAttemptsRef = useRef(new Set<string>())
  const currentAttemptKey =
    provider && datasourceProvider && credential
      ? `${provider.id}:${datasourceProvider.plugin.plugin_id}:${credential.id}`
      : undefined
  const provisioningConnection = isCreatingConnection || isReconcilingConnection
  const provisionError =
    provisionErrorState && provisionErrorState.attemptKey === currentAttemptKey
      ? provisionErrorState
      : false
  const connection =
    connectionOverride &&
    connectionOverride.providerId === provider?.id &&
    sourceConnectionMatchesDatasource(connectionOverride, datasourceIdentity)
      ? connectionOverride
      : remoteConnection
  const queryError =
    providersQuery.error ||
    datasourcePluginsQuery.error ||
    datasourceAuthQuery.error ||
    // A failed refresh keeps the loaded connections; the action that refreshed reports it.
    (connectionsQuery.error && !connectionsQuery.data) ||
    connectionsQuery.isFetchNextPageError
  const loadingConnections =
    connectionsQuery.isPending ||
    (!connectionsQuery.isFetchNextPageError &&
      (connectionsQuery.hasNextPage || connectionsQuery.isFetchingNextPage))
  const {
    fetchNextPage: fetchNextConnectionPage,
    hasNextPage: hasNextConnectionPage,
    isFetchNextPageError: connectionNextPageError,
    isFetchingNextPage: fetchingNextConnectionPage,
    refetch: refetchConnections,
  } = connectionsQuery
  const { refetch: refetchDatasourceAuth } = datasourceAuthQuery
  const { refetch: refetchDatasourcePlugins } = datasourcePluginsQuery

  useEffect(() => {
    if (hasNextConnectionPage && !fetchingNextConnectionPage && !connectionNextPageError)
      void fetchNextConnectionPage()
  }, [
    connectionNextPageError,
    fetchNextConnectionPage,
    fetchingNextConnectionPage,
    hasNextConnectionPage,
  ])

  useEffect(() => {
    const refetch = () => {
      void refetchDatasourceAuth()
      void refetchDatasourcePlugins()
      void refetchConnections()
    }
    globalThis.addEventListener('focus', refetch)
    return () => globalThis.removeEventListener('focus', refetch)
  }, [refetchConnections, refetchDatasourceAuth, refetchDatasourcePlugins])

  const rememberConnection = useCallback((next: SourceConnection) => {
    setConnectionOverride(next)
  }, [])
  const provisionConnection = useCallback(
    (force = false) => {
      if (
        !provider ||
        !datasourceProvider ||
        !credential ||
        !currentAttemptKey ||
        provisioningConnection
      )
        return
      if (!force && provisioningAttemptsRef.current.has(currentAttemptKey)) return
      provisioningAttemptsRef.current.add(currentAttemptKey)
      return createConnection({
        body: {
          authKind: 'endpoint',
          configuration: {
            credentialId: credential.id,
            datasource: datasourceProvider.datasource.identity.name,
            pluginId: datasourceProvider.plugin.plugin_id,
            provider: datasourceProvider.plugin.provider,
            providerKind: driveTransport ? 'online-drive' : 'online-document',
          },
          credentials: {},
          name: credential.name || providerDraft.provider,
          providerId: provider.id,
        },
        params: { control_space_id: knowledgeSpaceId },
      })
        .then((created) => {
          rememberConnection(sourceConnectionFromApi(created))
          setProvisionErrorState(null)
        })
        .catch(async (error: unknown) => {
          setIsReconcilingConnection(true)
          await runWithCleanup(
            async () => {
              const refreshed = await refetchConnections()
              const refreshedConnections =
                refreshed.data?.pages.flatMap((page) => sourceConnectionListFromApi(page).items) ??
                []
              const reconciled = findSourceProviderConnection(
                refreshedConnections,
                provider.id,
                datasourceIdentity,
              )
              if (reconciled && ['active', 'provisioning'].includes(reconciled.status)) {
                rememberConnection(reconciled)
                setProvisionErrorState(null)
              } else {
                setProvisionErrorState({
                  attemptKey: currentAttemptKey,
                  message: getRequestErrorMessage(error),
                })
              }
            },
            () => {
              setIsReconcilingConnection(false)
            },
          )
        })
    },
    [
      createConnection,
      credential,
      currentAttemptKey,
      datasourceIdentity,
      datasourceProvider,
      driveTransport,
      knowledgeSpaceId,
      provider,
      providerDraft.provider,
      provisioningConnection,
      refetchConnections,
      rememberConnection,
    ],
  )
  useEffect(() => {
    if (
      !connection &&
      credential &&
      provider?.available &&
      !providersQuery.isPending &&
      !datasourcePluginsQuery.isPending &&
      !datasourceAuthQuery.isPending &&
      !loadingConnections
    )
      void provisionConnection()
  }, [
    connection,
    credential,
    datasourceAuthQuery.isPending,
    datasourcePluginsQuery.isPending,
    loadingConnections,
    provider?.available,
    providersQuery.isPending,
    provisionConnection,
  ])
  return (
    <>
      {providersQuery.isPending ||
      datasourcePluginsQuery.isPending ||
      datasourceAuthQuery.isPending ||
      loadingConnections ? (
        <div className="flex min-h-44 items-center justify-center">
          <LoadingPlaceholder />
        </div>
      ) : queryError ? (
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
      ) : providerOptions.length === 0 ? null : !installedProviderOption ? (
        <div className="rounded-xl bg-background-section p-4 system-sm-regular text-text-tertiary">
          {t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
        </div>
      ) : !provider ? (
        <div className="rounded-xl bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">{installedProviderOption.label}</p>
          <p className="mt-1 system-xs-regular text-text-tertiary">
            {t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
          </p>
        </div>
      ) : !provider.available ? (
        <div className="rounded-xl bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">{provider.displayName}</p>
          <p className="mt-1 system-xs-regular text-text-tertiary">
            {provider.unavailableReason ??
              t(($) => $.providerUnavailable, { ns: 'knowledgeSources' })}
          </p>
        </div>
      ) : connection?.status === 'active' ? (
        <AppliedResourceConfiguration
          key={`${provider.id}:${connection.id}`}
          connection={connection}
          draft={providerDraft}
          githubTreePreview={
            datasourceProvider?.plugin.plugin_id === 'langgenius/github_datasource' &&
            datasourceProvider.datasource.identity.name === 'github'
          }
          knowledgeSpaceId={knowledgeSpaceId}
          onCompleted={onCompleted}
          onDraftChange={onDraftChange}
          onExit={onExit}
          parameters={parameters}
          parametersValid={parametersValid}
          parameterSchemas={parameterSchemas}
          provider={provider}
          providerRegion={
            providerDraft.provider === 'Amazon S3' ? credentialRegion(credential) : undefined
          }
        />
      ) : connection?.status === 'provisioning' ? (
        <div className="rounded-xl bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">
            {t(($) => $.connectionProvisioning, {
              ns: 'knowledgeSources',
              provider: provider.displayName,
            })}
          </p>
          <Button className="mt-3" onClick={() => void connectionsQuery.refetch()}>
            {t(($) => $.refreshConnectionStatus, { ns: 'knowledgeSources' })}
          </Button>
        </div>
      ) : connection ? (
        <div className="rounded-xl bg-background-section p-4">
          <p className="system-sm-semibold text-text-primary">
            {t(($) => $.connectionNeedsAttention, {
              ns: 'knowledgeSources',
              provider: provider.displayName,
            })}
          </p>
          <p className="mt-1 system-xs-regular text-text-tertiary">
            {t(($) => $.providerCredentialRequiredDescription, {
              ns: 'knowledgeSources',
              provider: providerDraft.provider,
            })}
          </p>
          {/* A failed retry keeps this panel, so its failure is shown here. */}
          {provisionError && (
            <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
              {provisionError.message ??
                t(($) => $.connectionFailed, {
                  ns: 'knowledgeSources',
                  provider: providerDraft.provider,
                })}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <Button
              variant="primary"
              onClick={() =>
                globalThis.open(
                  providerIntegrationPath(installedProviderOption),
                  '_blank',
                  'noopener,noreferrer',
                )
              }
            >
              {t(($) => $.connectProvider, {
                ns: 'knowledgeSources',
                provider: providerDraft.provider,
              })}
            </Button>
            <Button
              loading={provisioningConnection}
              onClick={() => {
                setProvisionErrorState(null)
                void provisionConnection(true)
              }}
            >
              {t(($) => $.retryProviderLoad)}
            </Button>
          </div>
        </div>
      ) : provisioningConnection ? (
        <div className="flex min-h-44 items-center justify-center rounded-xl bg-background-section">
          <div className="flex flex-col items-center text-center">
            <Spinner aria-label={t(($) => $.loading, { ns: 'common' })} />
            <p className="mt-2 system-xs-regular text-text-tertiary">
              {t(($) => $.connectingProvider, { ns: 'knowledgeSources' })}
            </p>
          </div>
        </div>
      ) : provisionError ? (
        <div className="rounded-xl bg-background-section p-4">
          <p role="alert" className="system-sm-semibold text-text-primary">
            {t(($) => $.connectionFailed, {
              ns: 'knowledgeSources',
              provider: providerDraft.provider,
            })}
          </p>
          {provisionError.message && (
            <p className="mt-1 system-xs-regular text-text-tertiary">{provisionError.message}</p>
          )}
          <Button
            className="mt-3"
            onClick={() => {
              if (!currentAttemptKey) return
              provisioningAttemptsRef.current.delete(currentAttemptKey)
              setProvisionErrorState(null)
              void provisionConnection(true)
            }}
          >
            {t(($) => $.retryProviderLoad)}
          </Button>
        </div>
      ) : (
        <SourceProviderCredentialRequiredCard
          icon={
            <SourceProviderIcon
              framed={false}
              fallbackIcon={installedProviderOption.fallbackIcon}
              icon={datasourceProviderIcon(datasourceProvider)}
            />
          }
          provider={installedProviderOption.label}
          onConnect={() =>
            globalThis.open(
              providerIntegrationPath(installedProviderOption),
              '_blank',
              'noopener,noreferrer',
            )
          }
        />
      )}
      {connection?.status !== 'active' && (
        <ConnectedSourceSyncPolicyField draft={providerDraft} onDraftChange={onDraftChange} />
      )}
      {!connection && (
        <div className="mt-1 flex justify-end gap-2 border-t border-divider-subtle pt-4.75">
          <Button type="button" onClick={onExit}>
            {t(($) => $.cancelAddSource, { ns: 'knowledgeSources' })}
          </Button>
          <Button variant="primary" disabled>
            {t(($) => $.addSource)}
          </Button>
        </div>
      )}
    </>
  )
}
