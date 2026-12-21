import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { SettingsModal } from '@/app/components/header/account-setting/settings-modal'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'

setupFakeApi({
  console: {
    features: {
      get: () =>
        createFeaturesFixture({
          billing: { subscription: { plan: 'team' } },
          members: { size: 8, limit: 50 },
          apps: { size: 37, limit: 200 },
          app_runs: { usage: 91, limit: 750, reset_date: -1 },
          documents_upload_quota: { size: 120, limit: 5000 },
          annotation_quota_limit: { size: 95, limit: 5000 },
          trigger_event: { usage: 501, limit: 1600, reset_date: -1 },
        }),
      vectorSpace: { get: () => ({ size: 614, limit: 20480, usage_unknown: false }) },
    },
  },
})

async function renderBilling() {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'normal' },
    features: null,
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <NuqsTestingAdapter searchParams="?settings=billing">
        <SettingsModal />
      </NuqsTestingAdapter>
    </Providers>,
  )
}

async function openCard(key: string) {
  const name = `billing.usagePage.${key}`
  await page.getByRole('button', { name: `common.operation.viewDetails · ${name}` }).click()
  const drawer = page.getByRole('dialog', { name })
  await expect.element(drawer).toBeVisible()
  return drawer
}

it('keeps the workspace plan and quota values on Billing while sample details stay in the drawer', async () => {
  await renderBilling()
  await expect.element(page.getByRole('heading', { name: 'billing.plans.team.name' })).toBeVisible()
  const quotas = {
    teamMembers: '8 / 50',
    buildApps: '37 / 200',
    appRuns: '91 / 750',
    knowledgeDocuments: '120 / 5000',
    vectorSpace: '614 / 20480MB',
    annotationQuota: '95 / 5000',
    triggerEvents: '501 / 1600',
  }
  for (const [key, quota] of Object.entries(quotas)) {
    const meter = page.getByRole('meter', { name: `billing.usagePage.${key}` })
    await expect.element(meter).toHaveAttribute('aria-valuetext', quota)
  }
  await expect.element(page.getByText(/DEMO/)).not.toBeInTheDocument()
  const drawer = await openCard('buildApps')
  await expect.element(drawer.getByText(/DEMO/)).toBeVisible()
  await expect.element(drawer.getByText('Order sync')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(drawer).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('meter', { name: 'billing.usagePage.buildApps' }))
    .toHaveAttribute('aria-valuetext', '37 / 200')
})

it('searches member seats by email and clears a search with no matches', async () => {
  await renderBilling()
  const drawer = await openCard('teamMembers')
  const search = drawer.getByRole('searchbox')
  await search.fill('SAM@')
  await expect.element(drawer.getByText('Sam Patel')).toBeVisible()
  await expect.element(drawer.getByText('Lin Chen')).not.toBeInTheDocument()
  await search.fill('missing')
  await expect.element(drawer.getByRole('status')).toBeVisible()
  await drawer.getByRole('button', { name: 'common.operation.clear' }).click()
  await expect.element(drawer.getByText('Lin Chen')).toBeVisible()
})

it('combines name and mode filters and resets them when the drawer reopens', async () => {
  await renderBilling()
  const drawer = await openCard('buildApps')
  await drawer.getByRole('button', { name: /app.types.workflow/ }).click()
  await expect.element(drawer.getByText('Customer support')).not.toBeInTheDocument()
  await drawer.getByRole('searchbox').fill('sync')
  await expect.element(drawer.getByText('Order sync')).toBeVisible()
  await expect.element(drawer.getByText('Inventory monitor')).not.toBeInTheDocument()
  await drawer.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(drawer).not.toBeInTheDocument()
  const reopened = await openCard('buildApps')
  await expect.element(reopened.getByText('Customer support')).toBeVisible()
  await expect.element(reopened.getByRole('searchbox')).toHaveValue('')
})

it('preserves workspace shares while searching document sources and annotated apps', async () => {
  await renderBilling()
  const documents = await openCard('knowledgeDocuments')
  await documents.getByRole('searchbox').fill('KnowledgeFS')
  await expect.element(documents.getByText('billing.usagePage.workspaceTotal')).toBeVisible()
  await expect.element(documents.getByText('16.3%')).toBeVisible()
  await documents.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(documents).not.toBeInTheDocument()
  const annotations = await openCard('annotationQuota')
  await annotations.getByRole('searchbox').fill('Returns')
  await expect.element(annotations.getByText('25.0%')).toBeVisible()
  await expect.element(annotations.getByText('Customer support')).not.toBeInTheDocument()
})

it('breaks down a peak hour by channel and clears the hour when switching days', async () => {
  await renderBilling()
  const drawer = await openCard('appRuns')
  await drawer.getByRole('button', { name: '12/16', exact: true }).click()
  await drawer.getByRole('button', { name: '15:00 · 295' }).click()
  const hour = drawer.getByRole('button', { name: /15:00 – 16:00.*common.operation.clear/ })
  await expect.element(hour).toBeVisible()
  await expect.element(drawer.getByText('80.3%')).toBeVisible()
  await drawer.getByRole('button', { name: '12/19', exact: true }).click()
  await expect.element(hour).not.toBeInTheDocument()
  await expect.element(drawer.getByText('48.8%')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(drawer).not.toBeInTheDocument()
})

it('selects an observed storage sample and returns to the latest one on range change', async () => {
  await renderBilling()
  const drawer = await openCard('vectorSpace')
  await drawer.getByRole('radio', { name: 'appLog.filter.period.monthToDate' }).click()
  const sample = drawer.getByRole('button', { name: '12/04 14:22 · 201 MB' })
  await sample.click()
  await expect.element(drawer.getByText('201 MB', { exact: true })).toBeVisible()
  await drawer.getByRole('radio', { name: 'appLog.filter.period.last7days' }).click()
  await expect.element(sample).not.toBeInTheDocument()
  await expect.element(drawer.getByText('326 MB', { exact: true })).toBeVisible()
})
