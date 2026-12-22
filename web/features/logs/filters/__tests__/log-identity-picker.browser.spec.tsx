import type { LogExportIdentityLabel } from '@dify/contracts/api/console/apps/types.gen'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { MAX_LOG_IDENTITIES_PER_SOURCE } from '../log-identity'
import { LogIdentityField } from '../log-identity-picker'

const appId = '39fa5551-dc66-483f-9f30-44c178f75983'
const identityOptionsApi = consoleQuery.apps.byAppId.workflowAppLogs.identityOptions.get

setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflowAppLogs: {
          identityOptions: {
            get: () => ({ data: [] }),
          },
        },
      },
    },
  },
})

it('disables additional end users at the per-source cap while keeping selected items and accounts interactive', async () => {
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const cappedEndUsers: LogExportIdentityLabel[] = Array.from(
    { length: MAX_LOG_IDENTITIES_PER_SOURCE },
    (_, index) => ({
      id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, '0')}`,
      label: `end-user-${String(index + 1).padStart(3, '0')}`,
      source: 'end-user',
    }),
  )
  const extraEndUser: LogExportIdentityLabel = {
    id: '00000000-0000-4000-8000-000000000999',
    label: 'extra-end-user',
    source: 'end-user',
  }
  const accountOption: LogExportIdentityLabel = {
    id: '56af1661-03ee-4995-b3c8-4ff981ba39f7',
    label: 'Mia Chen',
    source: 'account',
  }
  const options = [cappedEndUsers[0]!, extraEndUser, accountOption]

  function Picker() {
    const [value, setValue] = useState<LogExportIdentityLabel[]>(cappedEndUsers)
    return (
      <LogIdentityField
        variant="toolbar"
        identityOptionsApi={identityOptionsApi}
        params={{ app_id: appId }}
        options={options}
        value={value}
        onValueChange={setValue}
      />
    )
  }

  const screen = await render(
    <Providers>
      <Picker />
    </Providers>,
  )

  const trigger = screen.getByRole('combobox', {
    name: `appLog.table.header.endUser common.dynamicSelect.selected:${JSON.stringify({
      count: MAX_LOG_IDENTITIES_PER_SOURCE,
    })}`,
  })
  await trigger.click()

  const picker = page.getByRole('dialog', { name: 'appLog.table.header.endUser' })
  const limitStatus = picker.getByRole('status')
  await expect
    .element(limitStatus)
    .toHaveTextContent(
      `appLog.filter.identitiesLimitReached:${JSON.stringify({ limit: MAX_LOG_IDENTITIES_PER_SOURCE })}`,
    )

  const extraOption = picker.getByRole('option', { name: /^extra-end-user · / })
  await expect.element(extraOption).toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(extraOption)
    .toHaveAccessibleDescription(
      `appLog.filter.identitiesLimitReached:${JSON.stringify({ limit: MAX_LOG_IDENTITIES_PER_SOURCE })}`,
    )

  const miaOption = picker.getByRole('option', { name: /^Mia Chen · / })
  await expect.element(miaOption).not.toHaveAttribute('aria-disabled', 'true')
  await miaOption.click()
  await expect.element(miaOption).toHaveAttribute('aria-selected', 'true')

  const selectedEndUserOption = picker.getByRole('option', { name: /^end-user-001 · / })
  await expect.element(selectedEndUserOption).not.toHaveAttribute('aria-disabled', 'true')
  await selectedEndUserOption.click()
  await expect.element(selectedEndUserOption).toHaveAttribute('aria-selected', 'false')
  await expect.element(extraOption).not.toHaveAttribute('aria-disabled', 'true')
  await expect.element(limitStatus).toBeEmptyDOMElement()

  const statusNode = limitStatus.element()
  await selectedEndUserOption.click()
  await expect
    .element(limitStatus)
    .toHaveTextContent(
      `appLog.filter.identitiesLimitReached:${JSON.stringify({ limit: MAX_LOG_IDENTITIES_PER_SOURCE })}`,
    )
  expect(limitStatus.element()).toBe(statusNode)
})
