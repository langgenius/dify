import { QueryClientProvider } from '@tanstack/react-query'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  CONVERSATION_ID_INFO,
  TAB_CONVERSATION_ID_INFO,
} from '@/app/components/base/chat/constants'
import { useWebAppStore } from '@/context/web-app-context'
import { AppSourceType } from '@/service/share'
import { shareQueryKeys } from '@/service/share-queries'
import { createConsoleQueryClient, seedSystemFeatures } from '@/test/console/query-data'
import { createChatConfigFixture } from '@/test/fixtures/chat'
import { createTestNavigation } from '@/test/next-navigation'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import ChatWithHistory from '../index'

const conversation = {
  id: 'saved',
  name: 'Saved conversation',
  inputs: {},
  introduction: '',
}

async function renderMobileChat() {
  await page.viewport(414, 896)
  const appInfo = {
    app_id: 'app-1',
    end_user_id: 'user-1',
    site: { title: 'Mobile chat', icon: '😀', icon_type: 'emoji' as const },
    custom_config: null,
  }
  const selection = JSON.stringify({ 'app-1': { 'user-1': '' } })
  localStorage.setItem(CONVERSATION_ID_INFO, selection)
  sessionStorage.setItem(TAB_CONVERSATION_ID_INFO, selection)
  localStorage.setItem('webappSidebarCollapse', 'expanded')
  useWebAppStore.setState({
    appInfo,
    appParams: createChatConfigFixture({
      user_input_form: [{ 'text-input': { variable: 'topic', label: 'Topic', required: true } }],
    }),
    appMeta: { tool_icons: {} },
  })
  const client = createConsoleQueryClient()
  const listKey = (pinned: boolean) =>
    shareQueryKeys.conversationList(null, {
      appSourceType: AppSourceType.webApp,
      appId: 'app-1',
      pinned,
      limit: 100,
    })
  client.setQueryData(listKey(false), { data: [conversation], has_more: false, limit: 100 })
  client.setQueryData(listKey(true), { data: [], has_more: false, limit: 100 })
  seedSystemFeatures(client, { branding: { enabled: false } })
  onTestFinished(() => {
    localStorage.removeItem(CONVERSATION_ID_INFO)
    localStorage.removeItem('webappSidebarCollapse')
    sessionStorage.removeItem(TAB_CONVERSATION_ID_INFO)
    client.clear()
    useWebAppStore.setState({ appInfo: undefined, appParams: undefined, appMeta: undefined })
  })
  onTestFinished(guardUnexpectedFetch())
  const { NavigationProvider } = createTestNavigation({ url: '/agent/test' })
  return render(
    <NavigationProvider>
      <QueryClientProvider client={client}>
        <div className="isolate h-dvh w-full">
          <ChatWithHistory />
        </div>
      </QueryClientProvider>
    </NavigationProvider>,
  )
}

it('keeps the mobile sidebar sheet close button unobstructed above the sidebar and closes on click', async () => {
  const screen = await renderMobileChat()
  const trigger = screen.getByRole('button', { name: 'layout.sidebar.expandSidebar' })
  await trigger.click()

  const sheet = screen.getByRole('dialog', { name: 'Mobile chat' })
  await expect.element(sheet).toBeVisible()

  const closeButton = sheet.getByRole('button', { name: 'common.operation.close' })
  const newChatButton = sheet.getByRole('button', { name: 'share.chat.newChat' })
  const titleText = sheet.getByText('Mobile chat').last()
  await expect.element(closeButton).toBeVisible()
  await expect.element(newChatButton).toBeVisible()
  await expect.element(titleText).toBeVisible()

  const sheetRect = sheet.element().getBoundingClientRect()
  const headerRect = closeButton.element().parentElement!.getBoundingClientRect()
  const closeRect = closeButton.element().getBoundingClientRect()
  const sidebarHeaderRect = titleText.element().parentElement!.getBoundingClientRect()

  expect(sheetRect.left).toBe(8)
  expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
  expect(headerRect.bottom).toBeLessThanOrEqual(sidebarHeaderRect.top)
  expect(sheet.element().scrollHeight).toBe(sheet.element().clientHeight)

  await closeButton.click({ position: { x: 16, y: 28 } })
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('opens the mobile chat settings sheet on the end edge with unobstructed header and body controls', async () => {
  const screen = await renderMobileChat()
  const moreTrigger = screen.getByRole('button', { name: 'common.operation.more' })
  await moreTrigger.click()
  await screen.getByRole('menuitem', { name: 'share.chat.viewChatSettings' }).click()

  const sheet = screen.getByRole('dialog', { name: 'share.chat.chatSettingsTitle' })
  await expect.element(sheet).toBeVisible()

  const closeButton = sheet.getByRole('button', { name: 'common.operation.close' })
  const topicInput = sheet.getByRole('textbox', { name: /Topic/ })
  await expect.element(closeButton).toBeVisible()
  await expect.element(topicInput).toBeVisible()

  const sheetRect = sheet.element().getBoundingClientRect()
  const closeRect = closeButton.element().getBoundingClientRect()
  const inputRect = topicInput.element().getBoundingClientRect()

  expect(sheetRect.right).toBe(document.documentElement.clientWidth - 8)
  expect(closeRect.bottom).toBeLessThanOrEqual(inputRect.top)

  await closeButton.click()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(moreTrigger).toHaveFocus()
})
