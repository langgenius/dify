import axe from 'axe-core'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { TestLexicalComposer } from '@/test/lexical'
import HistoryBlockComponent from '../component'
import { HistoryBlockNode } from '../node'

function DarkHistoryHarness() {
  return (
    <div className="bg-background-body p-4">
      <EventEmitterContextProvider>
        <TestLexicalComposer
          initialConfig={{
            namespace: 'history-block-dark',
            nodes: [HistoryBlockNode],
            onError: (error) => {
              throw error
            },
          }}
        >
          <HistoryBlockComponent
            nodeKey="history-node"
            roleName={{ user: 'User', assistant: 'Assistant' }}
            onEditRole={vi.fn()}
          />
        </TestLexicalComposer>
      </EventEmitterContextProvider>
    </div>
  )
}

it('renders history block chip and popover with dark-mode semantic tokens', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const screen = await render(<DarkHistoryHarness />)
  const trigger = page.getByRole('button', { name: 'common.operation.more' })
  await trigger.click()

  const modalTitle = page.getByText('common.promptEditor.history.modal.title')
  await expect.element(modalTitle).toBeVisible()
  const popoverCard = modalTitle.element().closest('.w-90') as HTMLElement
  expect(popoverCard).not.toBeNull()
  expect(getComputedStyle(popoverCard).backgroundColor).not.toBe('rgb(255, 255, 255)')

  const chipContrast = await axe.run(screen.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(chipContrast.violations).toEqual([])

  const popoverContrast = await axe.run(popoverCard, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(popoverContrast.violations).toEqual([])
})
