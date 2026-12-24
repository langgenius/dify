import type { ReactElement } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render as renderInBrowser } from 'vitest-browser-react'
import { TriggerCredentialType } from '@/app/components/workflow/block-selector/types'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTriggerProviderResponseFixture } from '@/test/console/trigger-plugins'
import { setupFakeApi } from '@/test/fake-api'
import { SubscriptionSelectorView } from '../selector-view'
import SubscriptionCard from '../subscription-card'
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

setupFakeApi({
  console: {
    workspaces: {
      current: {
        triggerProvider: {
          byProvider: {
            info: { get: () => createTriggerProviderResponseFixture() },
            subscriptions: { list: { get: () => [subscription] } },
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
const isShown = () => getComputedStyle(deleteButton.element().parentElement!).opacity

it('reveals the card actions on keyboard focus and returns focus after cancelling', async () => {
  await render(<SubscriptionCard data={subscription} pluginDetail={createTriggerPluginDetail()} />)
  page.getByRole('button', { name: 'Before' }).element().focus()
  expect(isShown()).toBe('0')
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('button', { name: 'common.operation.edit' })).toHaveFocus()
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
  await render(<SubscriptionCard data={subscription} pluginDetail={createTriggerPluginDetail()} />)
  page.getByRole('button', { name: 'Before' }).element().focus()
  await userEvent.keyboard('{Tab}{Tab}{Enter}')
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
