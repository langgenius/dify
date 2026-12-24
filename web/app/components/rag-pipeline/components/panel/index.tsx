import type { PanelProps } from '@/app/components/workflow/panel'
import { lazy, memo, Suspense, useMemo } from 'react'
import Panel from '@/app/components/workflow/panel'
import { useStore } from '@/app/components/workflow/store/workflow'

const Record = lazy(() => import('@/app/components/workflow/panel/record'))
const TestRunPanel = lazy(() => import('./test-run'))
const InputFieldPanel = lazy(() => import('./input-field'))
const GlobalVariablePanel = lazy(
  () => import('@/app/components/workflow/panel/global-variable-panel'),
)
const RagPipelinePanelOnRight = () => {
  const historyWorkflowData = useStore((s) => s.historyWorkflowData)
  const showDebugAndPreviewPanel = useStore((s) => s.showDebugAndPreviewPanel)
  const showGlobalVariablePanel = useStore((s) => s.showGlobalVariablePanel)

  return (
    <>
      {historyWorkflowData && (
        <Suspense fallback={null}>
          <Record />
        </Suspense>
      )}
      {showDebugAndPreviewPanel && (
        <Suspense fallback={null}>
          <TestRunPanel />
        </Suspense>
      )}
      {showGlobalVariablePanel && (
        <Suspense fallback={null}>
          <GlobalVariablePanel />
        </Suspense>
      )}
    </>
  )
}

const RagPipelinePanelOnLeft = () => {
  const showInputFieldPanel = useStore((s) => s.showInputFieldPanel)
  return showInputFieldPanel ? (
    <Suspense fallback={null}>
      <InputFieldPanel />
    </Suspense>
  ) : null
}

const RagPipelinePanel = () => {
  const versionHistoryPanelProps = useMemo(() => {
    return {
      latestVersionId: '',
    }
  }, [])

  const panelProps: PanelProps = useMemo(() => {
    return {
      components: {
        left: <RagPipelinePanelOnLeft />,
        right: <RagPipelinePanelOnRight />,
      },
      versionHistoryPanelProps,
    }
  }, [versionHistoryPanelProps])

  return <Panel {...panelProps} />
}

export default memo(RagPipelinePanel)
