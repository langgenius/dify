import type { PanelProps } from '@/app/components/workflow/panel'
import type { InputVar } from '@/models/pipeline'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { lazy, memo, Suspense, useMemo } from 'react'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import { snippetIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import Panel from '@/app/components/workflow/panel'
import { useStore } from '@/app/components/workflow/store/workflow'
import { consoleQuery } from '@/service/console'

const Record = lazy(() => import('@/app/components/workflow/panel/record'))
const SnippetRunPanel = lazy(() => import('./snippet-run-panel'))

type SnippetWorkflowPanelProps = {
  fields: InputVar[]
} & Pick<NonNullable<PanelProps['versionHistoryPanelProps']>, 'onExportDSL'>

const SnippetPanelOnRight = ({ fields }: Pick<SnippetWorkflowPanelProps, 'fields'>) => {
  const { snippetId } = useAtomValue(snippetIdentityAtom)
  const { data: isEvaluationVisible = false } = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectEvaluationEntryVisible }),
  )
  const historyWorkflowData = useStore((s) => s.historyWorkflowData)
  const showDebugAndPreviewPanel = useStore((s) => s.showDebugAndPreviewPanel)

  return (
    <>
      {historyWorkflowData && (
        <Suspense fallback={null}>
          <Record />
        </Suspense>
      )}
      {showDebugAndPreviewPanel && (
        <Suspense fallback={null}>
          <SnippetRunPanel
            fields={fields}
            evaluationHref={isEvaluationVisible ? `/snippets/${snippetId}/evaluation` : undefined}
          />
        </Suspense>
      )}
    </>
  )
}

const SnippetWorkflowPanel = ({ fields, onExportDSL }: SnippetWorkflowPanelProps) => {
  const versionHistoryPanelProps = useMemo(() => {
    return {
      latestVersionId: '',
      onExportDSL,
    }
  }, [onExportDSL])

  const panelProps: PanelProps = useMemo(() => {
    return {
      components: {
        right: <SnippetPanelOnRight fields={fields} />,
      },
      versionHistoryPanelProps,
    }
  }, [fields, versionHistoryPanelProps])

  return <Panel {...panelProps} />
}

export default memo(SnippetWorkflowPanel)
