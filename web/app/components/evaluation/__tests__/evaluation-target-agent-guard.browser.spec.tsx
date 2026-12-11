import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import evaluation from '@/i18n/locales/en-US/evaluation.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createTestQueryClient } from '@/test/query-client'
import EvaluationTargetAgentGuard from '../evaluation-target-agent-guard'

const AGENT_ID = '5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d'
vi.unmock('react-i18next')

function fakeAgentDetail(overrides: Parameters<typeof createAgentFixture>[0] = {}) {
  const fake = installFakeApi({
    console: {
      agent: {
        byAgentId: {
          get: async () => createAgentFixture({ id: AGENT_ID, ...overrides }),
        },
      },
    },
  })
  onTestFinished(fake)
  return fake
}

async function renderGuard() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common, evaluation, plugin } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })

  const queryClient = createTestQueryClient()
  seedSystemFeatures(queryClient)

  return render(
    <QueryClientTestProvider queryClient={queryClient}>
      <I18nextProvider i18n={i18n}>
        <EvaluationTargetAgentGuard agentId={AGENT_ID}>
          <button type="button">Run evaluation</button>
        </EvaluationTargetAgentGuard>
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
}

it('previews agent evaluation and links back to Configure before the agent is published', async () => {
  const fake = fakeAgentDetail({ access_ready: false })
  const screen = await renderGuard()

  await expect
    .element(screen.getByText('Publish your agent before setting up evaluation.'))
    .toBeVisible()
  await expect.element(screen.getByText('Evaluation only runs on published agents.')).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Go to Configure' }))
    .toHaveAttribute('href', `/agents/${AGENT_ID}/configure`)
  await expect.element(screen.getByRole('button', { name: 'Add Metric' })).not.toBeInTheDocument()
  await expect.element(screen.getByRole('button', { name: 'Upload & Run Test' })).toBeDisabled()
  await expect
    .element(screen.getByRole('button', { name: 'Run evaluation' }))
    .not.toBeInTheDocument()
  expect(fake.console.agent.byAgentId.get).toHaveBeenCalledOnce()
})

it('keeps evaluation available once the agent has a published snapshot', async () => {
  fakeAgentDetail({ access_ready: true })
  const screen = await renderGuard()

  await expect.element(screen.getByRole('button', { name: 'Run evaluation' })).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Go to Configure' }))
    .not.toBeInTheDocument()
})

it('offers a retry instead of the preview when the publish check fails', async () => {
  const fake = fakeAgentDetail({ access_ready: true })
  fake.console.agent.byAgentId.get.mockRejectedValueOnce(
    apiError({ status: 500, message: 'Server error' }),
  )
  const screen = await renderGuard()

  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent('The published version could not be checked. Please try again.')
  await expect
    .element(screen.getByRole('link', { name: 'Go to Configure' }))
    .not.toBeInTheDocument()

  await screen.getByRole('button', { name: 'Try Again' }).click()

  await expect.element(screen.getByRole('button', { name: 'Run evaluation' })).toBeVisible()
})
