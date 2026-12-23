import { page } from 'vite-plus/test/browser'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { route, setupFakeApi } from '@/test/fake-api'
import { renderTestPanel, testResult, waitForTestPageLeave } from './test-run-fixture'

// boundary: verify the user-facing fallback and coverage using real translations.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

const fake = setupFakeApi({
  console: {
    externalAgents: { capabilities: { get: () => createExternalAgentCapabilities() } },
    externalAgentTests: { leavePage: { post: () => ({ result: 'success' as const }) } },
  },
  // Older deployments omit total_tokens even though the current generated schema requires it.
  routes: [
    route('POST', 'console', '/external-agents/:agent_id/tests', () => ({
      ...testResult('succeeded'),
      statistics: {
        attempt_count: 1,
        elapsed_time: null,
        token_reporting_numerator: 0,
        token_reporting_denominator: 1,
      },
    })),
  ],
})

waitForTestPageLeave(() => fake.console.externalAgentTests.leavePage.post)

const panel = () => page.getByRole('dialog', { name: 'Test agent', exact: true })
const task = () => panel().getByRole('textbox', { name: 'Task', exact: true })
const status = () => panel().getByRole('status')

it('shows missing token usage as unreported without replacing it with zero', async () => {
  await renderTestPanel()
  await page.getByRole('button', { name: 'Test agent', exact: true }).click()
  await task().fill('Review this contract.')
  await panel().getByRole('button', { name: 'Run test', exact: true }).click()
  await expect.element(status().getByText('Success', { exact: true })).toBeVisible()
  await expect.element(status().getByText(/^Not reported\s*0\/1 attempts reported$/)).toBeVisible()
})
