import type { ChecklistItem } from '../../../hooks/use-checklist'
import { noop } from 'es-toolkit/function'
import { useRef } from 'react'
import { ReactFlowProvider } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createFeaturesStore, FeaturesContext } from '@/app/components/base/features/store'
import { TEST_APP_ID } from '@/test/console/ids'
import { createTestNavigation } from '@/test/next-navigation'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import {
  createStoresFromOptions,
  createWorkflowWrapper,
} from '../../../__tests__/workflow-test-providers'
import { BlockEnum } from '../../../types'
import { useTestConnections } from '../../test-connections/use-test-connections'
import ChatWrapper from '../chat-wrapper'

const send = vi.hoisted(() => vi.fn())

// boundary: seed a previous response without a draft chat stream.
vi.mock('../hooks', () => ({
  useChat: () => ({
    chatList: [
      { id: 'question', content: 'Hello', isAnswer: false },
      { id: 'answer', content: 'Hello again', isAnswer: true, parentMessageId: 'question' },
    ],
    handleSend: send,
  }),
}))

const checklistIssue: ChecklistItem = {
  id: 'agent',
  type: BlockEnum.Agent,
  title: 'Agent',
  errorMessages: ['Select a model'],
  canNavigate: true,
}

function Preview() {
  const connections = useTestConnections()
  const chatRef = useRef(null)

  return (
    <ChatWrapper
      ref={chatRef}
      connections={connections}
      showConversationVariableModal={false}
      onConversationModalHide={noop}
      showInputsFieldsPanel={false}
      onHide={noop}
    />
  )
}

it('explains the checklist error and blocks sending and regeneration in an open Preview', async () => {
  onTestFinished(guardUnexpectedFetch())
  const stores = createStoresFromOptions({
    initialStoreState: { checklistItems: [checklistIssue] },
  })
  const Wrapper = createWorkflowWrapper(stores, undefined, undefined, {
    kind: 'app',
    appId: TEST_APP_ID,
    mode: 'advanced-chat',
  })
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })

  await render(
    <NavigationProvider>
      <Wrapper>
        <FeaturesContext value={createFeaturesStore()}>
          <ReactFlowProvider>
            <div className="h-120">
              <Preview />
            </div>
          </ReactFlowProvider>
        </FeaturesContext>
      </Wrapper>
    </NavigationProvider>,
  )

  await expect.element(page.getByRole('status')).toHaveTextContent('Agent Select a model')
  await expect.element(page.getByRole('textbox')).toBeDisabled()
  await expect.element(page.getByRole('button', { name: 'common.operation.send' })).toBeDisabled()
  await page.getByText('Hello again').hover()
  await expect
    .element(page.getByRole('button', { name: 'common.operation.regenerate' }))
    .not.toBeInTheDocument()
  expect(send).not.toHaveBeenCalled()
})
