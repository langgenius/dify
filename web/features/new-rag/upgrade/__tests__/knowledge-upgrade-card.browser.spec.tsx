import type { KnowledgeFsUpgradeJobResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { KnowledgeUpgrade } from '../knowledge-upgrade-context-value'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { upgradeDataset, upgradeJob } from '@/test/new-rag-upgrade'
import { render } from '@/test/render-with-router'
import { KnowledgeUpgradeCard } from '../knowledge-upgrade-card'
import { KnowledgeUpgradeProvider } from '../knowledge-upgrade-context'
import { useKnowledgeUpgrade } from '../knowledge-upgrade-context-value'

// The upgrade status contract addresses datasets by UUID.
const datasetId = '3f0b6c8e-2a4d-4e8f-9b1a-7c5d2e6f8a90'
const job: KnowledgeFsUpgradeJobResponse = {
  ...upgradeJob,
  old_dataset_id: datasetId,
  completed_documents: 12,
  completed_sources: 1,
  new_control_space_id: 'space-1',
  status: 'running',
  stage: 'submitting_documents',
  total_documents: 52,
  total_sources: 1,
}
const upgrade: KnowledgeUpgrade = {
  canRetry: false,
  dataset: {
    ...upgradeDataset,
    id: datasetId,
    app_count: 2,
    description: 'Support articles',
    document_count: 52,
    tags: [{ id: 'tag-1', name: 'Support', type: 'knowledge' }],
  },
  job,
}
async function renderCard(value = upgrade) {
  const { wrapper: QueryProvider } = createConsoleQueryWrapper()
  const ui = (next: KnowledgeUpgrade) => (
    <QueryProvider>
      <ul className="w-80">
        <KnowledgeUpgradeCard upgrade={next} />
      </ul>
    </QueryProvider>
  )
  const screen = await render(ui(value))
  return { rerender: (next: KnowledgeUpgrade) => screen.rerender(ui(next)) }
}
function PollingOwner() {
  const { settleUpgrade, upgrades } = useKnowledgeUpgrade()
  const [destination, setDestination] = useState<string>()
  return (
    <>
      <ul className="w-80">
        <KnowledgeUpgradeCard
          upgrade={upgrades[0] ?? upgrade}
          onSettled={settleUpgrade}
          onSucceeded={setDestination}
        />
      </ul>
      <output aria-label="Tracked upgrade">
        {upgrades.map((entry) => `${entry.job.id}:${entry.job.status}`).join(',')}
      </output>
      {destination && <a href={`/datasets/new/${destination}`}>Continue to knowledge</a>}
    </>
  )
}

const fake = setupFakeApi(() => ({
  console: {
    datasets: {
      byDatasetId: {
        knowledgeFsUpgrades: { byJobId: { get: () => new Promise(() => {}) } },
      },
    },
  },
}))

beforeEach(async () => {
  await page.viewport(640, 600)
  // Only the query polling interval is controlled; browser input and rendering stay real.
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
})
afterEach(() => vi.useRealTimers())

// spec: knowledge-upgrade/card-of-a-running-upgrade
// spec: knowledge-upgrade/upgrade-completes-while-the-list-is-open
it('replaces live progress with the completed total and a usable knowledge link after polling settles', async () => {
  const response = createDeferred<KnowledgeFsUpgradeJobResponse>()
  fake.console.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.get.mockReturnValue(
    response.promise,
  )
  const { wrapper: QueryProvider } = createConsoleQueryWrapper()
  await render(
    <QueryProvider>
      <KnowledgeUpgradeProvider onUpgradeStarted={() => {}}>
        <PollingOwner />
      </KnowledgeUpgradeProvider>
    </QueryProvider>,
  )
  await expect.element(page.getByLabelText('knowledgeSpace.documents: 12/52')).toBeVisible()
  await expect
    .element(page.getByText('knowledgeUpgrade.upgrade.statusUpgrading', { exact: true }))
    .toBeVisible()
  await vi.advanceTimersByTimeAsync(2000)
  await expect
    .poll(() => fake.console.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.get.mock.calls.length)
    .toBe(1)
  response.resolve({ ...job, completed_documents: 52, stage: 'completed', status: 'succeeded' })

  const link = page.getByRole('link', { name: 'Support knowledge', exact: true })
  await expect.element(link).toBeVisible()
  await expect.element(link).toHaveAttribute('href', '/datasets/new/space-1')
  await expect.element(link).toHaveAccessibleDescription('Support articles')
  const completedTotal = page.getByLabelText('knowledgeSpace.documents: 52')
  await expect.element(completedTotal).toBeVisible()
  const totalRect = completedTotal.element().getBoundingClientRect()
  const totalTarget = document.elementFromPoint(
    totalRect.left + totalRect.width / 2,
    totalRect.top + totalRect.height / 2,
  )
  expect(link.element().contains(totalTarget)).toBe(true)
  const tagRect = page.getByText('Support', { exact: true }).element().getBoundingClientRect()
  const tagTarget = document.elementFromPoint(
    tagRect.left + tagRect.width / 2,
    tagRect.top + tagRect.height / 2,
  )
  expect(link.element().contains(tagTarget)).toBe(true)
  await expect
    .element(page.getByText('knowledgeUpgrade.upgrade.statusUpgrading', { exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByLabelText('Tracked upgrade'))
    .toHaveTextContent('upgrade-1:succeeded')
  await expect
    .element(page.getByRole('link', { name: 'Continue to knowledge' }))
    .toHaveAttribute('href', '/datasets/new/space-1')
  // The completed card is a native keyboard target rather than the fake header from the old suite.
  await userEvent.keyboard('{Tab}')
  await expect.element(link).toHaveFocus()
})

it.each(['failed', 'succeeded'] as const)(
  'shows total documents for a %s migration and does not poll a terminal job',
  async (status) => {
    await renderCard({
      ...upgrade,
      job: { ...job, status, stage: status === 'succeeded' ? 'completed' : 'submitting_documents' },
    })
    await expect.element(page.getByLabelText('knowledgeSpace.documents: 52')).toBeVisible()
    await vi.advanceTimersByTimeAsync(4000)
    expect(fake.console.datasets.byDatasetId.knowledgeFsUpgrades.byJobId.get).not.toHaveBeenCalled()
  },
)

// spec: knowledge-upgrade/upgrade-fails-while-the-list-is-open
it('shows the backend failure and exposes retry only when discovery permits it', async () => {
  const failedUpgrade: KnowledgeUpgrade = {
    ...upgrade,
    canRetry: true,
    job: { ...job, status: 'failed', last_error_message: 'The source could not be migrated' },
  }
  const screen = await renderCard(failedUpgrade)
  await expect
    .element(page.getByText('The source could not be migrated', { exact: true }))
    .toBeVisible()
  const retry = page.getByRole('button', { name: 'common.operation.retry', exact: true })
  await expect.element(retry).toBeVisible()
  await screen.rerender({ ...failedUpgrade, canRetry: false })
  await expect.element(retry).not.toBeInTheDocument()
  await expect
    .element(page.getByText('The source could not be migrated', { exact: true }))
    .toBeVisible()
})
