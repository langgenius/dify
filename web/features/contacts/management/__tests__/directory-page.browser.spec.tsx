import type {
  HumanInputContact,
  TenantAccountRole,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { Locator } from 'vite-plus/test/browser'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { channelSummary } from '@/features/contacts/im-platform/__tests__/fixtures/channel-client'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createWorkspacePermissionsFixture } from '@/test/console/workspace-permissions'
import { hold, installFakeApi } from '@/test/fake-api'
import { createTestQueryClient } from '@/test/query-client'
import { ContactsManagementRuntimeProvider } from '../composition'
import { ContactsDirectoryPage } from '../directory-page'
import { alice, bob } from './fixtures/data'

const identityId = '01a18a00-0000-7000-8000-000000000003'

async function setup(
  contacts: HumanInputContact[] = [alice, bob],
  permissionKeys = ['contact.manage'],
  searchParams = '',
  {
    role = 'normal',
    rbacEnabled = true,
    deferPermissions = false,
  }: {
    role?: TenantAccountRole
    rbacEnabled?: boolean
    deferPermissions?: boolean
  } = {},
) {
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: {
          rbac: { myPermissions: { get: () => createWorkspacePermissionsFixture(permissionKeys) } },
          humanInput: {
            v2: {
              contacts: {
                get: (input) => {
                  const query = input?.query
                  const data = contacts.filter(
                    (contact) => !query?.group || contact.type === query.group,
                  )
                  const limit = query?.limit ?? 20
                  return { data: data.slice(0, limit), limit, total: data.length, page: 1 }
                },
                byContactId: {
                  get: ({ params }) => ({
                    contact: contacts.find((contact) => contact.id === params.contact_id)!,
                    im_binding_details: [],
                  }),
                  imBindings: {
                    put: ({ params }) => ({
                      contact: contacts.find((contact) => contact.id === params.contact_id)!,
                    }),
                  },
                },
              },
              channels: {
                get: () => ({
                  channels: [
                    channelSummary({ id: 'channel-email', kind: 'email', provider: 'resend' }),
                    channelSummary({ id: 'channel-feishu', provider: 'feishu' }),
                  ],
                }),
              },
              imIdentities: {
                get: () => ({
                  data: [
                    {
                      id: identityId,
                      provider: 'feishu',
                      provider_user_id: 'alice-im',
                      binding_status: 'unbound',
                    },
                  ],
                  limit: 20,
                  page: 1,
                  total: 1,
                }),
              },
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)
  const permissions = deferPermissions
    ? hold(fake.console.workspaces.current.rbac.myPermissions.get)
    : undefined
  const queryClient = createTestQueryClient()
  seedCurrentWorkspaceQuery(queryClient, { role })
  seedFeatures(queryClient, { im_centrally_managed: false })
  seedSystemFeatures(queryClient, { rbac_enabled: rbacEnabled })
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter hasMemory searchParams={searchParams}>
        <ContactsManagementRuntimeProvider>
          <div className="isolate h-screen">
            <ContactsDirectoryPage />
          </div>
        </ContactsManagementRuntimeProvider>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
  )
  return { screen, queryClient, permissions, api: fake.console.workspaces.current.humanInput.v2 }
}

async function assertRowCellsOpenDetails(
  row: Locator,
  trigger: Locator,
  details: Locator,
  cellOffset: number,
) {
  for (const index of [1, 2, 3]) {
    const cell = row.getByRole('cell').nth(index + cellOffset)
    const rowBounds = row.element().getBoundingClientRect()
    const cellBounds = cell.element().getBoundingClientRect()
    await row.click({
      position: {
        x: cellBounds.right - rowBounds.left - 4,
        y: cellBounds.top - rowBounds.top + cellBounds.height / 2,
      },
    })
    await expect.element(details).toBeVisible()
    await expect.element(details.getByRole('heading', { name: 'Alice', exact: true })).toHaveFocus()
    await details.getByRole('button', { name: 'contacts.action.close' }).click()
    await expect.element(details).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  }
  await userEvent.keyboard('{Enter}')
  await expect.element(details).toBeVisible()
}

it('waits for built-in permissions before loading contacts for an owner with RBAC disabled', async () => {
  const { screen, queryClient, permissions, api } = await setup(
    [alice],
    ['contact.view', 'contact.manage', 'channel.manage'],
    '',
    { role: 'owner', rbacEnabled: false, deferPermissions: true },
  )
  try {
    assert.isDefined(permissions)
    await permissions.arrived
    await expect
      .element(screen.getByText('contacts.directory.noAccessTitle'))
      .not.toBeInTheDocument()
    expect(api.contacts.get).not.toHaveBeenCalled()

    permissions.release()
    await expect
      .element(screen.getByRole('row', { name: /Alice/ }).getByRole('checkbox'))
      .toBeVisible()
  } finally {
    queryClient.clear()
  }
})

it('opens details from the full row without consuming selection, with management=true', async () => {
  await page.viewport(1280, 720)
  const { screen, queryClient } = await setup([alice, bob], ['contact.manage'])
  try {
    const row = screen.getByRole('row', { name: /Alice/ })
    const trigger = row.getByRole('button', { name: /Alice alice@example.com/ })
    const details = screen.getByRole('region', { name: 'Alice', exact: true })
    await expect.element(trigger).toBeVisible()
    const checkbox = row.getByRole('checkbox')
    await checkbox.click()
    await expect.element(checkbox).toBeChecked()
    await expect.element(details).not.toBeInTheDocument()
    await checkbox.click()
    await assertRowCellsOpenDetails(row, trigger, details, 1)
  } finally {
    queryClient.clear()
  }
})

it('opens details from the full row without consuming selection, with management=false', async () => {
  await page.viewport(1280, 720)
  const { screen, queryClient } = await setup([alice, bob], ['contact.view'])
  try {
    const row = screen.getByRole('row', { name: /Alice/ })
    const trigger = row.getByRole('button', { name: /Alice alice@example.com/ })
    const details = screen.getByRole('region', { name: 'Alice', exact: true })
    await expect.element(trigger).toBeVisible()
    await expect.element(row.getByRole('checkbox')).not.toBeInTheDocument()
    await expect.element(screen.getByText('contacts.directory.viewOnly')).toBeVisible()
    await assertRowCellsOpenDetails(row, trigger, details, 0)
  } finally {
    queryClient.clear()
  }
})

it('denies the directory and its deep-linked detail to a channel manager without contact permissions', async () => {
  const { screen, queryClient, api } = await setup(
    [alice],
    ['channel.manage'],
    `?contact_id=${alice.id}`,
  )
  try {
    await expect.element(screen.getByText('contacts.directory.noAccessTitle')).toBeVisible()
    expect(api.contacts.get).not.toHaveBeenCalled()
    expect(api.contacts.byContactId.get).not.toHaveBeenCalled()
  } finally {
    queryClient.clear()
  }
})

it('binds an IM identity from the configured workspace channels', async () => {
  const { screen, queryClient, api } = await setup(
    [{ ...alice, type: 'workspace' }],
    ['contact.manage'],
    `?contact_id=${alice.id}`,
  )
  try {
    const panel = screen.getByRole('region', { name: 'Alice', exact: true })
    await panel.getByRole('button', { name: 'contacts.imBinding.bind' }).click()
    const dialog = page.getByRole('dialog', { name: /imBinding.changeTitle.*Feishu/ })
    await dialog.getByRole('combobox', { name: 'contacts.imBinding.contactLabel' }).click()
    await page.getByRole('option', { name: /alice-im/ }).click()
    await dialog.getByRole('button', { name: 'contacts.imBinding.saveBinding' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    expect(api.channels.get).toHaveBeenCalledOnce()
    expect(api.contacts.byContactId.imBindings.put).toHaveBeenCalledWith({
      params: { contact_id: alice.id },
      body: { identity_id: identityId },
    })
  } finally {
    queryClient.clear()
  }
})

it('keeps keyboard-focused final rows above the floating bulk bar', async () => {
  await page.viewport(1280, 500)
  const contacts = Array.from({ length: 20 }, (_, index) => ({
    ...alice,
    id: `contact-${index}`,
    name: `Person ${index}`,
    email: `person${index}@example.com`,
  }))
  const { screen, queryClient } = await setup(contacts)
  try {
    await screen.getByRole('checkbox', { name: /selectContact.*Person 0/ }).click()
    const last = screen.getByRole('button', { name: 'Person 19 person19@example.com' })
    await expect.element(last).toBeVisible()
    last.element().focus()
    await expect.element(last).toHaveFocus()
    const bar = screen.getByRole('button', { name: 'contacts.directory.removeSelected' })
    expect(last.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
      bar.element().getBoundingClientRect().top,
    )
  } finally {
    queryClient.clear()
  }
})

it('vertically centers header and row checkboxes and coordinates selection via CheckboxGroup', async () => {
  await page.viewport(1280, 720)
  const { screen, queryClient } = await setup([alice, bob])
  try {
    const selectAll = screen.getByRole('checkbox', { name: 'contacts.directory.selectAll' })
    const aliceCheckbox = screen.getByRole('checkbox', { name: /selectContact.*Alice/ })
    const bobCheckbox = screen.getByRole('checkbox', { name: /selectContact.*Bob/ })
    await expect.element(selectAll).toBeVisible()
    await expect.element(aliceCheckbox).toBeVisible()

    const headerRowRect = selectAll.element().closest('tr')!.getBoundingClientRect()
    const headerCbRect = selectAll.element().getBoundingClientRect()
    expect(
      Math.abs(
        (headerCbRect.top + headerCbRect.bottom) / 2 -
          (headerRowRect.top + headerRowRect.bottom) / 2,
      ),
    ).toBeLessThanOrEqual(0.5)

    const bodyRowRect = aliceCheckbox.element().closest('tr')!.getBoundingClientRect()
    const bodyCbRect = aliceCheckbox.element().getBoundingClientRect()
    expect(
      Math.abs(
        (bodyCbRect.top + bodyCbRect.bottom) / 2 - (bodyRowRect.top + bodyRowRect.bottom) / 2,
      ),
    ).toBeLessThanOrEqual(0.5)

    await aliceCheckbox.click()
    await expect.element(selectAll).toHaveAttribute('aria-checked', 'mixed')
    await selectAll.click()
    await expect.element(selectAll).toBeChecked()
    await expect.element(aliceCheckbox).toBeChecked()
    await expect.element(bobCheckbox).toBeChecked()
    await selectAll.click()
    await expect.element(selectAll).not.toBeChecked()
    await expect.element(aliceCheckbox).not.toBeChecked()
    await expect.element(bobCheckbox).not.toBeChecked()
  } finally {
    queryClient.clear()
  }
})

it('keeps the select-all checkbox unchecked and disabled when only workspace contacts are listed', async () => {
  await page.viewport(1280, 720)
  const workspaceContact: HumanInputContact = { ...alice, type: 'workspace' }
  const { screen, queryClient } = await setup([workspaceContact])
  try {
    const selectAll = screen.getByRole('checkbox', { name: 'contacts.directory.selectAll' })
    await expect.element(selectAll).toBeVisible()
    await expect.element(selectAll).toBeDisabled()
    await expect.element(selectAll).not.toBeChecked()
  } finally {
    queryClient.clear()
  }
})
