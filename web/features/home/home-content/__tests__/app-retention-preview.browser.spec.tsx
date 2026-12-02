import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { onTestFinished } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import explore from '@/i18n/locales/en-US/explore.json'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { HomeAppRetentionPreview } from '../app-retention-preview'

vi.unmock('react-i18next')

const preview = vi.hoisted(() => ({ enabled: true, showAppRetentionNotice: true }))
// boundary: Exercise both switches without editing the checkout's preview defaults.
vi.mock(import('@/features/subscription-downgrade/preview-config'), () => ({
  subscriptionDowngradePreview: preview,
}))

const recentApps = Array.from({ length: 6 }, (_, index): RecentAppResponse => ({
  id: `app-${index + 1}`,
  name: `Recent app ${index + 1}`,
  author_name: index < 3 ? 'Jordan' : 'Sam',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFEAD5',
  icon_url: null,
  mode: index > 0 && index < 5 ? 'workflow' : 'chat',
  maintainer: 'user-1',
  updated_at: 0,
  permission_keys: [],
}))

async function renderPreview() {
  onTestFinished(guardUnexpectedFetch())
  const { queryClient, wrapper } = createConsoleQueryWrapper()
  for (const app of recentApps) {
    const tags = app.id === 'app-3' ? [] : [{ id: 'support', name: 'Support', type: 'app' }]
    if (app.id === 'app-3' || app.id === 'app-4')
      tags.push({ id: 'billing', name: 'Billing', type: 'app' })
    seedAppDetail(queryClient, createAppDetailFixture({ id: app.id, tags }))
  }
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app, common, explore } },
    keySeparator: false,
  })
  return render(
    <I18nextProvider i18n={i18n}>
      <HomeAppRetentionPreview recentApps={recentApps} />
    </I18nextProvider>,
    { wrapper },
  )
}

beforeEach(() => {
  preview.enabled = true
  preview.showAppRetentionNotice = true
})

it.each(['enabled', 'showAppRetentionNotice'] as const)(
  'hides the notice when %s is off',
  async (switchName) => {
    preview[switchName] = false
    const screen = await renderPreview()

    await expect
      .element(screen.getByText('Your paid plan ended on November 26'))
      .not.toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: 'Choose apps to keep' }))
      .not.toBeInTheDocument()
  },
)

it('opens the selection preview from the notice and returns focus after confirmation', async () => {
  const screen = await renderPreview()
  const trigger = screen.getByRole('button', { name: 'Choose apps to keep' })
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  await expect.element(screen.getByText('Your paid plan ended on November 26')).toBeVisible()
  await expect.element(dialog).not.toBeInTheDocument()
  await userEvent.tab()
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog).toBeVisible()
  await expect
    .element(dialog)
    .toHaveAccessibleDescription('Your workspace can keep up to 5 active apps (including agents).')
  await expect
    .element(
      dialog.getByText(
        'If you don’t confirm by December 2, your 5 most recently used apps (including agents) will stay active. All other apps will be disabled.',
      ),
    )
    .toBeVisible()
  await expect.element(dialog.getByRole('checkbox', { name: 'Recent app 1 Chatbot' })).toBeChecked()
  await expect
    .element(dialog.getByRole('checkbox', { name: 'Recent app 6 Chatbot' }))
    .toBeDisabled()
  await dialog.getByRole('button', { name: 'Confirm selection' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('combines filters and sorting while preserving selections outside the results', async () => {
  const screen = await renderPreview()
  const dialog = screen.getByRole('dialog', { name: 'Choose apps to keep' })
  await screen.getByRole('button', { name: 'Choose apps to keep' }).click()
  await expect.element(dialog).toBeVisible()
  await dialog.getByRole('checkbox', { name: 'Recent app 1 Chatbot' }).click()

  await dialog.getByRole('combobox', { name: 'Types' }).click()
  await screen.getByRole('option', { name: 'Workflow' }).click()
  await expect.element(dialog.getByText('Apps (4)')).toBeVisible()

  await dialog.getByRole('combobox', { name: 'Tags' }).click()
  await screen.getByRole('option', { name: 'Support' }).click()
  await expect.element(dialog.getByText('Apps (3)')).toBeVisible()
  await expect
    .element(dialog.getByRole('checkbox', { name: 'Recent app 3 Workflow' }))
    .not.toBeInTheDocument()
  const billingTag = screen.getByRole('option', { name: 'Billing' })
  await billingTag.click()
  await expect.element(dialog.getByText('Apps (1)')).toBeVisible()
  await billingTag.click()
  await userEvent.keyboard('{Escape}')
  await expect.element(billingTag).not.toBeInTheDocument()
  await expect.element(dialog).toBeVisible()

  await dialog.getByRole('combobox', { name: 'Creators' }).click()
  await screen.getByRole('option', { name: 'Sam' }).click()
  await expect.element(dialog.getByText('Apps (2)')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).toBeVisible()

  await dialog.getByRole('combobox', { name: 'Sort by' }).click()
  await screen.getByRole('option', { name: 'Name Z–A' }).click()
  await expect
    .element(dialog.getByRole('checkbox').first())
    .toHaveAccessibleName('Recent app 5 Workflow')
  const search = dialog.getByRole('searchbox', { name: 'Search apps' })
  await search.fill('APP 4')
  await expect.element(dialog.getByText('Apps (1)')).toBeVisible()
  await expect
    .element(dialog.getByRole('checkbox', { name: 'Recent app 4 Workflow' }))
    .toBeChecked()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('4 of 5 selected')
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog).toBeVisible()
  await expect.element(search).toHaveFocus()
})
