'use client'

import { useEffect, useMemo } from 'react'
import { useShallow } from 'zustand/react/shallow'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import EvaluationPlanGuard from '@/app/components/billing/evaluation-plan-guard'
import Evaluation from '@/app/components/evaluation'
import { buildSnippetDetailPayload, useSnippetApiDetail } from '@/service/use-snippets'
import SnippetLayout from './components/snippet-layout'
import { useSnippetDetailStore } from './store'

type SnippetEvaluationPageProps = {
  snippetId: string
}

const SnippetEvaluationPage = ({ snippetId }: SnippetEvaluationPageProps) => {
  const { data, isLoading } = useSnippetApiDetail(snippetId)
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

  useEffect(() => {
    reset()

    return () => reset()
  }, [reset, snippetId])

  useEffect(() => {
    if (!snippet) return

    setNavigationState({
      snippetId,
      snippet,
      readonly: true,
      onFieldsChange: undefined,
    })
  }, [setNavigationState, snippet, snippetId])

  if (isLoading || !snippet) {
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
