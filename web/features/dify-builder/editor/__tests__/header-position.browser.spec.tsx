import { Button } from '@langgenius/dify-ui/button'
import ReactFlow, { ReactFlowProvider } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createWorkflowAppStore as createWorkflowStore } from '@/app/components/workflow-app/__tests__/workflow-store'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import Header from '@/app/components/workflow/header/index'
import { createHooksStore, HooksStoreContext } from '@/app/components/workflow/hooks-store/store'
import { WorkflowContext } from '@/app/components/workflow/store/workflow'
import DifyBuilderPanelToggle from '../panel-toggle'
import 'reactflow/dist/style.css'

// boundary: load the real en-US copy so header reflow is measured at production text lengths.
vi.mock('react-i18next', async () => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: workflow } = await import('@/i18n/locales/en-US/workflow.json')
  const { default: difyBuilder } = await import('@/i18n/locales/en-US/dify-builder.json')
  return createReactI18nextMock({
    ...workflow,
    'difyBuilder.buttonTooltip': difyBuilder.buttonTooltip,
  })
})

// boundary: edit permission comes from the full workflow canvas runtime, which this layout spec does not mount.
vi.mock('@/app/components/workflow/hooks/use-workflow', () => ({
  useNodesReadOnly: () => ({ nodesReadOnly: false }),
}))

// boundary: node selection drives the canvas runtime; the header only needs a callable.
vi.mock('@/app/components/workflow/hooks/use-nodes-interactions', () => ({
  useNodesInteractions: () => ({ handleNodeSelect: vi.fn() }),
}))

// boundary: draft backup ends in a network save.
vi.mock('@/app/components/workflow/hooks/use-workflow-run', () => ({
  useWorkflowRun: () => ({ handleBackupDraft: vi.fn() }),
}))

// boundary: node scrolling moves the ReactFlow viewport, outside the header layout.
vi.mock('@/app/components/workflow/utils/node-navigation', () => ({
  scrollToWorkflowNode: vi.fn(),
}))

// boundary: RAG pipeline input panels are not mounted in this workflow header.
vi.mock('@/app/components/rag-pipeline/hooks/use-input-field-panel', () => ({
  useInputFieldPanel: () => ({ closeAllInputFieldPanels: vi.fn() }),
}))

// boundary: fix the timezone-dependent time label so positions are stable across machines.
vi.mock('@/hooks/use-timestamp', () => ({
  default: () => ({
    formatTime: (timestamp: number) => new Date(timestamp * 1000).toISOString().slice(11, 19),
  }),
}))

// boundary: fix the relative save time so the label width is deterministic.
vi.mock('@/hooks/use-format-time-from-now', () => ({
  useFormatTimeFromNow: () => ({ formatTimeFromNow: () => '42 minutes ago' }),
}))

// These independently tested features do not own the header's column layout.
// boundary: collaborator presence needs a realtime connection and does not own the header columns.
vi.mock('@/app/components/workflow/header/online-users', () => ({ default: () => null }))
// boundary: run controls have their own specs; a fixed-size stand-in keeps the column width real.
vi.mock('@/app/components/workflow/header/run-and-history', () => ({
  default: () => <div className="h-8 w-50">Run controls</div>,
}))

describe('Workflow header positioning', () => {
  // Browser-owned: text reflow and the resulting positions of neighboring controls.
  it.each([
    { width: 1648, builderOpen: false },
    { width: 774, builderOpen: true },
  ])(
    'keeps navigation still when save status changes at $width px',
    async ({ width, builderOpen }) => {
      await page.viewport(1800, 800)
      const store = createWorkflowStore()
      store.setState({
        draftUpdatedAt: Date.UTC(2026, 8, 11, 3, 1, 12),
        publishedAt: 0,
        showDifyBuilderPanel: builderOpen,
      })
      const hooksStore = createHooksStore({})
      const screen = await render(
        <WorkflowContext value={store}>
          <HooksStoreContext value={hooksStore}>
            <section aria-label="Workflow canvas" className="relative h-100" style={{ width }}>
              <ReactFlowProvider>
                <ReactFlow
                  nodes={[
                    { id: 'selected-node', position: { x: 0, y: 100 }, data: { selected: true } },
                  ]}
                />
                <EditorResourceScope
                  resource={{
                    kind: 'app',
                    appId: 'app-1',
                    mode: 'workflow',
                    collaborationEnabled: false,
                  }}
                >
                  <Header
                    normal={{
                      components: {
                        middle: <Button>Publish</Button>,
                        actions: <DifyBuilderPanelToggle />,
                      },
                    }}
                  />
                </EditorResourceScope>
              </ReactFlowProvider>
            </section>
          </HooksStoreContext>
        </WorkflowContext>,
      )
      const navigation = screen.getByRole('button', { name: 'Scroll to selected node' })
      const initial = navigation.element().getBoundingClientRect()
      const canvas = screen
        .getByRole('region', { name: 'Workflow canvas' })
        .element()
        .getBoundingClientRect()
      const status = screen.getByRole('status', { name: 'Workflow save status' })

      store.getState().setPublishedAt(Date.UTC(2026, 8, 11, 2, 19, 12) / 1000)
      store.getState().setIsSyncingWorkflowDraft(true)
      await expect.element(status).toMatchTextContent(/Syncing data/)
      const statusText = document.createRange()
      statusText.selectNodeContents(status.element())
      expect(navigation.element().getBoundingClientRect().x).toBe(initial.x)
      expect(navigation.element().getBoundingClientRect().y).toBe(initial.y)
      expect(statusText.getBoundingClientRect().right).toBeLessThanOrEqual(initial.left)
      expect(statusText.getBoundingClientRect().top).toBeGreaterThanOrEqual(canvas.top)

      store.getState().setDraftUpdatedAt(Date.UTC(2026, 8, 11, 3, 2, 58) / 1000)
      store.getState().setIsSyncingWorkflowDraft(false)
      await expect.element(status).toMatchTextContent(/03:02:58/)
      expect(navigation.element().getBoundingClientRect().x).toBe(initial.x)
      expect(navigation.element().getBoundingClientRect().y).toBe(initial.y)

      const runControls = screen.getByText('Run controls').element().getBoundingClientRect()
      const builder = screen.getByRole('button', { name: /app builder/i })
      expect(status.element().getBoundingClientRect().right).toBeLessThanOrEqual(initial.left)
      expect(initial.right).toBeLessThanOrEqual(runControls.left)
      expect(builder.element().getBoundingClientRect().right).toBeLessThanOrEqual(canvas.right)
      await navigation.click()
      await builder.click()
      await expect.element(builder).toHaveAttribute('aria-expanded', String(!builderOpen))
    },
  )
})
