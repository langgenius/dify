import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { WorkflowLogQuery } from '../log-filters'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import Filter from '../filter'
import { useWorkflowLogFilterOptions } from '../log-filters'

async function setup({
  edition = 'CLOUD',
  plan = 'professional',
  initial = {},
}: { edition?: DeploymentEdition; plan?: CloudPlan; initial?: Partial<WorkflowLogQuery> } = {}) {
  const { wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: edition },
    features: { billing: { subscription: { plan } } },
  })
  function Filters() {
    const [params, setParams] = useState<WorkflowLogQuery>({
      status: 'all',
      period: '2',
      ...initial,
    })
    const planState = useCloudSandboxPlanStatus()
    const filterOptions = useWorkflowLogFilterOptions(planState)
    return (
      <Filter
        appId="workflow-app"
        queryParams={params}
        setQueryParams={setParams}
        filterOptions={filterOptions}
        identityOptions={[]}
        timezone="UTC"
      />
    )
  }
  return render(
    <Providers>
      <Filters />
    </Providers>,
  )
}

it.each(['running', 'paused', 'scheduled'] as const)(
  'switches from %s to all statuses in the dropdown while retaining the keyword and period',
  async (status) => {
    const screen = await setup({ initial: { keyword: 'invoice', period: '3' } })
    const search = screen.getByRole('searchbox', { name: 'common.operation.search' })
    const allStatuses = screen.getByRole('combobox', {
      name: 'appLog.table.header.status appLog.status.all',
    })
    await allStatuses.click()
    await screen.getByRole('option', { name: `appLog.status.${status}`, exact: true }).click()
    const selected = screen.getByRole('combobox', {
      name: `appLog.table.header.status appLog.status.${status}`,
      exact: true,
    })
    await expect.element(selected).toBeVisible()
    expect(selected.element().textContent).toBe(`appLog.status.${status}`)
    await selected.click()
    await screen.getByRole('option', { name: 'appLog.status.all', exact: true }).click()
    await expect.element(allStatuses).toBeVisible()
    expect(allStatuses.element().textContent).toBe('appLog.table.header.status')
    await expect.element(search).toHaveValue('invoice')
    await expect
      .element(screen.getByRole('combobox', { name: 'appLog.filter.period.last4weeks' }))
      .toBeVisible()
  },
)

async function selectPeriodAndCheckFilters(
  screen: Awaited<ReturnType<typeof setup>>,
  period: 'today' | 'allTime',
) {
  const name = `appLog.filter.period.${period}`
  await screen.getByRole('option', { name, exact: true }).click()
  await expect.element(screen.getByRole('combobox', { name, exact: true })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /common\.operation\.clear appLog\./ }))
    .not.toBeInTheDocument()
  await expect
    .element(
      screen.getByRole('combobox', { name: 'appLog.table.header.status appLog.status.failed' }),
    )
    .toBeVisible()
  await expect
    .element(screen.getByRole('searchbox', { name: 'common.operation.search' }))
    .toHaveValue('invoice')
}

it('restricts periods and allows selecting today for CLOUD sandbox', async () => {
  const screen = await setup({
    edition: 'CLOUD',
    plan: 'sandbox',
    initial: { keyword: 'invoice', status: 'failed' },
  })
  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  const list = screen.getByRole('listbox')
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.last30days' }))
    .toBeVisible()
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.allTime' }))
    .not.toBeInTheDocument()
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.custom' }))
    .not.toBeInTheDocument()
  expect(list.getByRole('option').elements()).toHaveLength(3)
  await selectPeriodAndCheckFilters(screen, 'today')
})

it.each([
  { edition: 'COMMUNITY', plan: 'sandbox' },
  { edition: 'CLOUD', plan: 'professional' },
] as const)('allows selecting allTime for $edition $plan', async ({ edition, plan }) => {
  const screen = await setup({
    edition,
    plan,
    initial: { keyword: 'invoice', status: 'failed' },
  })
  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  const list = screen.getByRole('listbox')
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.allTime' }))
    .toBeVisible()
  await expect
    .element(list.getByRole('option').last())
    .toHaveTextContent('appLog.filter.period.custom')
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.custom' }))
    .toBeInViewport({ ratio: 1 })
  await selectPeriodAndCheckFilters(screen, 'allTime')

  await screen.getByRole('combobox', { name: 'appLog.filter.period.allTime' }).click()
  await expect.element(list.getByRole('option').first()).toBeInViewport({ ratio: 1 })
  await expect
    .element(list.getByRole('option', { name: 'appLog.filter.period.custom' }))
    .toBeInViewport({ ratio: 1 })
})

it('edits and clears the keyword without changing the selected status or period', async () => {
  const screen = await setup({ initial: { keyword: 'existing', status: 'failed', period: '3' } })
  const search = screen.getByRole('searchbox', { name: 'common.operation.search' })
  await search.fill('workflow')
  await expect.element(search).toHaveValue('workflow')
  await screen.getByRole('button', { name: 'common.operation.clear', exact: true }).click()
  await expect.element(search).toHaveValue('')
  await expect.element(search).toHaveFocus()
  await expect
    .element(
      screen.getByRole('combobox', { name: 'appLog.table.header.status appLog.status.failed' }),
    )
    .toBeVisible()
  await expect
    .element(screen.getByRole('combobox', { name: 'appLog.filter.period.last4weeks' }))
    .toBeVisible()
  await userEvent.keyboard('next')
  await expect.element(search).toHaveValue('next')
})
