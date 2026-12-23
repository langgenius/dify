'use client'
import type { BackgroundTask } from '../../models'
import type { TaskProgressStore } from '../../tasks/progress-store'
import { Button } from '@langgenius/dify-ui/button'
import {
  SheetBody,
  SheetDescription,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { taskCanCancel, taskCanRetry } from '../../model'
import { logicalDocumentListFromApi } from '../../models'
import {
  selectTaskDrawerTasks,
  TASK_DRAWER_LIMIT,
  taskWithStreamProgress,
} from '../../tasks/drawer-model'
import { createTaskProgressStore } from '../../tasks/progress-store'
import { documentDetailKnowledgeSpaceIdAtom } from '../state/inputs'
import { documentDetailDocumentAtom } from '../state/queries'
import {
  documentBackgroundTasksAtom,
  documentCanEditAtom,
  documentTasksQueryErrorAtom,
  documentTasksQueryHasNextPageAtom,
  documentTasksQueryIsFetchingAtom,
  documentTasksQueryIsFetchingNextPageAtom,
  documentTasksQueryIsPendingAtom,
  loadNextDocumentTaskPageAtom,
  refreshDocumentTasksAtom,
  retryDocumentTasksAtom,
} from '../state/workflow'
import { DOCUMENT_TASK_DRAWER_CLOSE_ID, DocumentTaskRow } from './task-row'

function useTasksWithStreamProgress(tasks: BackgroundTask[], store: TaskProgressStore) {
  // The store mutates its entries and only publishes a revision, which React Compiler cannot relate
  // to the `get` calls below.
  'use no memo'
  useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot)
  return tasks.map((task) => taskWithStreamProgress(task, store.get(task.id)))
}

export function DocumentDetailTasksDrawerContent() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeTasks'])
  const { t: tCommon } = useTranslation(['common'])
  const currentDocument = useAtomValueRawSync(documentDetailDocumentAtom)
  const knowledgeSpaceId = useAtomValueRawSync(documentDetailKnowledgeSpaceIdAtom)
  const queryClient = useQueryClient()
  const canEdit = useAtomValueRawSync(documentCanEditAtom)
  const tasks = useAtomValueRawSync(documentBackgroundTasksAtom)
  const taskQueryError = Boolean(useAtomValueRawSync(documentTasksQueryErrorAtom))
  const hasNextTaskPage = useAtomValueRawSync(documentTasksQueryHasNextPageAtom)
  const taskQueryFetching = useAtomValueRawSync(documentTasksQueryIsFetchingAtom)
  const isFetchingNextTaskPage = useAtomValueRawSync(documentTasksQueryIsFetchingNextPageAtom)
  const taskQueryPending = useAtomValueRawSync(documentTasksQueryIsPendingAtom)
  const loadMoreTasks = useSetAtom(loadNextDocumentTaskPageAtom)
  const refreshTasks = useSetAtom(refreshDocumentTasksAtom)
  const retryTasks = useSetAtom(retryDocumentTasksAtom)
  const documentsQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get.infiniteOptions({
      input: (pageParam) => ({
        params: { control_space_id: knowledgeSpaceId },
        query: typeof pageParam === 'string' ? { cursor: pageParam } : {},
      }),
      getNextPageParam: (lastPage) => lastPage.next_cursor,
      initialPageParam: null as string | null,
    }),
  )
  const documents = useMemo(() => {
    const queryDocuments =
      documentsQuery.data?.pages.flatMap((page) => logicalDocumentListFromApi(page).items) ?? []
    if (queryDocuments.some((document) => document.id === currentDocument.id)) return queryDocuments
    return [currentDocument, ...queryDocuments]
  }, [currentDocument, documentsQuery.data])
  const documentIds = useMemo(() => new Set(documents.map((document) => document.id)), [documents])
  const hasUnresolvedTaskDocuments = tasks.some(
    (task) => task.documentId && !documentIds.has(task.documentId),
  )
  const documentQueryError = Boolean(documentsQuery.error)
  const documentQueryFetching = documentsQuery.isFetching
  const documentsPending = Boolean(documentsQuery.isPending || documentsQuery.hasNextPage)
  const hasNextDocumentPage = Boolean(documentsQuery.hasNextPage)
  const isFetchingNextDocumentPage = documentsQuery.isFetchingNextPage
  const readOnlyReason = canEdit ? undefined : t(($) => $.documentPermissionRestricted)
  const [taskProgressStore] = useState(() => createTaskProgressStore())
  // A failed task control can still change the document and its siblings, so mark both stale
  // with the tasks.
  const refreshDocumentsAndTasks = () =>
    Promise.all([
      invalidateQueryKeys(queryClient, [
        consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.byDocumentId.get.queryKey(
          {
            input: {
              params: { control_space_id: knowledgeSpaceId, document_id: currentDocument.id },
            },
          },
        ),
        consoleQuery.knowledgeFs.spaces.byControlSpaceId.logicalDocuments.get.key({
          input: { params: { control_space_id: knowledgeSpaceId } },
          type: 'infinite',
        }),
      ]),
      refreshTasks(),
    ])
  const retryDocuments = () => {
    if (documentsQuery.isFetchNextPageError) return documentsQuery.fetchNextPage()
    return documentsQuery.refetch()
  }
  const drawerCloseButtonRef = useRef<HTMLButtonElement>(null)
  const taskQueryRetryButtonRef = useRef<HTMLButtonElement>(null)
  const documentQueryRetryButtonRef = useRef<HTMLButtonElement>(null)
  const loadMoreRequestedRef = useRef(false)
  const queryRetryFocusRequestedRef = useRef(false)
  const loadMoreButtonRef = useRef<HTMLButtonElement>(null)
  const [visibleTaskLimit, setVisibleTaskLimit] = useState(TASK_DRAWER_LIMIT)
  const documentTitles = useMemo(
    () => new Map(documents.map((document) => [document.id, document.title])),
    [documents],
  )
  const orderedBaseTasks = useMemo(
    () => selectTaskDrawerTasks(tasks, visibleTaskLimit),
    [tasks, visibleTaskLimit],
  )
  const hasMoreTasks =
    tasks.length > orderedBaseTasks.length ||
    hasNextTaskPage ||
    (hasUnresolvedTaskDocuments && hasNextDocumentPage)
  const orderedTasks = useTasksWithStreamProgress(orderedBaseTasks, taskProgressStore)
  const cancelActionCount = orderedTasks.filter(taskCanCancel).length
  const retryActionCount = orderedTasks.filter(taskCanRetry).length

  useEffect(() => {
    if (hasMoreTasks || !loadMoreRequestedRef.current) return
    loadMoreRequestedRef.current = false
    drawerCloseButtonRef.current?.focus()
  }, [hasMoreTasks])

  useEffect(() => {
    const queryRetryVisible = taskQueryError || (documentQueryError && hasUnresolvedTaskDocuments)
    if (!queryRetryFocusRequestedRef.current) return
    if (queryRetryVisible) {
      if (taskQueryError) taskQueryRetryButtonRef.current?.focus()
      else documentQueryRetryButtonRef.current?.focus()
      return
    }
    queryRetryFocusRequestedRef.current = false
    drawerCloseButtonRef.current?.focus()
  }, [documentQueryError, hasUnresolvedTaskDocuments, taskQueryError])

  return (
    <>
      <SheetHeader>
        <SheetTitle>{t(($) => $.backgroundTasks)}</SheetTitle>
        <SheetDescription>
          {t(($) => $.backgroundTasksDescription, { ns: 'knowledgeTasks' })}
        </SheetDescription>
        {readOnlyReason && (
          <p
            className="mt-1.5 inline-flex items-center gap-1.5 system-xs-regular text-text-warning"
            role="status"
          >
            <span aria-hidden className="i-ri-lock-line size-3.5" />
            {readOnlyReason}
          </p>
        )}
        <SheetHeaderCloseButton
          ref={drawerCloseButtonRef}
          id={DOCUMENT_TASK_DRAWER_CLOSE_ID}
          aria-label={tCommon(($) => $['operation.close'])}
        />
      </SheetHeader>
      <SheetBody>
        {taskQueryError && (
          <div className="mb-3 rounded-xl border border-divider-regular p-4" role="alert">
            <p className="system-xs-regular text-text-destructive">
              {t(($) => $.tasksErrorDescription)}
            </p>
            <Button
              ref={taskQueryRetryButtonRef}
              aria-label={`${tCommon(($) => $['operation.retry'])} · ${t(($) => $.tasksErrorDescription)}`}
              className="mt-3"
              loading={taskQueryFetching}
              size="sm"
              onBlur={(event) => {
                if (event.relatedTarget) queryRetryFocusRequestedRef.current = false
              }}
              onClick={() => {
                queryRetryFocusRequestedRef.current = true
                void retryTasks()
              }}
            >
              {tCommon(($) => $['operation.retry'])}
            </Button>
          </div>
        )}
        {documentQueryError && hasUnresolvedTaskDocuments && (
          <div className="mb-3 rounded-xl border border-divider-regular p-4" role="alert">
            <p className="system-xs-regular text-text-destructive">
              {t(($) => $.documentsErrorDescription)}
            </p>
            <Button
              ref={documentQueryRetryButtonRef}
              aria-label={`${tCommon(($) => $['operation.retry'])} · ${t(($) => $.documentsErrorDescription)}`}
              className="mt-3"
              loading={documentQueryFetching}
              size="sm"
              onBlur={(event) => {
                if (event.relatedTarget) queryRetryFocusRequestedRef.current = false
              }}
              onClick={() => {
                queryRetryFocusRequestedRef.current = true
                void retryDocuments()
              }}
            >
              {tCommon(($) => $['operation.retry'])}
            </Button>
          </div>
        )}
        {taskQueryPending && !orderedTasks.length ? (
          <div className="flex min-h-40 items-center justify-center">
            <LoadingPlaceholder />
          </div>
        ) : orderedTasks.length ? (
          <ul>
            {orderedTasks.map((task) => (
              <DocumentTaskRow
                key={task.id}
                cancelActionCount={cancelActionCount}
                documentTitle={task.documentId ? documentTitles.get(task.documentId) : undefined}
                documentsPending={documentsPending}
                onFailed={refreshDocumentsAndTasks}
                retryActionCount={retryActionCount}
                task={task}
              />
            ))}
          </ul>
        ) : !taskQueryError && !hasMoreTasks ? (
          <p className="py-16 text-center system-xs-regular text-text-tertiary">
            {t(($) => $.noBackgroundTasks, { ns: 'knowledgeTasks' })}
          </p>
        ) : null}
        {hasMoreTasks && (
          <div className="mt-4 flex justify-center">
            <Button
              ref={loadMoreButtonRef}
              loading={isFetchingNextTaskPage || isFetchingNextDocumentPage}
              onBlur={() => {
                loadMoreRequestedRef.current = false
              }}
              onClick={() => {
                loadMoreRequestedRef.current = document.activeElement === loadMoreButtonRef.current
                if (tasks.length <= orderedBaseTasks.length && hasNextTaskPage) void loadMoreTasks()
                if (hasUnresolvedTaskDocuments && hasNextDocumentPage)
                  void documentsQuery.fetchNextPage()
                setVisibleTaskLimit((current) => current + TASK_DRAWER_LIMIT)
              }}
            >
              {t(($) => $.loadMore)}
            </Button>
          </div>
        )}
      </SheetBody>
    </>
  )
}
