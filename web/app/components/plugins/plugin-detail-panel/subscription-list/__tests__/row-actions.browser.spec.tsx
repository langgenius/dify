import type { ReactElement } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render as renderInBrowser } from 'vitest-browser-react'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTriggerProviderResponseFixture } from '@/test/console/trigger-plugins'
import { networkError, setupFakeApi } from '@/test/fake-api'
import { SubscriptionList } from '..'
import { SubscriptionSelectorView } from '../selector-view'
import { createTriggerPlugin, createTriggerPluginDetail } from './trigger-plugin-fixture'

const subscription = {
  id: 'sub-1',
  name: 'Subscription One',
  provider: 'provider-1',
  credential_type: TriggerCredentialType.ApiKey,
  credentials: {},
  endpoint: '',
  parameters: {},
  properties: {},
  workflows_in_use: 0,
}

const listSubscriptions = vi.fn(() => [subscription])

setupFakeApi({
  console: {
    workspaces: {
      current: {
        triggerProvider: {
          byProvider: {
            info: { get: () => createTriggerProviderResponseFixture() },
            subscriptions: { list: { get: listSubscriptions } },
          },
        },
      },
    },
  },
})

const render = (ui: ReactElement) => {
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  return renderInBrowser(
    <Wrapper>
      <button type="button">Before</button>
      {ui}
    </Wrapper>,
  )
}
const deleteButton = page.getByRole('button', { name: 'common.operation.delete' })
const renderList = async () => {
  await render(
    <SubscriptionList provider="provider-1" pluginDetail={createTriggerPluginDetail()} />,
  )
  await expect.element(page.getByText('Subscription One')).toBeVisible()
}
const isShown = () => getComputedStyle(deleteButton.element().parentElement!).opacity

it('reveals the card actions on keyboard focus and returns focus after cancelling', async () => {
  await renderList()
  expect(isShown()).toBe('0')
  page.getByRole('button', { name: 'common.operation.edit' }).element().focus()
  expect(isShown()).toBe('1')
  await userEvent.keyboard('{Tab}')
  await expect.element(deleteButton).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('alertdialog')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect.element(deleteButton).toHaveFocus()
})

it('reveals the delete action of a selector row on keyboard focus and returns focus after cancelling', async () => {
  await render(<SubscriptionSelectorView plugin={createTriggerPlugin()} onSelect={vi.fn()} />)
  const row = page.getByRole('button', { name: 'Subscription One' })
  await expect.element(row).toBeVisible()
  expect(isShown()).toBe('0')
  row.element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(deleteButton).toHaveFocus()
  expect(isShown()).toBe('1')
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('alertdialog')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('alertdialog')).not.toBeInTheDocument()
  await expect.element(deleteButton).toHaveFocus()
})

it('keeps the delete dialog on screen through its exit transition', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  await renderList()
  deleteButton.element().focus()
  await userEvent.keyboard('{Enter}')
  const dialog = page.getByRole('alertdialog')
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const exited = vi.fn()
  popup.addEventListener('transitionstart', () => {
    if (popup.hasAttribute('data-ending-style')) exited()
  })
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  expect(exited).toHaveBeenCalled()
})

it('keeps focus in the dialog when a retry brings the usage', async () => {
  await renderList()
  listSubscriptions.mockImplementationOnce(() => {
    throw networkError()
  })
  deleteButton.element().focus()
  await userEvent.keyboard('{Enter}')
  const retry = page.getByRole('button', { name: 'common.operation.retry' })
  await expect.element(retry).toBeVisible()
  retry.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect.element(retry).not.toBeInTheDocument()
  await expect.element(page.getByRole('alertdialog')).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('button', { name: 'common.operation.cancel' })).toHaveFocus()
})

it('says that a subscription is gone after its row has left the list', async () => {
  await renderList()
  listSubscriptions.mockReturnValue([])
  onTestFinished(() => {
    listSubscriptions.mockReturnValue([subscription])
  })
  deleteButton.element().focus()
  await userEvent.keyboard('{Enter}')
  await expect
    .element(page.getByText('pluginTrigger.subscription.subscriptionRemoved'))
    .toBeVisible()
  expect(deleteButton.query()).toBeNull()
  expect(page.getByRole('alertdialog').element().contains(document.activeElement)).toBe(true)
})
