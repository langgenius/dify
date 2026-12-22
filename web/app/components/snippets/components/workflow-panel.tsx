'use client'

import type { PanelProps } from '@/app/components/workflow/panel'
import type { InputVar } from '@/models/pipeline'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useMemo } from 'react'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import { snippetIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import Panel from '@/app/components/workflow/panel'
import { useStore } from '@/app/components/workflow/store/workflow'
import dynamic from '@/next/dynamic'
import { consoleQuery } from '@/service/console'

const Record = dynamic(() => import('@/app/components/workflow/panel/record'), {
  ssr: false,
})
const SnippetRunPanel = dynamic(() => import('./snippet-run-panel'), {
  ssr: false,
})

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
      {historyWorkflowData && <Record />}
      {showDebugAndPreviewPanel && (
        <SnippetRunPanel
          fields={fields}
          evaluationHref={isEvaluationVisible ? `/snippets/${snippetId}/evaluation` : undefined}
        />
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
