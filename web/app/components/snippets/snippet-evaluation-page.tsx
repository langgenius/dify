import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { Navigate } from 'react-router'
import { useShallow } from 'zustand/react/shallow'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import Evaluation from '@/app/components/evaluation'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import SnippetLayout from './components/snippet-layout'
import { useSnippetDetailStore } from './store'
import { buildSnippetDetailPayload } from './utils/snippet-detail-payload'

type SnippetEvaluationPageProps = {
  snippetId: string
}

const SnippetEvaluationPage = ({ snippetId }: SnippetEvaluationPageProps) => {
  const { data, error } = useQuery(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.get.queryOptions({
      input: { params: { snippet_id: snippetId } },
      enabled: !!snippetId,
    }),
  )
  const { reset, setNavigationState } = useSnippetDetailStore(
    useShallow((state) => ({
      reset: state.reset,
      setNavigationState: state.setNavigationState,
    })),
  )
  const snippet = useMemo(() => {
    if (!data) return undefined

    return buildSnippetDetailPayload(data).snippet
  }, [data])

  // The route keys this page by snippet, so a snippet change remounts it.
  useEffect(() => {
    reset()

    return () => reset()
  }, [reset])

  useEffect(() => {
    if (!snippet) return

    setNavigationState({
      snippetId,
      snippet,
      readonly: true,
      onFieldsChange: undefined,
    })
  }, [setNavigationState, snippet, snippetId])

  if (!snippet) {
    if (error) {
      if (isNotFoundError(error)) return <Navigate to="/snippets" replace />
      throw error
    }

    return (
      <div className="flex h-full items-center justify-center bg-background-body">
        <LoadingPlaceholder />
      </div>
    )
  }

  return (
    <SnippetLayout snippetId={snippetId} snippet={snippet} section="evaluation">
      <EvaluationPlanGuard
        fallbackHref={`/snippets/${snippetId}/orchestrate`}
        resourceType="snippets"
      >
        <Evaluation resourceType="snippets" resourceId={snippetId} />
      </EvaluationPlanGuard>
    </SnippetLayout>
  )
}

export default SnippetEvaluationPage
