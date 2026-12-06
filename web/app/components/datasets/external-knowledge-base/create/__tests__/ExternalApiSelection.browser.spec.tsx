import type { ExternalKnowledgeApiListResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { useState } from 'react'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createConfigurationModalTestWrapper } from '@/test/configuration-modals-browser'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import ExternalApiSelection from '../ExternalApiSelection'

const response: ExternalKnowledgeApiListResponse = {
  data: ['One', 'Two'].map((name, index) => ({
    id: `api-${index + 1}`,
    name: `API ${name}`,
    description: '',
    settings: { endpoint: `https://api${index + 1}.com` },
    created_at: '2026-01-01',
    created_by: 'user',
    tenant_id: 'workspace',
    dataset_bindings: [],
  })),
  has_more: false,
  page: 1,
  limit: 20,
  total: 2,
}

function KnowledgeConnectionForm() {
  const [value, setValue] = useState({ external_knowledge_api_id: '', external_knowledge_id: '' })
  return (
    <>
      <ExternalApiSelection
        {...value}
        onChange={(next) => {
          setValue((current) => ({ ...current, ...next }))
        }}
      />
    </>
  )
}

const fake = setupFakeApi(() => ({
  console: {
    datasets: {
      externalKnowledgeApi: { get: async () => response, post: async () => response.data[0]! },
    },
  },
}))
async function setup() {
  const { wrapper: Providers } = createConfigurationModalTestWrapper()
  const { NavigationProvider } = createTestNavigation({ url: '/datasets/connect' })
  return render(
    <NavigationProvider>
      <Providers>
        <KnowledgeConnectionForm />
        <AppToaster />
      </Providers>
    </NavigationProvider>,
  )
}

it('defaults to the first API and keeps the chosen API while entering the knowledge ID', async () => {
  const screen = await setup()
  const selector = screen.getByRole('button', { name: 'dataset.externalAPIPanelTitle' })
  await expect.element(selector).toHaveTextContent('API One')
  await selector.click()
  await screen.getByRole('button', { name: 'API Two https://api2.com' }).click()
  await expect.element(selector).toHaveTextContent('API Two')
  await expect.element(screen.getByText('https://api2.com')).not.toBeInTheDocument()
  const knowledgeId = screen.getByRole('textbox', { name: 'dataset.externalKnowledgeId' })
  await knowledgeId.fill('kb-123')
  await expect.element(knowledgeId).toHaveValue('kb-123')
  await expect.element(selector).toHaveTextContent('API Two')
})

async function submitNewApiInDialog(screen: Awaited<ReturnType<typeof setup>>) {
  const dialog = screen.getByRole('dialog', { name: 'dataset.createExternalAPI' })
  await dialog.getByLabelText(/Name/).fill('API One')
  await dialog.getByLabelText(/API Endpoint/).fill('https://api1.com')
  await dialog.getByLabelText(/API Key/).fill('secret-key')
  await dialog.getByRole('button', { name: 'dataset.externalAPIForm.save' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(fake.console.datasets.externalKnowledgeApi.post).toHaveBeenCalledExactlyOnceWith({
    body: {
      name: 'API One',
      settings: { endpoint: 'https://api1.com', api_key: 'secret-key' },
    },
  })
}

it('refreshes APIs after creation from the empty list', async () => {
  fake.console.datasets.externalKnowledgeApi.get.mockResolvedValueOnce({
    ...response,
    data: [],
    total: 0,
  })
  const screen = await setup()
  await screen.getByRole('button', { name: 'dataset.noExternalKnowledge' }).click()
  await submitNewApiInDialog(screen)
  const selector = screen.getByRole('button', { name: 'dataset.externalAPIPanelTitle' })
  await expect.element(selector).toHaveTextContent('API One')
})

it('refreshes APIs after creation from the selector', async () => {
  fake.console.datasets.externalKnowledgeApi.get.mockResolvedValueOnce({
    ...response,
    data: [response.data[1]!],
    total: 1,
  })
  const screen = await setup()
  await screen.getByRole('button', { name: 'dataset.externalAPIPanelTitle' }).click()
  await screen.getByRole('button', { name: 'dataset.createNewExternalAPI' }).click()
  await submitNewApiInDialog(screen)
  const selector = screen.getByRole('button', { name: 'dataset.externalAPIPanelTitle' })
  await expect.element(selector).toHaveTextContent('API Two')
  await expect
    .element(screen.getByRole('button', { name: 'API One https://api1.com' }))
    .toBeVisible()
})
