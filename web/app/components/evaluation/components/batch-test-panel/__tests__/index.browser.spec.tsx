import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import evaluation from '@/i18n/locales/en-US/evaluation.json'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { setupFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import BatchTestPanel from '../index'

const DATASET_ID = '5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d'

vi.unmock('react-i18next')

setupFakeApi(() => ({
  console: {
    account: {
      profile: {
        get: async () => ({
          id: 'user-1',
          name: 'Test User',
          email: 'test@dify.ai',
          avatar: '',
          avatar_url: null,
          is_password_set: false,
          timezone: 'UTC',
        }),
      },
    },
    workspaces: {
      current: {
        members: {
          get: async () => ({ accounts: [] }),
        },
      },
    },
    datasets: {
      byDatasetId: {
        evaluation: {
          logs: {
            get: async () => ({ data: [], page: 1, page_size: 16, total: 0 }),
          },
        },
      },
    },
  },
}))

async function renderBatchTestPanel() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common, evaluation } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  return render(
    <QueryClientTestProvider queryClient={createTestQueryClient()}>
      <I18nextProvider i18n={i18n}>
        <BatchTestPanel resourceType="datasets" resourceId={DATASET_ID} />
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
}

it('switches between Input Fields and Test History tabs by click and keyboard', async () => {
  const screen = await renderBatchTestPanel()

  const tablist = screen.getByRole('tablist', { name: evaluation['batch.title'] })
  await expect.element(tablist).toBeVisible()

  const inputFieldsTab = tablist.getByRole('tab', {
    name: evaluation['batch.tabs.input-fields'],
  })
  const historyTab = tablist.getByRole('tab', {
    name: evaluation['batch.tabs.history'],
  })

  await expect.element(inputFieldsTab).toHaveAttribute('aria-selected', 'true')
  await expect.element(historyTab).toHaveAttribute('aria-selected', 'false')
  await expect
    .element(screen.getByRole('tabpanel', { name: evaluation['batch.tabs.input-fields'] }))
    .toBeVisible()
  await expect.element(screen.getByText(evaluation['batch.requirementsTitle'])).toBeVisible()

  await userEvent.click(historyTab)
  await expect.element(historyTab).toHaveAttribute('aria-selected', 'true')
  await expect.element(inputFieldsTab).toHaveAttribute('aria-selected', 'false')
  await expect
    .element(screen.getByRole('tabpanel', { name: evaluation['batch.tabs.history'] }))
    .toBeVisible()
  await expect.element(screen.getByText(evaluation['history.empty'])).toBeVisible()

  await userEvent.keyboard('{Home}')
  await expect.element(inputFieldsTab).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expect.element(inputFieldsTab).toHaveAttribute('aria-selected', 'true')
  await expect
    .element(screen.getByRole('tabpanel', { name: evaluation['batch.tabs.input-fields'] }))
    .toBeVisible()
  await expect.element(screen.getByText(evaluation['batch.requirementsTitle'])).toBeVisible()

  await userEvent.keyboard('{End}')
  await expect.element(historyTab).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expect.element(historyTab).toHaveAttribute('aria-selected', 'true')
  await expect
    .element(screen.getByRole('tabpanel', { name: evaluation['batch.tabs.history'] }))
    .toBeVisible()
  await expect.element(screen.getByText(evaluation['history.empty'])).toBeVisible()
})
