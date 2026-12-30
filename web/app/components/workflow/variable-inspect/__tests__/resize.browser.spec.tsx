import { userEvent } from 'vite-plus/test/browser'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { variableInspectPanelHeightStorage } from '../../persistence/local-storage-options'
import { useStore } from '../../store/workflow'
import VariableInspectPanel from '../index'

// boundary: the panel's content loads its own data and does not affect resizing.
vi.mock('../panel', () => ({ default: () => <div>Variables</div> }))

function OpenButton() {
  const setShow = useStore((s) => s.setShowVariableInspectPanel)
  return (
    <button type="button" onClick={() => setShow(true)}>
      Open variables
    </button>
  )
}

it('resizes by dragging its top edge when it is opened after the canvas', async () => {
  variableInspectPanelHeightStorage.set(200)
  const screen = await renderWorkflowBrowserComponent(
    <>
      <OpenButton />
      <div style={{ height: 300 }} />
      <VariableInspectPanel />
    </>,
    { initialStoreState: { workflowCanvasHeight: 600 } },
  )
  await screen.getByRole('button', { name: 'Open variables' }).click()
  const handle = screen.getByRole('separator', {
    name: 'workflowDebug.debug.variableInspect.title',
  })
  await expect.element(handle).toHaveAttribute('aria-valuenow', '200')

  const save = vi.spyOn(variableInspectPanelHeightStorage, 'set')
  await userEvent.dragAndDrop(handle, screen.getByRole('button', { name: 'Open variables' }), {
    steps: 8,
  })

  await expect
    .poll(() => Number(handle.element().getAttribute('aria-valuenow')))
    .toBeGreaterThan(300)
  expect(save).toHaveBeenCalledOnce()
})

it('keeps the preferred height when the handle is only pressed in a short window', async () => {
  variableInspectPanelHeightStorage.set(500)
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ paddingTop: 100 }}>
      <VariableInspectPanel />
    </div>,
    { initialStoreState: { workflowCanvasHeight: 300, showVariableInspectPanel: true } },
  )
  const handle = screen.getByRole('separator', {
    name: 'workflowDebug.debug.variableInspect.title',
  })
  await expect.element(handle).toHaveAttribute('aria-valuenow', '240')

  await handle.click()

  expect(variableInspectPanelHeightStorage.get()).toBe(500)
})
