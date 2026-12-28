import type { SnippetWorkflow } from '@/types/snippet'
import { skipToken, useQuery } from '@tanstack/react-query'
import isEqual from 'fast-deep-equal'
import { useEffect, useMemo, useState } from 'react'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { importedSnippetDraft } from '@/app/components/workflow/utils/imported-draft'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import {
  fetchSnippetDraftWorkflow,
  snippetPublishedWorkflowQueryOptions,
} from '@/service/snippet-queries'
import { buildSnippetDetailPayload } from '../utils/snippet-detail-payload'

const normalizeNodesDefaultConfigs = (nodesDefaultConfigs: unknown) => {
  if (!nodesDefaultConfigs || typeof nodesDefaultConfigs !== 'object') return {}

  if (!Array.isArray(nodesDefaultConfigs)) return nodesDefaultConfigs as Record<string, unknown>

  return nodesDefaultConfigs.reduce(
    (acc, item) => {
      if (
        item &&
        typeof item === 'object' &&
        'type' in item &&
        'config' in item &&
        typeof item.type === 'string'
      ) {
        acc[item.type] = item.config
      }

      return acc
    },
    {} as Record<string, unknown>,
  )
}

const getComparableWorkflowData = (workflow?: SnippetWorkflow | null) => {
  return {
    graph: workflow?.graph ?? {},
    inputFields: Array.isArray(workflow?.input_fields) ? workflow.input_fields : [],
  }
}

/** How the draft request of a snippet ended. Without `data` the snippet has no draft yet. */
type SettledDraft = {
  snippetId: string
  data?: SnippetWorkflow
  error?: Error
}

export const useSnippetInit = (snippetId: string) => {
  const workflowStore = useWorkflowStore()
  const snippetApiDetail = useQuery(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.get.queryOptions({
      input: snippetId ? { params: { snippet_id: snippetId } } : skipToken,
    }),
  )
  const [settledDraft, setSettledDraft] = useState<SettledDraft>()
  const defaultBlockConfigsQuery = useQuery(
    consoleQuery.snippets.bySnippetId.workflows.defaultWorkflowBlockConfigs.get.queryOptions({
      input: snippetId ? { params: { snippet_id: snippetId } } : skipToken,
    }),
  )
  const publishedWorkflowQuery = useQuery(snippetPublishedWorkflowQueryOptions(snippetId))

  useEffect(() => {
    if (defaultBlockConfigsQuery.data === undefined) return

    workflowStore.setState({
      nodesDefaultConfigs: normalizeNodesDefaultConfigs(defaultBlockConfigsQuery.data),
    })
  }, [defaultBlockConfigsQuery.data, workflowStore])

  useEffect(() => {
    if (publishedWorkflowQuery.isLoading) return

    workflowStore.getState().setPublishedAt(publishedWorkflowQuery.data?.created_at ?? 0)
  }, [publishedWorkflowQuery.data?.created_at, publishedWorkflowQuery.isLoading, workflowStore])

  useEffect(() => {
    let ignore = false

    if (!snippetId) return

    const imported = importedSnippetDraft.take(snippetId)
    const draft = imported ? Promise.resolve(imported) : fetchSnippetDraftWorkflow(snippetId)
    draft
      .then((response) => {
        if (ignore) return

        if (response) {
          const { setDraftUpdatedAt, setSyncWorkflowDraftHash } = workflowStore.getState()

          setDraftUpdatedAt(response.updated_at)
          setSyncWorkflowDraftHash(response.hash)
        }

        workflowStore.setState({ isWorkflowDataLoaded: true })
        setSettledDraft({ snippetId, data: response })
      })
      .catch((error: Error) => {
        // `fetchSnippetDraftWorkflow` resolves with undefined for 404, so this
        // branch represents a real initialization failure rather than "no draft".
        if (ignore) return
        reportRequestError(error)
        setSettledDraft({ snippetId, error })
      })

    return () => {
      ignore = true
    }
  }, [snippetId, workflowStore])

  const currentDraft = settledDraft?.snippetId === snippetId ? settledDraft : undefined
  const isDraftWorkflowLoading = !!snippetId && !currentDraft
  const draftWorkflow = currentDraft?.data
  // Without the snippet or its draft there is no canvas to open.
  const error = (snippetApiDetail.data ? null : snippetApiDetail.error) ?? currentDraft?.error

  const data = useMemo(() => {
    if (
      snippetApiDetail.data &&
      !publishedWorkflowQuery.isLoading &&
      !isDraftWorkflowLoading &&
      !error
    ) {
      const publishedWorkflow = publishedWorkflowQuery.data
      const effectiveDraftWorkflow = draftWorkflow ?? publishedWorkflow

      return {
        snippet: buildSnippetDetailPayload(snippetApiDetail.data, publishedWorkflow).snippet,
        published: buildSnippetDetailPayload(snippetApiDetail.data, publishedWorkflow),
        draft: buildSnippetDetailPayload(snippetApiDetail.data, effectiveDraftWorkflow),
        draftWorkflow,
        publishedWorkflow,
        hasDraftChanges:
          !!draftWorkflow &&
          !isEqual(
            getComparableWorkflowData(draftWorkflow),
            getComparableWorkflowData(publishedWorkflow),
          ),
      }
    }

    return undefined
  }, [
    draftWorkflow,
    error,
    isDraftWorkflowLoading,
    publishedWorkflowQuery.data,
    publishedWorkflowQuery.isLoading,
    snippetApiDetail.data,
  ])

  return {
    data,
    error,
    isLoading:
      snippetApiDetail.isLoading || publishedWorkflowQuery.isLoading || isDraftWorkflowLoading,
  }
}
