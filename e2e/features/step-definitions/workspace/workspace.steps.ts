import type { Page } from '@playwright/test'
import type { DifyWorld } from '../../support/world.ts'
import { Then, When } from '@cucumber/cucumber'
import { ORPCError } from '@orpc/client'
import { expect } from '@playwright/test'
import { waitForConsoleHome } from '../../../support/home.ts'
import { createE2EResourceName } from '../../../support/naming.ts'

const escapeRegExp = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

const isPendingInvitationNotFound = (error: unknown) => {
  if (!(error instanceof ORPCError) || error.status !== 404) return false
  if (error.code === 'pending_invitation_not_found') return true
  if (typeof error.data === 'object' && error.data !== null && 'code' in error.data)
    return error.data.code === 'pending_invitation_not_found'
  return true
}

const waitForMembersSettingsReady = async (page: Page) => {
  await expect(page.getByRole('dialog', { name: 'Settings' })).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('region', { name: 'Members' })).toBeVisible({ timeout: 30_000 })
  await expect(page.getByRole('button', { name: 'Add', exact: true })).toBeVisible({
    timeout: 30_000,
  })
}

const getInvitedEmail = (world: DifyWorld) => {
  const email = world.workspace.invitedEmail
  if (!email) throw new Error('No invited email stored. Run "I invite a disposable email" first.')
  return email
}

const invitedEmailRow = (page: Page, email: string) =>
  page
    .getByRole('region', { name: 'Members' })
    .getByRole('row', { name: new RegExp(escapeRegExp(email), 'i') })

const expectInvitedEmailPending = async (page: Page, email: string) => {
  await waitForMembersSettingsReady(page)
  const row = invitedEmailRow(page, email)
  await expect(row).toBeVisible({ timeout: 30_000 })
  await expect(row.getByText('Invited', { exact: true })).toBeVisible()
}

const expectInvitedEmailAbsent = async (page: Page, email: string) => {
  await waitForMembersSettingsReady(page)
  await expect(invitedEmailRow(page, email)).toHaveCount(0, { timeout: 30_000 })
}

When('I open workspace members settings', async function (this: DifyWorld) {
  await this.getPage().goto('/apps?settings=members')
  await waitForMembersSettingsReady(this.getPage())
})

When(
  'I rename the active workspace to a new disposable E2E name',
  async function (this: DifyWorld) {
    const client = this.getConsoleClient()
    const summary = await client.workspaces.current.summary.get({})
    const originalName = summary.name
    const nextName = createE2EResourceName('Workspace')
    this.workspace.originalName = originalName
    this.workspace.renamedName = nextName
    this.registerCleanup(async () => {
      await client.workspaces.info.post({ body: { name: originalName } })
    })

    const page = this.getPage()
    await page.getByRole('button', { name: 'Edit Workspace Info' }).click()
    const dialog = page.getByRole('dialog', { name: 'Edit Workspace Info' })
    await expect(dialog).toBeVisible()
    await dialog.getByLabel('Workspace Name').fill(nextName)
    const saveButton = dialog.getByRole('button', { name: 'Save' })
    await expect(saveButton).toBeEnabled()
    await saveButton.click()
    await waitForConsoleHome(page)
  },
)

Then(
  'the active workspace name should persist after reopening workspace members settings',
  async function (this: DifyWorld) {
    const renamedName = this.workspace.renamedName
    if (!renamedName) {
      throw new Error(
        'No renamed workspace stored. Run "I rename the active workspace to a new disposable E2E name" first.',
      )
    }

    const page = this.getPage()
    await page.goto('/apps?settings=members')
    await waitForMembersSettingsReady(page)
    await expect(
      page.getByRole('dialog', { name: 'Settings' }).getByText(renamedName, { exact: true }),
    ).toBeVisible()
  },
)

When('I invite a disposable email as an {string}', async function (this: DifyWorld, role: string) {
  const client = this.getConsoleClient()
  const summary = await client.workspaces.current.summary.get({})
  const workspaceId = summary.id
  const email = `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.com`
  this.workspace.invitedEmail = email
  this.registerCleanup(async () => {
    try {
      await client.workspaces.byWorkspaceId.members.pendingInvitations.revoke.post({
        body: { email },
        params: { workspace_id: workspaceId },
      })
    } catch (caughtError) {
      if (isPendingInvitationNotFound(caughtError)) return
      throw caughtError
    }
  })

  const page = this.getPage()
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Add team member' })
  await expect(dialog).toBeVisible()
  await dialog.getByPlaceholder('Type or paste email addresses…').fill(email)
  await dialog.getByPlaceholder('Type or paste email addresses…').press('Enter')
  await dialog.getByRole('combobox', { name: 'Role' }).click()
  const option = page
    .getByRole('listbox')
    .getByRole('option', { name: new RegExp(`^${escapeRegExp(role)}\\b`, 'i') })
  await expect(option).toBeVisible()
  await option.click()
  const submitButton = dialog.getByRole('button', { name: /Send 1 invitation/i })
  await expect(submitButton).toBeEnabled()
  await submitButton.click()
})

Then('the invitation link confirmation dialog should be shown', async function (this: DifyWorld) {
  const dialog = this.getPage().getByRole('dialog', { name: 'Invitation sent' })
  await expect(dialog).toBeVisible({ timeout: 30_000 })
  await expect(dialog.getByText('Invitation Link', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'OK', exact: true })).toBeVisible()
})

When('I close the invitation confirmation dialog', async function (this: DifyWorld) {
  const dialog = this.getPage().getByRole('dialog', { name: 'Invitation sent' })
  await dialog.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(dialog).toBeHidden()
})

Then('the invited email should appear as a pending invitation', async function (this: DifyWorld) {
  await expectInvitedEmailPending(this.getPage(), getInvitedEmail(this))
})

Then(
  'the invited email should still appear as a pending invitation',
  async function (this: DifyWorld) {
    await expectInvitedEmailPending(this.getPage(), getInvitedEmail(this))
  },
)

When('I revoke the pending invitation for the invited email', async function (this: DifyWorld) {
  const email = getInvitedEmail(this)
  const page = this.getPage()
  const actionsButton = page.getByRole('button', { name: `Invitation actions: ${email}` })
  await expect(actionsButton).toBeVisible()
  await actionsButton.click()
  const revokeItem = page.getByRole('menuitem', { name: 'Revoke invitation' })
  await expect(revokeItem).toBeVisible()
  await revokeItem.click()
  const confirmDialog = page.getByRole('alertdialog', {
    name: `Revoke the invitation to ${email}?`,
  })
  await expect(confirmDialog).toBeVisible()
  await confirmDialog.getByRole('button', { name: 'Revoke invitation' }).click()
  await expect(confirmDialog).toBeHidden({ timeout: 30_000 })
})

Then(
  'the invited email should no longer appear as a pending invitation',
  async function (this: DifyWorld) {
    await expectInvitedEmailAbsent(this.getPage(), getInvitedEmail(this))
  },
)

Then(
  'the invited email should not appear as a pending invitation',
  async function (this: DifyWorld) {
    await expectInvitedEmailAbsent(this.getPage(), getInvitedEmail(this))
  },
)
