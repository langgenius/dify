import type { ChecklistItem } from '@/app/components/workflow/hooks/use-checklist'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { renderWorkflowFlowComponent as render } from '@/app/components/workflow/__tests__/workflow-test-env'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { BlockEnum } from '@/app/components/workflow/types'
import { difyBuilderSessionBusyAtom } from '@/features/dify-builder/session/state'
import {
  difyBuilderChecklistErrorsAtom,
  difyBuilderRuntimeAtom,
} from '@/features/dify-builder/state'
import { createConsoleQueryClient, seedFeatures } from '@/test/console/query-data'
import { createDifyBuilderRuntime } from '@/test/fixtures/dify-builder'
import { DifyBuilderChecklist as WorkflowChecklist } from '../checklist'

const mockChecklistItems: ChecklistItem[] = [
  {
    id: 'plugin-1',
    type: BlockEnum.Tool,
    title: 'Missing Plugin',
    errorMessages: [],
    canNavigate: false,
    isPluginMissing: true,
  },
  {
    id: 'node-1',
    type: BlockEnum.LLM,
    title: 'Broken Node',
    errorMessages: ['Needs configuration'],
    canNavigate: true,
    isPluginMissing: false,
  },
]

const mockHandleNodeSelect = vi.fn()
const mockStartChecklistFix = vi.fn(async () => true)

const renderChecklist = (
  props: React.ComponentProps<typeof WorkflowChecklist>,
  { busy = false, canEdit = true, enabled = true, depthLimit = 10 } = {},
) => {
  const store = createStore()
  const queryClient = createConsoleQueryClient()
  seedFeatures(queryClient, { workflow_max_tree_depth: depthLimit })
  store.set(queryClientAtom, queryClient)
  store.set(editorResourceAtom, {
    kind: 'app',
    appId: 'app-1',
    mode: 'workflow',
    collaborationEnabled: false,
  })
  store.set(
    difyBuilderRuntimeAtom,
    createDifyBuilderRuntime({
      canEdit,
      enabled,
      session: { startChecklistFix: mockStartChecklistFix },
    }),
  )
  store.set(difyBuilderSessionBusyAtom, busy)
  return {
    ...render(
      <Provider store={store}>
        <WorkflowChecklist {...props} />
      </Provider>,
      { queryClient },
    ),
    builderStore: store,
  }
}

vi.mock(import('@/app/components/workflow/hooks/use-checklist'), async (importOriginal) => ({
  ...(await importOriginal()),
  useChecklist: () => ({
    needWarningNodes: mockChecklistItems,
    displayItems: mockChecklistItems,
    testConnections: new Map(),
    maxDepth: 3,
  }),
}))

vi.mock('@/app/components/workflow/hooks/use-nodes-interactions', () => ({
  useNodesInteractions: () => ({
    handleNodeSelect: mockHandleNodeSelect,
  }),
}))

describe('Builder checklist fixes', () => {
  it('shows the tenant depth limit alongside fixable node warnings', async () => {
    const user = userEvent.setup()
    renderChecklist({ disabled: false }, { depthLimit: 2 })
    await user.click(screen.getByRole('button', { name: 'workflow.panel.checklist 3' }))
    expect(screen.getByText('workflow.panel.longestPathOverLimit:{"limit":2}')).toBeVisible()
    expect(screen.getByRole('button', { name: 'difyBuilder.fixRun' })).toBeEnabled()
  })

  it('should start a checklist fix from the entry at the bottom of the list', async () => {
    const user = userEvent.setup()
    const { builderStore: store } = renderChecklist({ disabled: false })

    await user.click(screen.getByRole('button', { name: 'workflow.panel.checklist 2' }))
    await user.click(screen.getByRole('button', { name: 'difyBuilder.fixRun' }))

    expect(screen.getByRole('button', { name: 'workflow.panel.checklist 2' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(mockStartChecklistFix).toHaveBeenCalledWith(
      'app-1',
      [
        expect.objectContaining({
          node_id: 'node-1',
          messages: ['Needs configuration'],
        }),
      ],
      undefined,
    )
    expect(store.get(difyBuilderChecklistErrorsAtom)).toEqual([
      expect.objectContaining({ node_id: 'node-1', messages: ['Needs configuration'] }),
    ])
  })

  it('should hide checklist Fix while Builder is disabled', async () => {
    const user = userEvent.setup()
    renderChecklist({ disabled: false }, { enabled: false })

    await user.click(screen.getByRole('button', { name: 'workflow.panel.checklist 2' }))

    expect(screen.queryByRole('button', { name: 'difyBuilder.fixRun' })).not.toBeInTheDocument()
  })

  it('should keep checklist Fix disabled without edit access or while the session is busy', async () => {
    const user = userEvent.setup()
    const { unmount } = renderChecklist({ disabled: false }, { canEdit: false })

    await user.click(screen.getByRole('button', { name: 'workflow.panel.checklist 2' }))
    expect(screen.getByRole('button', { name: 'difyBuilder.fixRun' })).toBeDisabled()

    unmount()
    renderChecklist({ disabled: false }, { busy: true })
    await user.click(screen.getByRole('button', { name: 'workflow.panel.checklist 2' }))
    expect(screen.getByRole('button', { name: 'difyBuilder.fixRun' })).toBeDisabled()
  })
})
