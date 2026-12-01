import type { ChatWithHistoryContextValue } from '../context'
import type { ConnectionsState } from '@/app/components/share/connections/use-connections'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createTestNavigation } from '@/test/next-navigation'
import { createTestQueryClient } from '@/test/query-client'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import ChatWrapper from '../chat-wrapper'
import { ChatWithHistoryContext } from '../context'
import {
  createChatAccountEntry,
  createChatConnections,
  createHistoryContext,
  withChatConnections,
} from './connection-fixture'

it('preserves the chat description when the account introduction is disabled', async () => {
  onTestFinished(guardUnexpectedFetch())
  const { NavigationProvider } = createTestNavigation({
    url: '/chat/test-token',
    params: { token: 'test-token' },
  })
  const title = 'Research assistant'
  const description = 'Find sources for your research.'
  const context: ChatWithHistoryContextValue = {
    ...createHistoryContext(),
    appData: {
      app_id: 'test-app',
      mode: 'advanced-chat',
      custom_config: null,
      site: { title, description },
    },
    currentConversationId: '',
    currentConversationItem: undefined,
  }
  const client = createTestQueryClient()
  const tree = (accountLoginEnabled: boolean) => (
    <QueryClientProvider client={client}>
      <NavigationProvider>
        {withChatConnections({
          entry: createChatAccountEntry(accountLoginEnabled),
          children: (
            // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector exposes its own Provider contract.
            <ChatWithHistoryContext.Provider value={context}>
              <ChatWrapper />
            </ChatWithHistoryContext.Provider>
          ),
        })}
      </NavigationProvider>
    </QueryClientProvider>
  )
  const screen = await render(tree(false))
  const appHeading = screen.getByRole('heading', { name: title })
  const appDescription = screen.getByText(description)
  await expect.element(appDescription).toBeVisible()
  await expect.element(appHeading).not.toBeInTheDocument()

  await screen.rerender(tree(true))
  await expect.element(appHeading).toBeVisible()
  await expect.element(appDescription).toBeVisible()
})

it('opens connection configuration from the disabled composer and restores normal input after connections become ready', async () => {
  onTestFinished(guardUnexpectedFetch())
  const { NavigationProvider } = createTestNavigation({
    url: '/chat/test-token',
    params: { token: 'test-token' },
  })
  // Chromium proves pointer hit testing over the native disabled textarea and
  // dialog keyboard activation / focus restoration through the real portal.
  const ready = createChatConnections()
  const missing = createChatConnections({
    canRun: false,
    runConfiguration: null,
    selections: {},
    services: ready.services.map((service) => ({
      ...service,
      selectedConnectionId: undefined,
      availableConnections: [],
    })),
  })
  const context = createHistoryContext()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const tree = (state: ConnectionsState) => (
    <QueryClientProvider client={client}>
      {withChatConnections({
        state,
        children: (
          // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector exposes its own Provider contract.
          <ChatWithHistoryContext.Provider value={context}>
            <div className="h-150 w-200">
              <NavigationProvider>
                <ChatWrapper />
              </NavigationProvider>
            </div>
          </ChatWithHistoryContext.Provider>
        ),
      })}
    </QueryClientProvider>
  )
  const screen = await render(tree(missing))
  const input = screen.getByPlaceholder(/common.chat.inputPlaceholder/)
  const configure = screen.getByRole('button', {
    name: 'share.connections.configure.title',
    includeHidden: true,
  })
  await expect.element(input).toBeDisabled()
  await expect.element(configure).toBeVisible()

  const inputBounds = input.element().getBoundingClientRect()
  const triggerBounds = configure.element().getBoundingClientRect()
  await configure.click({
    position: {
      x: inputBounds.x + inputBounds.width / 2 - triggerBounds.x,
      y: inputBounds.y + inputBounds.height / 2 - triggerBounds.y,
    },
  })
  const dialog = page.getByRole('dialog', { name: 'share.connections.configure.title' })
  await expect.element(dialog).toBeVisible()

  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(configure).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog).toBeVisible()

  await screen.rerender(tree(ready))
  await expect.element(input).toBeEnabled()
  await expect.element(configure).not.toBeInTheDocument()
  await expect.element(dialog).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(input).toHaveFocus()
  await input.fill('Find repository examples')
  await expect.element(input).toHaveValue('Find repository examples')
  await expect.element(dialog).not.toBeInTheDocument()
})
