import type { ReactNode } from 'react'
import type { DifyBuilderRuntime } from '../../state'
import type { SessionView } from '../../types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createStore, Provider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DifyBuilderPanel from '..'
import {
  difyBuilderConversationHasMoreAtom,
  difyBuilderConversationLoadingAtom,
  difyBuilderSessionViewAtom,
} from '../../session/state'
import { difyBuilderRuntimeAtom } from '../../state'

// Conversation rendering and the disabled composer have independent owner tests.
// Keep the production panel, header, interaction, and animation real.
// boundary: conversation rendering has its own owner tests; this spec measures panel focus only.
vi.mock('../../conversation', () => ({ DifyBuilderConversation: () => null }))
// boundary: the disabled composer has its own owner tests; a native textarea keeps the focus order real.
vi.mock('../../composer', () => ({
  default: ({ children }: { children: ReactNode }) => (
    <>
      {children}
      <textarea aria-label="Message" disabled />
    </>
  ),
}))
// boundary: the panel's close action writes to the workflow app store, which needs the full canvas host.
vi.mock('@/app/components/workflow-app/store/workflow', () => ({
  useWorkflowAppSelector: <T,>(
    selector: (state: { setShowDifyBuilderPanel: (show: boolean) => void }) => T,
  ) => selector({ setShowDifyBuilderPanel: vi.fn() }),
}))

const createRuntime = (
  session: Partial<DifyBuilderRuntime['session']> = {},
): DifyBuilderRuntime => ({
  appId: 'app-1',
  canEdit: true,
  enabled: true,
  getCanvasSnapshot: () => ({ nodes: [], edges: [], isChatflow: false }),
  retryCanvasRefresh: vi.fn(),
  session: {
    getTrace: () => ({ entries: [], truncated: false }),
    loadOlderConversation: async () => true,
    onCanvasRefreshed: vi.fn(),
    refresh: async () => true,
    reset: vi.fn(),
    clearConversation: async () => true,
    abandonTask: async () => true,
    restore: async () => true,
    stopTask: async () => true,
    resumeTask: async () => true,
    runAction: async () => true,
    sendMessage: async () => true,
    startBuild: async () => true,
    startChecklistFix: async () => true,
    startEdit: async () => true,
    startFix: async () => true,
    updateModel: async () => true,
    ...session,
  },
  setShowPanel: vi.fn(),
})

it('moves focus before making a submitted interaction inert and preserves its animated lifetime', async () => {
  // Chromium's inert focus eviction and native Tab order expose an attribute update
  // that runs before focus transfer; the unit DOM does not implement that eviction.
  const store = createStore()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  store.set(queryClientAtom, queryClient)
  const view: SessionView = {
    actions: [{ id: 'approve_plan', label: 'Approve plan', kind: 'primary' }],
    active_interaction: null,
    app_revision: { current: 'hash-1', conflicted: false },
    canvas_read_only: false,
    conversation_last_seq: 0,
    decision: {
      title: 'Is this workflow plan ready to apply?',
      description: 'Choose one option to continue.',
      default_option_id: 'approve_plan',
      options: [{ id: 'approve_plan', label: 'Approve plan', is_default: true }],
      submit: { id: 'confirm', label: 'Submit', kind: 'primary' },
    },
    interrupted: false,
    phase: 'plan',
    reply_language: '',
    run_status: 'waiting_confirmation',
    session_id: 'session-1',
    version: 1,
  }
  store.set(difyBuilderSessionViewAtom, view)
  let finishAction!: (submitted: boolean) => void
  const action = new Promise<boolean>((resolve) => {
    finishAction = resolve
  })
  store.set(difyBuilderRuntimeAtom, createRuntime({ runAction: () => action }))
  const screen = await render(
    <QueryClientProvider client={queryClient}>
      <Provider store={store}>
        <div className="h-160 w-100">
          <DifyBuilderPanel />
          <button type="button">After builder</button>
        </div>
      </Provider>
    </QueryClientProvider>,
  )
  const submit = screen.getByRole('button', { name: 'Approve plan' })
  await expect.element(submit).toBeVisible()
  const submitElement = submit.element()

  try {
    await submit.click()

    const title = screen.getByRole('heading', {
      level: 2,
      name: 'difyBuilder.panelTitle',
    })
    await expect.element(title).toHaveFocus()
    await expect.poll(() => submitElement.checkVisibility({ checkOpacity: true })).toBe(false)
    expect(submitElement.isConnected).toBe(true)
    await expect.element(screen.getByRole('textbox', { name: 'Message' })).toBeDisabled()

    await userEvent.tab()
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.more' }))
      .toHaveFocus()
    await userEvent.tab()
    await expect
      .element(screen.getByRole('button', { name: 'difyBuilder.helpTitle' }))
      .toHaveFocus()
    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'difyBuilder.reset' })).toHaveFocus()
    await userEvent.tab()
    await expect
      .element(screen.getByRole('button', { name: 'common.operation.close' }))
      .toHaveFocus()
    await userEvent.tab()
    const after = screen.getByRole('button', { name: 'After builder' })
    await expect.element(after).toHaveFocus()
    submitElement.focus()
    await expect.element(after).toHaveFocus()

    finishAction(false)
    await expect.element(submit).toBeVisible()
    await expect.poll(() => submitElement.checkVisibility({ checkOpacity: true })).toBe(true)
    await userEvent.tab({ shift: true })
    await expect.element(submit).toHaveFocus()
  } finally {
    finishAction(false)
    await action
    queryClient.clear()
  }
})

it('retains focus and the tab stop while loading older conversation and blocks repeated activation', async () => {
  // Loading must retain Chromium's real native focus and tab order in the production panel.
  const store = createStore()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  store.set(queryClientAtom, queryClient)
  store.set(difyBuilderSessionViewAtom, {
    canvas_read_only: false,
    conversation_last_seq: 5,
    interrupted: false,
    phase: 'plan',
    reply_language: '',
    run_status: 'waiting_input',
    session_id: 'session-1',
    version: 1,
  })
  store.set(difyBuilderConversationHasMoreAtom, true)
  let finishLoading!: (loaded: boolean) => void
  const request = new Promise<boolean>((resolve) => {
    finishLoading = resolve
  })
  const loadOlderConversation = vi.fn(async () => {
    store.set(difyBuilderConversationLoadingAtom, true)
    try {
      return await request
    } finally {
      store.set(difyBuilderConversationLoadingAtom, false)
    }
  })
  store.set(difyBuilderRuntimeAtom, createRuntime({ loadOlderConversation }))
  const screen = await render(
    <QueryClientProvider client={queryClient}>
      <Provider store={store}>
        <div className="h-160 w-100">
          <DifyBuilderPanel />
          <button type="button">After builder</button>
        </div>
      </Provider>
    </QueryClientProvider>,
  )
  const more = screen.getByRole('button', { name: 'common.operation.more' }).nth(1)
  try {
    await expect.element(more).toBeVisible()
    more.element().focus()
    await userEvent.keyboard('{Enter}')
    await expect.element(more).toHaveAttribute('aria-disabled', 'true')
    await expect.element(more).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(loadOlderConversation).toHaveBeenCalledOnce()

    await userEvent.tab()
    await expect.element(screen.getByRole('button', { name: 'After builder' })).toHaveFocus()
    await userEvent.tab({ shift: true })
    await expect.element(more).toHaveFocus()

    finishLoading(true)
    await expect.element(more).not.toHaveAttribute('aria-disabled', 'true')
    await expect.element(more).toHaveFocus()
  } finally {
    finishLoading(false)
    await request
    queryClient.clear()
  }
})
