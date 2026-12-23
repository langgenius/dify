import { page, userEvent } from 'vite-plus/test/browser'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { apiError, hold } from '@/test/fake-api'
import {
  server,
  renderExternalRoster as setup,
  setupRosterRequests,
  vendorId,
} from './external-roster-fixture'

// boundary: assert the user-facing controls with the real roster translations.
vi.unmock('react-i18next')

const requests = setupRosterRequests()
const card = (name: string) => page.getByRole('listitem', { name, exact: true })
const search = () => page.getByRole('searchbox', { name: 'Search agents', exact: true })

async function openActions(name: string) {
  await expect.element(card(name)).toBeVisible()
  await card(name).hover()
  await card(name)
    .getByRole('button', { name: `More actions for ${name}`, exact: true })
    .click()
}

it('tabs from the active roster tab to filters and reaches More actions right after each card link', async () => {
  server.assets[0] = {
    ...server.assets[0]!,
    reference_count: 2,
    tags: [{ id: '00000000-0000-4000-8000-000000000011', name: 'Research', type: 'agent' }],
  }
  await setup({ pageOwner: true, searchParams: '?agent_type=external' })
  const vendor = card('Vendor Screening Agent')
  await expect.element(vendor).toBeVisible()
  await page.getByRole('tab', { name: /^External agents beta$/i }).click()
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('radio', { name: 'All', exact: true })).toHaveFocus()

  const link = vendor.getByRole('link', { name: 'Vendor Screening Agent' })
  await expect.element(link).toBeVisible()
  link.element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(vendor.getByRole('button', { name: /More actions/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(vendor.getByRole('button', { name: /Research/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(vendor.getByRole('button', { name: /Apps using/ })).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(page.getByRole('link', { name: 'Contract Review Agent' })).toHaveFocus()
})

it('offers a references retry without presenting the failed request as zero apps', async () => {
  const pending = hold(requests.references)
  await setup()
  const trigger = card('Contract Review Agent').getByRole('button', {
    name: 'Apps using Contract Review Agent',
    exact: true,
  })
  await trigger.click()
  await expect.element(page.getByRole('status')).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Temporary server failure.' }))
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()
  await expect.element(trigger).toHaveTextContent('Apps')
  await expect
    .element(page.getByText('No apps using this agent are visible to you.', { exact: true }))
    .not.toBeInTheDocument()
  await expect.element(page.getByRole('alert')).toBeVisible()
  await page.getByRole('menuitem', { name: 'Retry', exact: true }).click()
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('menu').getByText('No apps using this agent are visible to you.'))
    .toBeVisible()
  expect(requests.references).toHaveBeenCalledTimes(2)
})

it('shows zero references as text and loads permitted apps only when their menu opens', async () => {
  server.assets[0] = { ...server.assets[0]!, reference_count: 0 }
  server.assets[1] = { ...server.assets[1]!, reference_count: 7 }
  requests.references.mockResolvedValue(
    createExternalAgentReferences({
      apps: [
        {
          app_id: '55555555-5555-4555-8555-555555555555',
          name: 'Contract workspace',
          status: 'normal',
          mode: 'workflow',
          node_ids: ['11111111-1111-4111-8111-111111111111'],
          icon_type: 'emoji',
          icon: '🐙',
          icon_background: '#E4FBCC',
          icon_url: null,
        },
      ],
    }),
  )
  await setup()
  await expect.element(card('Contract Review Agent')).toBeVisible()
  const trigger = card('Contract Review Agent').getByRole('button', {
    name: 'Apps using Contract Review Agent',
    exact: true,
  })
  await expect.element(trigger).toHaveTextContent('7 apps')
  await expect.element(card('Vendor Screening Agent').getByText('0 apps')).toBeVisible()
  await expect
    .element(
      card('Vendor Screening Agent').getByRole('button', {
        name: 'Apps using Vendor Screening Agent',
        exact: true,
      }),
    )
    .not.toBeInTheDocument()
  expect(requests.references).not.toHaveBeenCalled()
  await trigger.click()
  const item = page.getByRole('menuitem', { name: 'Contract workspace', exact: true })
  await expect
    .element(item)
    .toHaveAttribute('href', '/app/55555555-5555-4555-8555-555555555555/workflow')
  await expect.element(item.getByText('🐙')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveTextContent('7 apps')
  expect(requests.references).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: createExternalAgentAsset().id },
  })
})

async function expectRestrictedRoleManagement(role: 'editor' | 'normal') {
  await setup({ role })
  await expect
    .element(page.getByRole('button', { name: 'Connect external agent', exact: true }))
    .not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: /More actions for/ }))
    .not.toBeInTheDocument()
  await expect
    .element(
      card('Contract Review Agent').getByRole('link', {
        name: 'Contract Review Agent',
        exact: true,
      }),
    )
    .toHaveAttribute(
      'href',
      `/external-agent/${createExternalAgentAsset().id}/${role === 'normal' ? 'monitoring' : 'overview'}`,
    )
  expect(requests.detail).not.toHaveBeenCalled()
  expect(requests.references).not.toHaveBeenCalled()
}

it('restricts editor management while routing only to overview', async () => {
  await expectRestrictedRoleManagement('editor')
  await expect
    .element(
      card('Contract Review Agent').getByRole('button', {
        name: 'Apps using Contract Review Agent',
        exact: true,
      }),
    )
    .toBeVisible()
})

it('restricts normal management while routing only to monitoring', async () => {
  await expectRestrictedRoleManagement('normal')
  await expect
    .element(
      card('Contract Review Agent').getByRole('button', {
        name: 'Apps using Contract Review Agent',
        exact: true,
      }),
    )
    .not.toBeInTheDocument()
})

it('keeps asset management available when execution is disabled but blocks new connections', async () => {
  requests.capabilities.mockResolvedValue(createExternalAgentCapabilities({ enabled: false }))
  await setup()
  await expect
    .element(page.getByRole('button', { name: 'Connect external agent', exact: true }))
    .toBeDisabled()
  await openActions('Contract Review Agent')
  await expect.element(page.getByRole('menuitem', { name: 'Edit info', exact: true })).toBeVisible()
})

it('keeps canceled info drafts local and PATCHes only changed fields with the loaded metadata revision', async () => {
  const agent = createExternalAgentAsset({
    description: 'Reviews contracts for risky terms.\r\nFlags clauses for legal review.',
    metadata_revision: 4,
  })
  server.assets[1] = agent
  await setup()
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit info', exact: true })
  const name = dialog.getByRole('textbox', { name: 'Name', exact: true })
  const save = dialog.getByRole('button', { name: 'Save', exact: true })
  await expect.element(save).toBeDisabled()
  await name.fill('Discard this draft')
  await expect.element(save).toBeEnabled()
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  await expect.element(name).toHaveValue('Contract Review Agent')
  await expect.element(save).toBeDisabled()
  await name.fill(' Contract Review Agent ')
  await expect.element(save).toBeDisabled()
  const description = dialog.getByRole('textbox', { name: 'Description', exact: true })
  const originalDescription = 'Reviews contracts for risky terms.\nFlags clauses for legal review.'
  await expect.element(description).toHaveValue(originalDescription)
  await description.fill('Updated description')
  await expect.element(save).toBeEnabled()
  await name.fill(' Contract Analyzer ')
  await description.fill(originalDescription)
  await expect.element(save).toBeEnabled()
  await name.fill('Contract Review Agent')
  await expect.element(save).toBeDisabled()
  await name.fill(' Contract Analyzer ')
  await save.click()
  await expect.element(card('Contract Analyzer')).toBeVisible()
  expect(requests.info).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: createExternalAgentAsset().id },
    body: { expected_revision: 4, changes: { name: 'Contract Analyzer' } },
  })
})

it('restores focus to search when an edited name no longer matches the roster filter', async () => {
  await setup({ searchParams: '?external_keyword=Contract' })
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit info', exact: true })
  await dialog.getByRole('textbox', { name: 'Name', exact: true }).fill('Legal Review Agent')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(page.getByText('No matching agents', { exact: true })).toBeVisible()
  await expect.element(search()).toHaveFocus()
})

it('preserves a conflicted info draft until explicitly loading the latest metadata revision', async () => {
  requests.info.mockRejectedValueOnce(
    apiError({ status: 409, message: 'Metadata revision changed.', code: 'conflict' }),
  )
  await setup()
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit info', exact: true })
  const name = dialog.getByRole('textbox', { name: 'Name', exact: true })
  await name.fill('My draft')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .element(
      dialog.getByText('This configuration changed. Load the latest version before saving again.', {
        exact: true,
      }),
    )
    .toBeVisible()
  await expect.element(name).toHaveValue('My draft')
  server.assets[1] = createExternalAgentAsset({ name: 'Latest name', metadata_revision: 2 })
  await dialog.getByRole('button', { name: 'Load latest configuration', exact: true }).click()
  await expect.element(name).toHaveValue('Latest name')
  await name.fill('Final name')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.element(card('Final name')).toBeVisible()
  expect(requests.info).toHaveBeenLastCalledWith({
    params: { agent_id: createExternalAgentAsset().id },
    body: { expected_revision: 2, changes: { name: 'Final name' } },
  })
})

it('does not reset another agent save when a closed edit session finishes reloading', async () => {
  requests.info.mockRejectedValueOnce(
    apiError({ status: 409, message: 'Metadata revision changed.', code: 'conflict' }),
  )
  const { queryClient } = await setup()
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit info', exact: true })
  const name = dialog.getByRole('textbox', { name: 'Name', exact: true })
  await name.fill('First draft')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  const reload = dialog.getByRole('button', { name: 'Load latest configuration', exact: true })
  await expect.element(reload).toBeVisible()
  const lateDetail = hold(requests.detail)
  await reload.click()
  await lateDetail.arrived
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await openActions('Vendor Screening Agent')
  await page.getByRole('menuitem', { name: 'Edit info', exact: true }).click()
  await expect.element(name).toHaveValue('Vendor Screening Agent')
  await name.fill('Second draft')
  const pendingSave = hold(requests.info)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await pendingSave.arrived
  await expect.element(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  lateDetail.resolve(createExternalAgentDetail({ asset: server.assets[1]! }))
  await expect.poll(() => queryClient.isFetching()).toBe(0)
  await expect.element(dialog.getByRole('button', { name: 'Cancel', exact: true })).toBeDisabled()
  pendingSave.resolve(createExternalAgentAsset({ ...server.assets[0]!, name: 'Second draft' }))
  await expect.element(dialog).not.toBeInTheDocument()
})

it('waits for the server enabled result before updating filtered results and global totals', async () => {
  const saved = hold(requests.enabled)
  await setup({ searchParams: '?external_status=disabled' })
  await openActions('Vendor Screening Agent')
  await page.getByRole('menuitem', { name: 'Enable agent', exact: true }).click()
  const dialog = page.getByRole('alertdialog', { name: 'Enable agent?', exact: true })
  await dialog.getByRole('button', { name: 'Enable agent', exact: true }).click()
  await expect
    .element(dialog.getByRole('button', { name: 'Enable agent', exact: true }))
    .toBeDisabled()
  await saved.arrived
  expect(requests.enabled).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: vendorId },
    body: { enabled: true },
  })
  const updated = createExternalAgentAsset({ ...server.assets[0], enabled: true })
  server.assets[0] = updated
  saved.resolve(updated)
  await expect.element(page.getByText('No matching agents', { exact: true })).toBeVisible()
  await expect.element(page.getByRole('radio', { name: 'Enabled 2', exact: true })).toBeVisible()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(search()).toHaveFocus()
})

it('requires a deletion-impact response and retains reachable focus after server-confirmed removal', async () => {
  const impact = hold(requests.references)
  await setup()
  await openActions('Vendor Screening Agent')
  await page.getByRole('menuitem', { name: 'Delete agent', exact: true }).click()
  const dialog = page.getByRole('alertdialog', { name: 'Delete agent?', exact: true })
  await expect
    .element(dialog.getByRole('button', { name: 'Delete agent', exact: true }))
    .toBeDisabled()
  impact.resolve(createExternalAgentReferences({ may_have_in_flight: true }))
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(requests.remove).not.toHaveBeenCalled()
  await openActions('Vendor Screening Agent')
  await page.getByRole('menuitem', { name: 'Delete agent', exact: true }).click()
  await expect
    .element(dialog.getByRole('button', { name: 'Delete agent', exact: true }))
    .toBeEnabled()
  await dialog.getByRole('button', { name: 'Delete agent', exact: true }).click()
  await expect.element(card('Vendor Screening Agent')).not.toBeInTheDocument()
  expect(requests.remove).toHaveBeenCalledExactlyOnceWith({ params: { agent_id: vendorId } })
  await expect
    .element(page.getByRole('link', { name: 'Contract Review Agent', exact: true }))
    .toHaveFocus()
})

it('switches deletion to disabling the same agent without sending a delete request', async () => {
  await setup()
  await openActions('Contract Review Agent')
  await page.getByRole('menuitem', { name: 'Delete agent', exact: true }).click()
  const deletion = page.getByRole('alertdialog', { name: 'Delete agent?', exact: true })
  await expect.element(deletion).toBeVisible()
  await deletion.getByRole('button', { name: 'Disable agent', exact: true }).click()
  const disabling = page.getByRole('alertdialog', { name: 'Disable agent?', exact: true })
  await expect.element(disabling).toBeVisible()
  await disabling.getByRole('button', { name: 'Disable agent', exact: true }).click()
  await expect.element(disabling).not.toBeInTheDocument()
  expect(requests.enabled).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: createExternalAgentAsset().id },
    body: { enabled: false },
  })
  expect(requests.remove).not.toHaveBeenCalled()
})
