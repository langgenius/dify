import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { emojiCatalogOptions } from '@/app/components/base/icon-picker/emoji-data'
import { AppToaster } from '@/app/notifications/app-toaster'
import DatasetDetailLayout from '@/app/routes/console/datasets/detail/dataset-detail-shell'
import { Component as SettingsPage } from '@/app/routes/console/datasets/detail/settings.route'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import datasetSettings from '@/i18n/locales/en-US/dataset-settings.json'
import fileScan from '@/i18n/locales/en-US/file-scan.json'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, installFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/navigation'
import { DatasetACLPermission } from '@/utils/permission'

vi.unmock('react-i18next')

const scanPolicyOff = {
  enabled: false,
  provider_id: null,
  on_unavailable: 'block',
  on_unscannable: 'block',
}

function installDatasetApi(initial: DatasetDetailWithPartialMembersResponse) {
  let dataset = initial
  return installFakeApi({
    console: {
      datasets: {
        byDatasetId: {
          get: async () => dataset,
          patch: async ({ body }) => {
            dataset = { ...dataset, ...body } as DatasetDetailWithPartialMembersResponse
            return dataset
          },
          fileScanPolicy: {
            get: async () => scanPolicyOff,
            put: async ({ body }) => ({ ...scanPolicyOff, ...body }),
          },
        },
      },
      fileScan: {
        providers: {
          get: () => ({
            data: [
              {
                id: 'scanner-1',
                name: 'Office scanner',
                provider_type: 'cloudmersive',
                config: {},
                credentials_set: { api_key: true },
                status: 'active',
                last_error: null,
                last_tested_at: null,
                created_at: 1_780_000_000,
                policy_count: 0,
              },
            ],
          }),
        },
      },
      workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
    },
  })
}
let fake: ReturnType<typeof installDatasetApi>

async function setup(
  overrides: Partial<DatasetDetailWithPartialMembersResponse> = {},
  {
    fileScanEnabled = false,
    rbacEnabled = false,
    deploymentEdition = 'CLOUD',
  }: {
    fileScanEnabled?: boolean
    rbacEnabled?: boolean
    deploymentEdition?: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD'
  } = {},
) {
  const dataset = createDatasetFixture({
    id: TEST_DATASET_ID,
    permission_keys: [DatasetACLPermission.Edit],
    ...overrides,
  })
  fake = installDatasetApi(dataset)
  onTestFinished(fake)
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1', name: 'Current User' },
    workspacePermissionKeys: [],
    features: { enable_file_scan: fileScanEnabled },
    systemFeatures: { rbac_enabled: rbacEnabled, deployment_edition: deploymentEdition },
  })
  seedModelProviderQueries(queryClient)
  queryClient.setQueryData(consoleQuery.datasets.retrievalSetting.get.queryKey(), {
    retrieval_method: ['semantic_search', 'full_text_search', 'hybrid_search'],
  })
  queryClient.setQueryData(emojiCatalogOptions.queryKey, [
    {
      id: 'faces',
      label: 'Faces',
      items: [{ emoji: '😎', label: 'Cool face', version: 1 }],
    },
  ])
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app, common, datasetSettings, fileScan } },
    keySeparator: false,
  })
  const screen = await render(
    <Wrapper>
      <I18nextProvider i18n={i18n}>
        <NuqsTestingAdapter>
          <div className="flex h-screen flex-col">
            <DatasetDetailLayout datasetId={TEST_DATASET_ID}>
              <SettingsPage />
            </DatasetDetailLayout>
          </div>
          <AppToaster />
        </NuqsTestingAdapter>
      </I18nextProvider>
    </Wrapper>,
    {
      wrapper: createTestNavigation({
        url: `/datasets/${TEST_DATASET_ID}/settings`,
        params: { datasetId: TEST_DATASET_ID },
      }).NavigationProvider,
    },
  )
  await expect
    .element(screen.getByRole('textbox', { name: 'Knowledge Name', exact: true }))
    .toHaveValue(dataset.name)
  return screen
}

it('saves edited basic information once while pending and refreshes the dataset title', async () => {
  const screen = await setup()
  const pending = hold(fake.console.datasets.byDatasetId.patch)
  await screen.getByRole('textbox', { name: 'Knowledge Name', exact: true }).fill('Updated Dataset')
  await screen
    .getByRole('textbox', { name: 'Description', exact: true })
    .fill('Updated description')
  const save = screen.getByRole('button', { name: 'Save', exact: true })
  await save.click()
  await expect.element(save).toHaveAttribute('aria-disabled', 'true')
  await expect.element(save).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.poll(() => fake.console.datasets.byDatasetId.patch).toHaveBeenCalledOnce()
  expect(fake.console.datasets.byDatasetId.patch).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      params: { dataset_id: TEST_DATASET_ID },
      body: expect.objectContaining({
        name: 'Updated Dataset',
        description: 'Updated description',
      }),
    }),
  )
  expect(document.title).toContain('Test Dataset')
  pending.release()
  await expect.element(screen.getByText('Modified successfully')).toBeVisible()
  await expect.poll(() => document.title).toContain('Updated Dataset')
  await expect.element(save).not.toHaveAttribute('aria-disabled', 'true')
})

it.each(['', '   '])(
  'shows a field error for a blank name (%j) and saves after correction',
  async (blankName) => {
    const screen = await setup()
    const name = screen.getByRole('textbox', { name: 'Knowledge Name', exact: true })
    await name.fill(blankName)
    const save = screen.getByRole('button', { name: 'Save', exact: true })
    await save.click()
    await expect.element(name).toHaveAttribute('aria-invalid', 'true')
    await expect.element(name).toHaveAccessibleDescription('Name cannot be empty')
    await expect.element(screen.getByRole('alert')).toHaveTextContent('Name cannot be empty')
    expect(fake.console.datasets.byDatasetId.patch).not.toHaveBeenCalled()
    await name.fill('Corrected Dataset')
    await expect.element(name).not.toHaveAttribute('aria-invalid', 'true')
    await expect.element(screen.getByText('Name cannot be empty')).not.toBeInTheDocument()
    await save.click()
    await expect.element(screen.getByText('Modified successfully')).toBeVisible()
    expect(fake.console.datasets.byDatasetId.patch).toHaveBeenCalledWith(
      expect.objectContaining({ body: expect.objectContaining({ name: 'Corrected Dataset' }) }),
    )
  },
)

it('keeps edits after a failed save and allows retrying', async () => {
  const screen = await setup()
  fake.console.datasets.byDatasetId.patch.mockRejectedValueOnce(
    apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'offline' }),
  )
  const name = screen.getByRole('textbox', { name: 'Knowledge Name', exact: true })
  await name.fill('Test Dataset updated')
  const save = screen.getByRole('button', { name: 'Save', exact: true })
  await save.click()
  await expect.element(screen.getByText('offline', { exact: true })).toBeVisible()
  await expect.element(name).toHaveValue('Test Dataset updated')
  expect(document.title).not.toContain('Test Dataset updated')
  await save.click()
  await expect.poll(() => document.title).toContain('Test Dataset updated')
  expect(fake.console.datasets.byDatasetId.patch).toHaveBeenCalledTimes(2)
})

it('disables basic information and permissions when the embedding model is unavailable', async () => {
  const screen = await setup({ embedding_available: false })
  await expect
    .element(screen.getByRole('textbox', { name: 'Knowledge Name', exact: true }))
    .toBeDisabled()
  await expect
    .element(screen.getByRole('textbox', { name: 'Description', exact: true }))
    .toBeDisabled()
  await expect.element(screen.getByRole('button', { name: 'Permissions Only me' })).toBeDisabled()
})

it('prevents readonly users from editing basic information, opening the picker or saving', async () => {
  const screen = await setup({ permission_keys: [DatasetACLPermission.Readonly] })
  await expect
    .element(screen.getByRole('textbox', { name: 'Knowledge Name', exact: true }))
    .toBeDisabled()
  await expect
    .element(screen.getByRole('textbox', { name: 'Description', exact: true }))
    .toBeDisabled()
  await expect.element(screen.getByRole('button', { name: 'Permissions Only me' })).toBeDisabled()
  const icon = screen.getByRole('button', { name: 'Change knowledge icon' })
  await expect.element(icon).toBeDisabled()
  const save = screen.getByRole('button', { name: 'Save', exact: true })
  await expect.element(save).toBeDisabled()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
})

it('opens the named icon action with the keyboard and returns focus after dismissal', async () => {
  const screen = await setup()
  await userEvent.tab()
  const trigger = screen.getByRole('button', { name: 'Change knowledge icon' })
  await expect.element(trigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  const picker = screen.getByRole('dialog', { name: 'Choose icon' })
  await expect.element(picker).toBeVisible()
  await expect.element(picker.getByRole('combobox', { name: 'Search emoji...' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('keeps the permission field label and saves the selected visibility', async () => {
  const screen = await setup()
  await screen.getByRole('button', { name: 'Permissions Only me' }).click()
  await screen.getByRole('radio', { name: 'All team members' }).click()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Permissions All team members' }))
    .toHaveFocus()
  await screen.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(screen.getByText('Modified successfully')).toBeVisible()
  expect(fake.console.datasets.byDatasetId.patch).toHaveBeenCalledWith(
    expect.objectContaining({ body: expect.objectContaining({ permission: 'all_team_members' }) }),
  )
})

it('hides the legacy permission field on Cloud when RBAC is enabled', async () => {
  const screen = await setup({}, { rbacEnabled: true, deploymentEdition: 'CLOUD' })
  await expect.element(screen.getByText('Permissions', { exact: true })).not.toBeInTheDocument()
})

it('keeps the permission field visible on Enterprise when RBAC is enabled', async () => {
  const screen = await setup({}, { rbacEnabled: true, deploymentEdition: 'ENTERPRISE' })
  await expect
    .element(
      screen.getByRole('button', {
        name: `Permissions ${datasetSettings['form.permissionsAccessConfig']}`,
      }),
    )
    .toBeVisible()
})

it.each(['policy.onUnavailable', 'policy.onUnscannable'] as const)(
  'keeps the settings page scrollable after choosing a file scan fallback for %s',
  async (policy) => {
    await page.viewport(1100, 520)
    const screen = await setup({}, { fileScanEnabled: true })
    const heading = screen.getByRole('heading', { name: datasetSettings.title })
    await expect.element(heading).toBeInViewport()
    const scan = screen.getByRole('switch', { name: fileScan['policy.enable'] })
    await heading.wheel({ delta: { y: 2000 } })
    await expect.element(scan).toBeInViewport()
    await scan.click()
    const group = screen.getByRole('radiogroup', { name: fileScan[policy] })
    const allow = group.getByRole('radio', { name: fileScan['policy.allow'] })
    await expect.element(allow).toBeEnabled()
    await scan.wheel({ delta: { y: 2000 } })
    await expect.element(heading).not.toBeInViewport()
    await expect.element(allow).toBeInViewport({ ratio: 1 })

    // Label clicks focus the native input. Clicking only the visible radio misses this path.
    const top = allow.element().getBoundingClientRect().top
    await group.getByText(fileScan['policy.allow']).click()
    await expect.element(allow).toBeChecked()
    expect(allow.element().getBoundingClientRect().top).toBeCloseTo(top, 0)

    await allow.wheel({ delta: { y: -2000 } })
    await expect.element(heading).toBeInViewport({ ratio: 1 })
  },
)

it('saves the file scan policy with the page Save button', async () => {
  const screen = await setup({}, { fileScanEnabled: true })
  const save = screen.getByRole('button', { name: 'Save', exact: true })
  // The scan section adds no Save button of its own.
  await expect.element(save).toBeVisible()

  await screen.getByRole('switch', { name: fileScan['policy.enable'] }).click()
  await save.click()
  // Scanning cannot be turned on without a scanner: nothing is saved yet.
  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent(fileScan['policy.scannerRequired'])
  expect(fake.console.datasets.byDatasetId.fileScanPolicy.put).not.toHaveBeenCalled()
  expect(fake.console.datasets.byDatasetId.patch).not.toHaveBeenCalled()

  await screen.getByRole('combobox', { name: fileScan['policy.scanner'] }).click()
  await screen.getByRole('option', { name: /Office scanner/ }).click()
  await save.click()

  await expect.element(screen.getByText('Modified successfully')).toBeVisible()
  expect(fake.console.datasets.byDatasetId.fileScanPolicy.put.mock.calls.at(-1)?.[0]).toMatchObject(
    {
      body: { ...scanPolicyOff, enabled: true, provider_id: 'scanner-1' },
      params: { dataset_id: TEST_DATASET_ID },
    },
  )
  expect(fake.console.datasets.byDatasetId.patch).toHaveBeenCalledTimes(1)
})

it('does not save the other settings when the file scan policy is rejected', async () => {
  const screen = await setup({}, { fileScanEnabled: true })
  fake.console.datasets.byDatasetId.fileScanPolicy.put.mockRejectedValue(
    apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'offline' }),
  )

  await screen.getByRole('switch', { name: fileScan['policy.enable'] }).click()
  await screen.getByRole('combobox', { name: fileScan['policy.scanner'] }).click()
  await screen.getByRole('option', { name: /Office scanner/ }).click()
  await screen.getByRole('button', { name: 'Save', exact: true }).click()

  await expect
    .poll(() => fake.console.datasets.byDatasetId.fileScanPolicy.put.mock.calls.length)
    .toBe(1)
  await expect
    .element(screen.getByRole('dialog', { name: fileScan['policy.saveFailed'] }))
    .toBeVisible()
  await expect
    .element(screen.getByRole('switch', { name: fileScan['policy.enable'] }))
    .toBeChecked()
  expect(fake.console.datasets.byDatasetId.patch).not.toHaveBeenCalled()
})
