import { act } from '@testing-library/react'
import { renderWorkflowHook } from '../../../../__tests__/workflow-test-env'
import { nodePanelWidthStorage } from '../../../../persistence/local-storage-options'
import { useNodePanelWidth } from '../use-node-panel-width'

it('follows a drag for every reader and stores the width only when it is committed', () => {
  nodePanelWidthStorage.set(500)
  const { result } = renderWorkflowHook(
    () => ({ panel: useNodePanelWidth(), preview: useNodePanelWidth() }),
    { initialStoreState: { workflowCanvasWidth: 1400 } },
  )

  act(() => result.current.panel.setDraftWidth(650))
  expect(result.current.preview.width).toBe(650)
  expect(nodePanelWidthStorage.get()).toBe(500)

  act(() => result.current.panel.commitWidth(700))
  expect(result.current.preview.width).toBe(700)
  expect(nodePanelWidthStorage.get()).toBe(700)
})
