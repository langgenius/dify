import type {
  DatasetListResponse,
  DocumentDetailResponse,
  DocumentWithSegmentsListResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { InfiniteData, QueryClient, QueryKey } from '@tanstack/react-query'
import type { DocumentStatusFields } from '../document-status'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { hashKey } from '@tanstack/react-query'
import { getHttpErrorStatus } from '@/service/http-error'
import { beginOptimisticSequence, notifyOptimisticSequence } from '@/service/optimistic-sequence'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { resolveDocumentDisplayStatus, resolveNextDocumentStatus } from '../document-status'
import { addCreatedKeyToLists } from './shared'

export function datasetPolicies(consoleQuery: ConsoleQuery): ConsolePolicies['datasets'] {
  return {
    // Process rules are read once to describe a running import.
    processRule: { get: { queryOptions: { refetchOnWindowFocus: false } } },
    byDatasetId: {
      fileScanPolicy: {
        put: {
          mutationOptions: {
            // Each scanner reports how many knowledge bases select it.
            meta: { alsoInvalidate: ['fileScan'] },
            onSuccess: async (policy, variables, _result, context) => {
              const queryKey = consoleQuery.datasets.byDatasetId.fileScanPolicy.get.queryKey({
                input: { params: variables.params },
              })
              if (context.client.isFetching({ queryKey, exact: true }))
                await context.client.cancelQueries({ queryKey, exact: true })
              context.client.setQueryData(queryKey, policy)
            },
          },
        },
      },
      delete: {
        mutationOptions: {
          onSuccess: async (_data, variables, _result, context) => {
            const lists = { queryKey: consoleQuery.datasets.get.key({ type: 'query' }) }
            const infiniteLists = { queryKey: consoleQuery.datasets.get.key({ type: 'infinite' }) }
            if (context.client.isFetching(lists) || context.client.isFetching(infiniteLists))
              await Promise.all([
                context.client.cancelQueries(lists),
                context.client.cancelQueries(infiniteLists),
              ])
            context.client.setQueriesData(lists, (list: DatasetListResponse | undefined) => {
              if (!list?.data.some((item) => item.id === variables.params.dataset_id)) return list
              const total = Math.max(0, list.total - 1)
              return {
                ...list,
                data: list.data.filter((item) => item.id !== variables.params.dataset_id),
                total,
                has_more: list.page * list.limit < total,
              }
            })
            context.client.setQueriesData(
              infiniteLists,
              (list: InfiniteData<DatasetListResponse, unknown> | undefined) => {
                if (
                  !list?.pages.some((page) =>
                    page.data.some((item) => item.id === variables.params.dataset_id),
                  )
                )
                  return list
                return {
                  ...list,
                  pages: list.pages.map((page) => {
                    const total = Math.max(0, page.total - 1)
                    return {
                      ...page,
                      data: page.data.filter((item) => item.id !== variables.params.dataset_id),
                      total,
                      has_more: page.page * page.limit < total,
                    }
                  }),
                }
              },
            )
            void invalidateQueryKeys(context.client, [consoleQuery.datasets.get.key()])
          },
        },
      },
      // The upgrade dialog reports start failures, including model issues, inline.
      knowledgeFsUpgrades: {
        post: {
          mutationOptions: {
            meta: { errorToast: false },
            // Waits for the running-upgrades list the job joins.
            onSuccess: (_job, _variables, _result, { client }) =>
              invalidateQueryKeys(client, [consoleQuery.datasets.knowledgeFsUpgradeJobs.get.key()]),
          },
        },
        byJobId: {
          post: {
            mutationOptions: {
              // Waits for the job's detail and the running-upgrades list.
              onSuccess: (_job, { params }, _result, { client }) => {
                return invalidateQueryKeys(client, [
                  consoleQuery.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.get.queryKey({
                    input: {
                      params: { dataset_id: params.dataset_id, job_id: params.job_id },
                    },
                  }),
                  consoleQuery.datasets.knowledgeFsUpgradeJobs.get.key(),
                ])
              },
            },
          },
        },
      },
      evaluation: {
        put: {
          mutationOptions: {
            onSettled: (_data, error, variables, _onMutateResult, context) => {
              if (error) return

              // The editor hydrates the whole draft from this config, so the save stays
              // pending until it lands; a later response would wipe newer edits.
              return invalidateQueryKeys(context.client, [
                consoleQuery.datasets.byDatasetId.evaluation.get.key({
                  type: 'query',
                  input: { params: variables.params },
                }),
              ])
            },
          },
        },
        run: {
          post: {
            mutationOptions: {
              // Waits for the run history the new run joins.
              onSettled: (_data, error, variables, _onMutateResult, context) => {
                if (error) return

                return invalidateQueryKeys(context.client, [
                  consoleQuery.datasets.byDatasetId.evaluation.logs.get.key({
                    type: 'query',
                    input: { params: variables.params },
                  }),
                ])
              },
            },
          },
        },
        runs: {
          byRunId: {
            cancel: {
              post: {
                mutationOptions: {
                  onSettled: (_data, error, variables, _onMutateResult, context) => {
                    if (error) return

                    const params = variables.params
                    const targetParams = { dataset_id: params.dataset_id }
                    return invalidateQueryKeys(context.client, [
                      consoleQuery.datasets.byDatasetId.evaluation.logs.get.key({
                        type: 'query',
                        input: { params: targetParams },
                      }),
                      consoleQuery.datasets.byDatasetId.evaluation.runs.byRunId.get.key({
                        type: 'query',
                        input: { params },
                      }),
                    ])
                  },
                },
              },
            },
            retry: {
              post: {
                mutationOptions: {
                  onSettled: (_data, error, variables, _onMutateResult, context) => {
                    if (error) return

                    const params = variables.params
                    const targetParams = { dataset_id: params.dataset_id }
                    return invalidateQueryKeys(context.client, [
                      consoleQuery.datasets.byDatasetId.evaluation.logs.get.key({
                        type: 'query',
                        input: { params: targetParams },
                      }),
                      consoleQuery.datasets.byDatasetId.evaluation.runs.byRunId.get.key({
                        type: 'query',
                        input: { params },
                      }),
                    ])
                  },
                },
              },
            },
          },
        },
      },
      get: {
        queryOptions: {
          // A missing or inaccessible dataset sends the detail page back to the list.
          retry: (failureCount, error) => {
            const status = getHttpErrorStatus(error)
            if (status === 403 || status === 404) return false

            return failureCount < 3
          },
        },
      },
      documents: {
        // Waits for the document list and the document's detail.
        post: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) => {
              const input = { params: { dataset_id: params.dataset_id } }
              return invalidateQueryKeys(client, [
                consoleQuery.datasets.byDatasetId.documents.get.key({ input }),
                consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.key({ input }),
              ])
            },
          },
        },
        delete: {
          mutationOptions: {
            onSuccess: async (_data, variables, _result, context) => {
              const documentIds = new Set(variables.query?.document_id ?? [])
              const input = { params: variables.params }
              const lists = {
                queryKey: consoleQuery.datasets.byDatasetId.documents.get.key({
                  type: 'query',
                  input,
                }),
              }
              if (context.client.isFetching(lists)) await context.client.cancelQueries(lists)
              context.client.setQueriesData(
                lists,
                (list: DocumentWithSegmentsListResponse | undefined) => {
                  if (!list) return list
                  const data = list.data.filter((document) => !documentIds.has(document.id))
                  if (data.length === list.data.length) return list
                  const total = Math.max(0, list.total - (list.data.length - data.length))
                  return { ...list, data, total, has_more: list.page * list.limit < total }
                },
              )
              void invalidateQueryKeys(context.client, [
                consoleQuery.datasets.byDatasetId.documents.get.key({ input }),
              ])
            },
          },
        },
        byDocumentId: {
          rename: {
            post: {
              mutationOptions: {
                // Waits for the document list and the renamed document's detail.
                onSuccess: (_data, { params }, _result, { client }) => {
                  const documents = consoleQuery.datasets.byDatasetId.documents
                  return invalidateQueryKeys(client, [
                    documents.get.key({ input: { params: { dataset_id: params.dataset_id } } }),
                    documents.byDocumentId.get.key({ input: { params } }),
                  ])
                },
              },
            },
          },
          // Fills a form, so opening it never starts from an earlier run.
          pipelineExecutionLog: { get: { queryOptions: { staleTime: 0, gcTime: 0 } } },
        },
        status: {
          byAction: {
            batch: {
              patch: {
                mutationOptions: {
                  onMutate: async ({ params, query }, context) =>
                    applyDocumentStatusOptimistically(
                      consoleQuery,
                      context.client,
                      params.dataset_id,
                      query?.document_id ?? [],
                      params.action,
                    ),
                  onError: async (_error, _variables, onMutateResult, context) => {
                    if (!(onMutateResult instanceof DocumentStatusMutationToken)) return
                    await settleDocumentStatusMutation(context.client, onMutateResult, 'error')
                  },
                  onSuccess: async (_data, _variables, onMutateResult, context) => {
                    if (!(onMutateResult instanceof DocumentStatusMutationToken)) return
                    await settleDocumentStatusMutation(context.client, onMutateResult, 'success')
                  },
                },
              },
            },
          },
        },
        metadata: {
          post: {
            mutationOptions: {
              onSettled: (_data, error, variables, _result, context) => {
                if (error) return
                const params = { dataset_id: variables.params.dataset_id }
                // The document panel leaves edit mode for the values in the refreshed detail,
                // and the batch editor reopens from the document list (rewriting every field
                // it holds), so saving waits for both instead of seeding the old values.
                return invalidateQueryKeys(context.client, [
                  consoleQuery.datasets.byDatasetId.documents.get.key({ input: { params } }),
                  consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.key({
                    input: { params },
                  }),
                ])
              },
            },
          },
        },
      },
      metadata: {
        post: {
          mutationOptions: {
            onSettled: (_data, error, variables, _result, context) => {
              if (error) return
              // The metadata picker returns to its list right after creating a field, so the
              // new field is there to select.
              return invalidateQueryKeys(context.client, [
                consoleQuery.datasets.byDatasetId.metadata.get.queryKey({
                  input: { params: variables.params },
                }),
              ])
            },
          },
        },
        byMetadataId: {
          patch: {
            mutationOptions: {
              onSettled: (_data, error, variables, _result, context) => {
                if (error) return
                const params = { dataset_id: variables.params.dataset_id }
                // The rename dialog reopens with the name from this list.
                return invalidateQueryKeys(context.client, [
                  consoleQuery.datasets.byDatasetId.metadata.get.queryKey({ input: { params } }),
                ])
              },
            },
          },
          delete: {
            mutationOptions: {
              onSettled: (_data, error, variables, _result, context) => {
                if (error) return
                const params = { dataset_id: variables.params.dataset_id }
                // The batch editor and the field picker read these right after a delete; a
                // stale copy would send the deleted field back and fail the whole batch.
                return invalidateQueryKeys(context.client, [
                  consoleQuery.datasets.byDatasetId.metadata.get.queryKey({ input: { params } }),
                  consoleQuery.datasets.byDatasetId.documents.get.key({ input: { params } }),
                  consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.key({
                    input: { params },
                  }),
                ])
              },
            },
          },
        },
        builtIn: {
          byAction: {
            post: {
              mutationOptions: {
                // Shows the switch's new state at once, then waits for the field list that shows
                // the built-in fields.
                onSettled: async (_data, error, { params }, _result, { client }) => {
                  if (error) return
                  const queryKey = consoleQuery.datasets.byDatasetId.metadata.get.queryKey({
                    input: { params: { dataset_id: params.dataset_id } },
                  })
                  if (client.isFetching({ queryKey, exact: true }))
                    await client.cancelQueries({ queryKey, exact: true })
                  client.setQueryData(
                    queryKey,
                    (data) =>
                      data && { ...data, built_in_field_enabled: params.action === 'enable' },
                  )
                  return invalidateQueryKeys(client, [queryKey])
                },
              },
            },
          },
        },
      },
    },
    // Waits for the dataset list the new dataset (created with its first document) joins.
    init: {
      post: {
        mutationOptions: {
          onSuccess: (_data, _variables, _result, { client }) => {
            return invalidateQueryKeys(client, [consoleQuery.datasets.get.key()])
          },
        },
      },
    },
    externalKnowledgeApi: {
      byExternalKnowledgeApiId: {
        delete: {
          mutationOptions: {
            onSuccess: async (_data, { params }, _result, { client }) => {
              const queryKey = consoleQuery.datasets.externalKnowledgeApi.get.queryKey({
                input: {},
              })
              if (client.isFetching({ queryKey, exact: true }))
                await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(
                queryKey,
                (previous) =>
                  previous && {
                    ...previous,
                    data: previous.data.filter(
                      (api) => api.id !== params.external_knowledge_api_id,
                    ),
                  },
              )
              void invalidateQueryKeys(client, [queryKey], { exact: true })
            },
          },
        },
      },
    },
    apiKeys: {
      post: {
        mutationOptions: {
          // Refresh capacity when a create is rejected by the server.
          onError: (_error, _variables, _onMutateResult, context) =>
            invalidateQueryKeys(context.client, [consoleQuery.datasets.apiKeys.get.key()]),
          // Writes the new key into its list, so the one-time secret shows at once.
          onSuccess: async (created, _variables, _onMutateResult, context) => {
            const listKey = consoleQuery.datasets.apiKeys.get.key()
            return addCreatedKeyToLists(context.client, listKey, created)
          },
        },
      },
      byApiKeyId: {
        delete: {
          mutationOptions: {
            // Waits for the key list the deleted key leaves.
            onSuccess: (_data, _variables, _onMutateResult, context) => {
              return invalidateQueryKeys(context.client, [consoleQuery.datasets.apiKeys.get.key()])
            },
          },
        },
      },
    },
  }
}

class DocumentStatusMutationToken {
  readonly mutationId: number
  readonly datasetId: string
  readonly documentIds: string[]

  constructor(mutationId: number, datasetId: string, documentIds: string[]) {
    this.mutationId = mutationId
    this.datasetId = datasetId
    this.documentIds = documentIds
  }
}

type PendingDocumentStatusAction = {
  id: number
  action: string
  status: 'pending' | 'succeeded'
}

type DocumentStatusOwnedField = 'enabled' | 'archived'

type DocumentStatusBaselineEntry = {
  queryKey: QueryKey
  kind: 'list' | 'detail'
  fields: DocumentStatusFields
  ownedFields: Set<DocumentStatusOwnedField>
}

type DocumentStatusBaselineMap = Map<string, DocumentStatusBaselineEntry>

type DocumentStatusLedgerEntry = {
  baselinesByQueryHash: DocumentStatusBaselineMap
  actions: PendingDocumentStatusAction[]
}

type DocumentStatusClientState = {
  entries: Map<string, DocumentStatusLedgerEntry>
  activeMutationIds: Set<number>
  hasSucceeded: boolean
  interruptedQueryKeys: Map<string, QueryKey>
}

const documentStatusLedgers = new WeakMap<QueryClient, DocumentStatusClientState>()
let nextDocumentStatusMutationId = 0

function getDocumentStatusLedger(client: QueryClient): DocumentStatusClientState {
  let ledger = documentStatusLedgers.get(client)
  if (!ledger) {
    ledger = {
      entries: new Map(),
      activeMutationIds: new Set(),
      hasSucceeded: false,
      interruptedQueryKeys: new Map(),
    }
    documentStatusLedgers.set(client, ledger)
  }
  return ledger
}

function ledgerDocKey(datasetId: string, documentId: string): string {
  return `${datasetId}:${documentId}`
}

/** Returns the shared optimistic sequence key for a document's status transitions. */
export function getDocumentStatusSequenceKey(datasetId: string, documentId: string): string {
  return `dataset-document-status:${datasetId}:${documentId}`
}

/** Replays active shared status actions over the current fields for a document. */
export function resolveOptimisticDocumentStatus(
  client: QueryClient,
  datasetId: string,
  documentId: string,
  current: DocumentStatusFields,
): Pick<DocumentStatusFields, 'enabled' | 'archived' | 'display_status'> | undefined {
  if (!datasetId || !documentId) return undefined
  const actions = documentStatusLedgers
    .get(client)
    ?.entries.get(ledgerDocKey(datasetId, documentId))?.actions
  if (!actions?.length) return undefined
  let next: DocumentStatusFields = current
  for (const entry of actions) {
    next = {
      ...next,
      ...resolveNextDocumentStatus(next, entry.action),
    }
  }
  return {
    enabled: next.enabled,
    archived: next.archived,
    display_status: next.display_status,
  }
}

function documentStatusScopes(query: ConsoleQuery, datasetId: string) {
  const input = { params: { dataset_id: datasetId } }
  return {
    listsScope: {
      queryKey: query.datasets.byDatasetId.documents.get.key({ type: 'query', input }),
    },
    detailsScope: {
      queryKey: query.datasets.byDatasetId.documents.byDocumentId.get.key({
        type: 'query',
        input,
      }),
    },
  }
}

function getActionOwnedField(action: string): DocumentStatusOwnedField | undefined {
  switch (action) {
    case 'enable':
    case 'disable':
      return 'enabled'
    case 'archive':
    case 'un_archive':
      return 'archived'
    default:
      return undefined
  }
}

function collectEntryOwnedFields(
  actions: readonly PendingDocumentStatusAction[],
): Set<DocumentStatusOwnedField> {
  const owned = new Set<DocumentStatusOwnedField>()
  for (const item of actions) {
    const field = getActionOwnedField(item.action)
    if (field) owned.add(field)
  }
  return owned
}

function recordBaselineFields(
  entry: DocumentStatusLedgerEntry,
  queryKey: QueryKey,
  kind: 'list' | 'detail',
  doc: DocumentStatusFields,
  ownedFields: ReadonlySet<DocumentStatusOwnedField>,
) {
  const queryHash = hashKey(queryKey)
  let baseline = entry.baselinesByQueryHash.get(queryHash)
  if (!baseline) {
    baseline = {
      queryKey,
      kind,
      fields: {
        display_status: doc.display_status,
        indexing_status: doc.indexing_status,
      },
      ownedFields: new Set(),
    }
    entry.baselinesByQueryHash.set(queryHash, baseline)
  }
  for (const field of ownedFields) {
    if (!baseline.ownedFields.has(field)) {
      baseline.ownedFields.add(field)
      baseline.fields[field] = doc[field]
    }
  }
}

function foldActionIntoBaselines(baselines: DocumentStatusBaselineMap, action: string) {
  const ownedField = getActionOwnedField(action)
  if (!ownedField) return
  for (const entry of baselines.values()) {
    if (!entry.ownedFields.has(ownedField)) continue
    const next = resolveNextDocumentStatus(entry.fields, action)
    entry.fields = {
      ...entry.fields,
      [ownedField]: next[ownedField],
    }
  }
}

function pruneDocumentStatusBaselines(entry: DocumentStatusLedgerEntry) {
  const activeOwnedFields = collectEntryOwnedFields(entry.actions)
  for (const baseline of entry.baselinesByQueryHash.values()) {
    for (const field of Array.from(baseline.ownedFields)) {
      if (!activeOwnedFields.has(field)) {
        baseline.ownedFields.delete(field)
        if (field === 'enabled') delete baseline.fields.enabled
        else delete baseline.fields.archived
      }
    }
  }
}

function computeProjectedDocumentStatus(
  baseline: DocumentStatusBaselineEntry,
  actions: readonly PendingDocumentStatusAction[],
  currentDoc: DocumentStatusFields,
): Pick<DocumentStatusFields, 'enabled' | 'archived' | 'display_status'> {
  // Restore only action-owned flags from baseline while preserving unowned flags and indexing state.
  let current: DocumentStatusFields = {
    indexing_status: currentDoc.indexing_status,
    display_status: currentDoc.display_status,
    enabled: baseline.ownedFields.has('enabled') ? baseline.fields.enabled : currentDoc.enabled,
    archived: baseline.ownedFields.has('archived') ? baseline.fields.archived : currentDoc.archived,
  }
  for (const entry of actions) {
    current = {
      ...current,
      ...resolveNextDocumentStatus(current, entry.action),
    }
  }
  return {
    enabled: current.enabled,
    archived: current.archived,
    display_status: resolveDocumentDisplayStatus(current),
  }
}

async function cancelFetchingQueryKeys(
  client: QueryClient,
  queryKeys: Iterable<QueryKey>,
  interruptedQueryKeys: Map<string, QueryKey>,
) {
  const seenHashes = new Set<string>()
  const fetchingKeys: QueryKey[] = []
  for (const queryKey of queryKeys) {
    const queryHash = hashKey(queryKey)
    if (seenHashes.has(queryHash)) continue
    seenHashes.add(queryHash)
    if (client.isFetching({ queryKey, exact: true })) {
      if (!interruptedQueryKeys.has(queryHash)) interruptedQueryKeys.set(queryHash, queryKey)
      fetchingKeys.push(queryKey)
    }
  }
  if (fetchingKeys.length > 0) {
    await Promise.all(
      fetchingKeys.map((queryKey) => client.cancelQueries({ queryKey, exact: true })),
    )
  }
}

function flushInterruptedDocumentStatusQueries(
  client: QueryClient,
  ledger: DocumentStatusClientState,
) {
  const hadSuccess = ledger.hasSucceeded
  ledger.hasSucceeded = false
  if (hadSuccess) {
    ledger.interruptedQueryKeys.clear()
    return
  }
  if (ledger.interruptedQueryKeys.size > 0) {
    const interruptedKeys = Array.from(ledger.interruptedQueryKeys.values())
    ledger.interruptedQueryKeys.clear()
    return invalidateQueryKeys(client, interruptedKeys, { exact: true })
  }
}

function collectQueryKeysFromBaselines(baselinesList: Iterable<DocumentStatusBaselineMap>): {
  listKeys: QueryKey[]
  detailKeys: QueryKey[]
} {
  const seenHashes = new Set<string>()
  const listKeys: QueryKey[] = []
  const detailKeys: QueryKey[] = []
  for (const baselines of baselinesList) {
    for (const [queryHash, entry] of baselines) {
      if (seenHashes.has(queryHash)) continue
      seenHashes.add(queryHash)
      if (entry.kind === 'list') listKeys.push(entry.queryKey)
      else detailKeys.push(entry.queryKey)
    }
  }
  return { listKeys, detailKeys }
}

// Callers cancel running reads for these keys before syncing.
function syncDocumentStatusCaches(
  client: QueryClient,
  datasetId: string,
  documentIds: Set<string>,
  resolvedBaselines: Map<string, DocumentStatusBaselineMap>,
  listQueryKeys: QueryKey[],
  detailQueryKeys: QueryKey[],
) {
  // Callers cancel running reads for these keys before syncing.
  const ledger = documentStatusLedgers.get(client)?.entries
  const getDocConfig = (docId: string) => {
    const live = ledger?.get(ledgerDocKey(datasetId, docId))
    if (live) return { baselines: live.baselinesByQueryHash, actions: live.actions, settled: false }
    const resolved = resolvedBaselines.get(docId)
    if (resolved)
      return { baselines: resolved, actions: [] as PendingDocumentStatusAction[], settled: true }
    return undefined
  }

  const changedSettledDocIds = new Set<string>()
  const settledQueryCandidates = new Map<
    string,
    Array<{ queryHash: string; queryKey: QueryKey; staleIndexing: boolean }>
  >()
  const recordSettledCandidate = (
    docId: string,
    queryHash: string,
    queryKey: QueryKey,
    baselineIndexing: string | null | undefined,
    currentIndexing: string | null | undefined,
  ) => {
    if (currentIndexing !== baselineIndexing) changedSettledDocIds.add(docId)
    let list = settledQueryCandidates.get(docId)
    if (!list) {
      list = []
      settledQueryCandidates.set(docId, list)
    }
    list.push({
      queryHash,
      queryKey,
      staleIndexing: currentIndexing === baselineIndexing,
    })
  }

  for (const queryKey of listQueryKeys) {
    const queryHash = hashKey(queryKey)
    client.setQueriesData<DocumentWithSegmentsListResponse>(
      { queryKey, exact: true },
      (current) => {
        if (!current) return current
        let changed = false
        const data = current.data.map((doc) => {
          if (!documentIds.has(doc.id)) return doc
          const config = getDocConfig(doc.id)
          const baseline = config?.baselines.get(queryHash)
          if (!config || !baseline) return doc
          if (config.settled)
            recordSettledCandidate(
              doc.id,
              queryHash,
              queryKey,
              baseline.fields.indexing_status,
              doc.indexing_status,
            )
          changed = true
          return {
            ...doc,
            ...computeProjectedDocumentStatus(baseline, config.actions, doc),
          }
        })
        return changed ? { ...current, data } : current
      },
    )
  }

  for (const queryKey of detailQueryKeys) {
    const queryHash = hashKey(queryKey)
    client.setQueriesData<DocumentDetailResponse>({ queryKey, exact: true }, (current) => {
      if (!current || !documentIds.has(current.id)) return current
      const config = getDocConfig(current.id)
      const baseline = config?.baselines.get(queryHash)
      if (!config || !baseline) return current
      if (config.settled) {
        recordSettledCandidate(
          current.id,
          queryHash,
          queryKey,
          baseline.fields.indexing_status,
          current.indexing_status,
        )
      }
      return {
        ...current,
        ...computeProjectedDocumentStatus(baseline, config.actions, current),
      }
    })
  }

  if (changedSettledDocIds.size > 0) {
    const staleKeys = new Map<string, QueryKey>()
    for (const docId of changedSettledDocIds) {
      for (const candidate of settledQueryCandidates.get(docId) ?? []) {
        if (candidate.staleIndexing && !staleKeys.has(candidate.queryHash))
          staleKeys.set(candidate.queryHash, candidate.queryKey)
      }
    }
    if (staleKeys.size > 0)
      void invalidateQueryKeys(client, Array.from(staleKeys.values()), { exact: true })
  }
}

async function applyDocumentStatusOptimistically(
  query: ConsoleQuery,
  client: QueryClient,
  datasetId: string,
  documentIds: string[],
  action: string,
): Promise<DocumentStatusMutationToken | undefined> {
  if (documentIds.length === 0) return undefined

  const { listsScope, detailsScope } = documentStatusScopes(query, datasetId)
  const targetIds = new Set(documentIds)
  for (const id of targetIds)
    beginOptimisticSequence(client, getDocumentStatusSequenceKey(datasetId, id))

  const targetListKeys: QueryKey[] = []
  for (const [queryKey, list] of client.getQueriesData<DocumentWithSegmentsListResponse>(
    listsScope,
  )) {
    if (list?.data.some((doc) => targetIds.has(doc.id))) targetListKeys.push(queryKey)
  }
  const targetDetailKeys: QueryKey[] = []
  for (const [queryKey, detail] of client.getQueriesData<DocumentDetailResponse>(detailsScope)) {
    if (detail && targetIds.has(detail.id)) targetDetailKeys.push(queryKey)
  }

  const mutationId = ++nextDocumentStatusMutationId
  const ledger = getDocumentStatusLedger(client)
  ledger.activeMutationIds.add(mutationId)

  try {
    await cancelFetchingQueryKeys(
      client,
      [...targetListKeys, ...targetDetailKeys],
      ledger.interruptedQueryKeys,
    )
  } catch (error) {
    ledger.activeMutationIds.delete(mutationId)
    if (ledger.activeMutationIds.size === 0) {
      const flush = flushInterruptedDocumentStatusQueries(client, ledger)
      if (flush) await flush.catch(() => undefined)
    }
    throw error
  }

  const ownedFieldsByDoc = new Map<string, Set<DocumentStatusOwnedField>>()
  for (const id of targetIds) {
    const key = ledgerDocKey(datasetId, id)
    let entry = ledger.entries.get(key)
    if (!entry) {
      entry = { baselinesByQueryHash: new Map(), actions: [] }
      ledger.entries.set(key, entry)
    }
    entry.actions.push({ id: mutationId, action, status: 'pending' })
    ownedFieldsByDoc.set(id, collectEntryOwnedFields(entry.actions))
  }

  for (const queryKey of targetListKeys) {
    const list = client.getQueriesData<DocumentWithSegmentsListResponse>({
      queryKey,
      exact: true,
    })[0]?.[1]
    if (!list) continue
    for (const doc of list.data) {
      if (!targetIds.has(doc.id)) continue
      const entry = ledger.entries.get(ledgerDocKey(datasetId, doc.id))
      const ownedFields = ownedFieldsByDoc.get(doc.id)
      if (entry && ownedFields) recordBaselineFields(entry, queryKey, 'list', doc, ownedFields)
    }
  }

  for (const queryKey of targetDetailKeys) {
    const detail = client.getQueriesData<DocumentDetailResponse>({
      queryKey,
      exact: true,
    })[0]?.[1]
    if (!detail || !targetIds.has(detail.id)) continue
    const entry = ledger.entries.get(ledgerDocKey(datasetId, detail.id))
    const ownedFields = ownedFieldsByDoc.get(detail.id)
    if (entry && ownedFields) recordBaselineFields(entry, queryKey, 'detail', detail, ownedFields)
  }

  syncDocumentStatusCaches(
    client,
    datasetId,
    targetIds,
    new Map(),
    targetListKeys,
    targetDetailKeys,
  )
  for (const id of targetIds)
    notifyOptimisticSequence(client, getDocumentStatusSequenceKey(datasetId, id))

  return new DocumentStatusMutationToken(mutationId, datasetId, Array.from(targetIds))
}

async function settleDocumentStatusMutation(
  client: QueryClient,
  token: DocumentStatusMutationToken,
  outcome: 'success' | 'error',
) {
  const ledger = documentStatusLedgers.get(client)
  if (!ledger) return

  const syncIds = new Set<string>()
  const notifiedDocIds = new Set<string>()
  const baselineMapsToCancel: DocumentStatusBaselineMap[] = []

  for (const docId of token.documentIds) {
    const key = ledgerDocKey(token.datasetId, docId)
    const entry = ledger.entries.get(key)
    if (!entry) continue
    const index = entry.actions.findIndex((item) => item.id === token.mutationId)
    if (index === -1) continue

    if (outcome === 'success' && entry.actions.length === 1) {
      // Single settled success already matches the cached optimistic value.
      ledger.entries.delete(key)
      ledger.hasSucceeded = true
      notifiedDocIds.add(docId)
      continue
    }

    syncIds.add(docId)
    notifiedDocIds.add(docId)
    baselineMapsToCancel.push(entry.baselinesByQueryHash)
  }

  if (syncIds.size > 0) {
    const { listKeys: keysToCancelList, detailKeys: keysToCancelDetail } =
      collectQueryKeysFromBaselines(baselineMapsToCancel)
    await cancelFetchingQueryKeys(
      client,
      [...keysToCancelList, ...keysToCancelDetail],
      ledger.interruptedQueryKeys,
    )

    const resolvedBaselines = new Map<string, DocumentStatusBaselineMap>()
    const allBaselineMaps: DocumentStatusBaselineMap[] = []

    for (const docId of syncIds) {
      const key = ledgerDocKey(token.datasetId, docId)
      const entry = ledger.entries.get(key)
      if (!entry) continue
      const index = entry.actions.findIndex((item) => item.id === token.mutationId)
      if (index === -1) continue

      if (outcome === 'error') {
        entry.actions.splice(index, 1)
      } else {
        entry.actions[index]!.status = 'succeeded'
        ledger.hasSucceeded = true
      }

      while (entry.actions[0]?.status === 'succeeded') {
        const done = entry.actions.shift()!
        foldActionIntoBaselines(entry.baselinesByQueryHash, done.action)
      }

      allBaselineMaps.push(entry.baselinesByQueryHash)
      if (entry.actions.length === 0) {
        resolvedBaselines.set(docId, entry.baselinesByQueryHash)
        ledger.entries.delete(key)
      }
    }

    const { listKeys, detailKeys } = collectQueryKeysFromBaselines(allBaselineMaps)
    syncDocumentStatusCaches(
      client,
      token.datasetId,
      syncIds,
      resolvedBaselines,
      listKeys,
      detailKeys,
    )

    for (const docId of syncIds) {
      const entry = ledger.entries.get(ledgerDocKey(token.datasetId, docId))
      if (entry) pruneDocumentStatusBaselines(entry)
    }
  }

  for (const docId of notifiedDocIds)
    notifyOptimisticSequence(client, getDocumentStatusSequenceKey(token.datasetId, docId))

  ledger.activeMutationIds.delete(token.mutationId)
  if (ledger.activeMutationIds.size === 0)
    return flushInterruptedDocumentStatusQueries(client, ledger)
}
