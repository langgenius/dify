import type { ComponentProps } from 'react'
import { Dialog, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import datasetSettings from '@/i18n/locales/en-US/dataset-settings.json'
import { PermissionLevel } from '@/models/permission'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import PermissionSelector from '../index'

vi.unmock('react-i18next')

const memberList = [
  { id: 'user-1', name: 'Current User', email: 'current@example.com', avatar_url: '' },
  { id: 'user-2', name: 'John Doe', email: 'john@example.com', avatar_url: '' },
  { id: 'user-3', name: 'Jane Smith', email: 'jane@example.com', avatar_url: '' },
]
type SelectorProps = ComponentProps<typeof PermissionSelector>
type Options = Partial<
  Pick<
    SelectorProps,
    | 'disabled'
    | 'disableWhenRbacEnabled'
    | 'permissionChangeDisabled'
    | 'permission'
    | 'value'
    | 'invalid'
    | 'onMemberSelect'
  >
>

// The reusable selector is controlled; this caller accepts its public changes without duplicating its logic.
function ControlledSelector({
  permission: initialPermission = PermissionLevel.onlyMe,
  value: initialValue = ['user-1'],
  onMemberSelect,
  ...props
}: Options) {
  const [permission, setPermission] = useState<SelectorProps['permission']>(initialPermission)
  const [value, setValue] = useState(initialValue)
  return (
    <>
      <span id="permission-label">Knowledge permission</span>
      <span id="permission-help">Choose who can read this knowledge.</span>
      <PermissionSelector
        {...props}
        ariaLabelledBy="permission-label"
        ariaDescribedBy="permission-help"
        permission={permission}
        value={value}
        memberList={memberList}
        onChange={setPermission}
        onMemberSelect={(memberIds) => {
          onMemberSelect?.(memberIds)
          setValue(memberIds)
        }}
      />
    </>
  )
}
async function setup(
  { inDialog, ...props }: Options & { inDialog?: boolean } = {},
  rbacEnabled = false,
) {
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1', name: 'Current User', email: 'current@example.com' },
    systemFeatures: { rbac_enabled: rbacEnabled },
  })
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { common, datasetSettings } },
    keySeparator: false,
  })
  const content = (next: Options) => (
    <Wrapper>
      <I18nextProvider i18n={i18n}>
        {inDialog ? (
          <Dialog defaultOpen>
            <DialogContent>
              <DialogTitle>Knowledge settings</DialogTitle>
              <ControlledSelector {...next} />
            </DialogContent>
          </Dialog>
        ) : (
          <ControlledSelector {...next} />
        )}
      </I18nextProvider>
    </Wrapper>
  )
  const screen = await render(content(props))
  return { screen, rerender: (next: Options) => screen.rerender(content(next)) }
}

it('keeps the visibility and selected members in the field name across close and reopen', async () => {
  const { screen } = await setup()
  const onlyMe = screen.getByRole('button', { name: 'Knowledge permission Only me' })
  await expect.element(onlyMe).toHaveAccessibleDescription('Choose who can read this knowledge.')
  await onlyMe.click()
  await screen.getByRole('radio', { name: 'All team members', exact: true }).click()
  const all = screen.getByRole('button', { name: 'Knowledge permission All team members' })
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(all).toHaveFocus()
  await all.click()
  await expect
    .element(screen.getByRole('radio', { name: 'All team members', exact: true }))
    .toBeChecked()
  await screen.getByRole('radio', { name: 'Partial team members', exact: true }).click()
  const john = screen.getByRole('option', { name: 'John Doe john@example.com' })
  await expect.element(john).toHaveAttribute('aria-selected', 'false')
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  await expect.element(screen.getByRole('listbox', { name: 'Partial team members' })).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  const partial = screen.getByRole('button', {
    name: 'Knowledge permission Current User, John Doe',
  })
  await expect.element(partial).toHaveFocus()
  await expect.element(partial).toHaveAccessibleDescription('Choose who can read this knowledge.')
  await partial.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'false')
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  await screen.getByRole('radio', { name: 'Only me', exact: true }).click()
  await expect.element(onlyMe).toHaveFocus()
  await onlyMe.click()
  await screen.getByRole('radio', { name: 'Partial team members', exact: true }).click()
  await expect.element(john).toHaveAttribute('aria-selected', 'false')
})

it('keeps the current user selected and unavailable in the member list', async () => {
  const { screen } = await setup({ permission: PermissionLevel.partialMembers, value: [] })
  await screen.getByRole('button', { name: 'Knowledge permission Current User' }).click()
  const me = screen.getByRole('option', { name: 'Current User(You) current@example.com' })
  await expect.element(me).toHaveAttribute('aria-selected', 'true')
  await expect.element(me).toHaveAttribute('aria-disabled', 'true')
})

it.each([
  { name: 'includes the current user', value: ['user-1'], added: ['user-1', 'user-2'] },
  { name: 'omits the current user', value: [], added: ['user-2'] },
  {
    name: 'keeps an id that is no longer in the member list',
    value: ['user-1', 'removed-user'],
    added: ['user-1', 'removed-user', 'user-2'],
  },
  {
    name: 'lists the current user after another member',
    value: ['user-3', 'user-1'],
    added: ['user-3', 'user-1', 'user-2'],
  },
])('reports member toggles in the caller value shape when it $name', async ({ value, added }) => {
  const onMemberSelect = vi.fn()
  const { screen } = await setup({
    permission: PermissionLevel.partialMembers,
    value,
    onMemberSelect,
  })
  await screen.getByRole('button', { name: /Knowledge permission Current User/ }).click()
  const john = screen.getByRole('option', { name: 'John Doe john@example.com' })
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  expect(onMemberSelect).toHaveBeenLastCalledWith(added)
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'false')
  expect(onMemberSelect).toHaveBeenLastCalledWith(value)
  expect(onMemberSelect).toHaveBeenCalledTimes(2)
})

it('freezes an open picker when disabled and retains selection until it is unlocked', async () => {
  const props = { permission: PermissionLevel.partialMembers, value: ['user-1', 'user-2'] }
  const { screen, rerender } = await setup(props)
  await screen.getByRole('button', { name: /Knowledge permission Current User/ }).click()
  const john = screen.getByRole('option', { name: 'John Doe john@example.com' })
  const onlyMe = screen.getByRole('radio', { name: 'Only me', exact: true })
  const search = screen.getByRole('combobox', { name: 'Search', exact: true })
  await rerender({ ...props, disabled: true })
  await expect.element(john).toHaveAttribute('aria-disabled', 'true')
  await expect.element(onlyMe).toBeDisabled()
  await expect.element(search).toBeDisabled()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  await expect.element(screen.getByRole('radio', { name: 'Partial team members' })).toBeChecked()
  await rerender({ ...props, disabled: false })
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'false')
  await onlyMe.click()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Knowledge permission Only me' }))
    .toHaveFocus()
})

it('allows member edits while visibility changes are locked', async () => {
  const { screen } = await setup({
    permission: PermissionLevel.partialMembers,
    permissionChangeDisabled: true,
  })
  await screen.getByRole('button', { name: 'Knowledge permission Current User' }).click()
  const onlyMe = screen.getByRole('radio', { name: 'Only me', exact: true })
  await expect.element(onlyMe).toBeDisabled()
  await expect.element(screen.getByRole('radio', { name: 'Partial team members' })).toBeChecked()
  const john = screen.getByRole('option', { name: 'John Doe john@example.com' })
  await john.click()
  await expect.element(john).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{Escape}')
  await expect
    .element(screen.getByRole('button', { name: 'Knowledge permission Current User, John Doe' }))
    .toHaveFocus()
})

it('updates visibility with arrow navigation without closing the popover', async () => {
  const { screen } = await setup()
  await screen.getByRole('button', { name: 'Knowledge permission Only me' }).click()
  const onlyMe = screen.getByRole('radio', { name: 'Only me', exact: true })
  await expect.element(onlyMe).toBeVisible()
  onlyMe.element().focus()
  await userEvent.keyboard('{ArrowDown}')
  const all = screen.getByRole('radio', { name: 'All team members', exact: true })
  await expect.element(all).toHaveFocus()
  await expect.element(all).toBeChecked()
  await expect
    .element(screen.getByRole('dialog', { name: 'Permissions', exact: true }))
    .toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Knowledge permission All team members' }))
    .toHaveFocus()
})

it('moves from the visibility options to the member search and toggles members from the keyboard', async () => {
  const { screen } = await setup({ permission: PermissionLevel.partialMembers })
  await screen.getByRole('button', { name: 'Knowledge permission Current User' }).click()
  const partial = screen.getByRole('radio', { name: 'Partial team members', exact: true })
  await expect.element(partial).toHaveFocus()
  await userEvent.tab()
  const search = screen.getByRole('combobox', { name: 'Search', exact: true })
  await expect.element(search).toHaveFocus()
  await userEvent.keyboard('jane')
  const jane = screen.getByRole('option', { name: 'Jane Smith jane@example.com' })
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(jane).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(jane).toHaveAttribute('aria-selected', 'true')
  await expect.element(search).toHaveValue('')
  await expect
    .element(screen.getByRole('dialog', { name: 'Permissions', exact: true }))
    .toBeVisible()
  await expect.element(search).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'Knowledge permission Current User, Jane Smith' }))
    .toHaveFocus()
})

it('filters members by name or email ignoring case, shows an empty result and starts the next open unfiltered', async () => {
  const { screen } = await setup({ permission: PermissionLevel.partialMembers })
  const trigger = screen.getByRole('button', { name: 'Knowledge permission Current User' })
  await trigger.click()
  const search = screen.getByRole('combobox', { name: 'Search', exact: true })
  const john = screen.getByRole('option', { name: 'John Doe john@example.com' })
  const jane = screen.getByRole('option', { name: 'Jane Smith jane@example.com' })
  await search.fill('smith')
  await expect.element(john).not.toBeInTheDocument()
  await expect.element(jane).toBeVisible()
  await expect
    .element(screen.getByRole('option', { name: 'Current User(You) current@example.com' }))
    .not.toBeInTheDocument()
  await search.fill('CURRENT')
  await expect
    .element(screen.getByRole('option', { name: 'Current User(You) current@example.com' }))
    .toBeVisible()
  await expect.element(john).not.toBeInTheDocument()
  await search.fill('JOHN@')
  await expect.element(john).toBeVisible()
  await expect.element(jane).not.toBeInTheDocument()
  await search.fill('Nobody')
  await expect.element(screen.getByText(/No members match your search query/)).toBeVisible()
  await expect.element(john).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(search).toHaveValue('')
  await expect.element(john).toBeVisible()
  await expect.element(jane).toBeVisible()
})

it('closes only the permission popover on Escape inside a dialog and keeps the selection', async () => {
  const onMemberSelect = vi.fn()
  const { screen } = await setup({
    permission: PermissionLevel.partialMembers,
    value: ['user-1', 'user-2'],
    onMemberSelect,
    inDialog: true,
  })
  const trigger = screen.getByRole('button', {
    name: 'Knowledge permission Current User, John Doe',
  })
  await trigger.click()
  await expect
    .element(screen.getByRole('radio', { name: 'Partial team members', exact: true }))
    .toHaveFocus()
  await userEvent.tab()
  await expect.element(screen.getByRole('combobox', { name: 'Search', exact: true })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect
    .element(screen.getByRole('dialog', { name: 'Permissions', exact: true }))
    .not.toBeInTheDocument()
  await expect.element(screen.getByRole('dialog', { name: 'Knowledge settings' })).toBeVisible()
  await expect.element(trigger).toHaveFocus()
  expect(onMemberSelect).not.toHaveBeenCalled()
})

it.each([
  { reason: 'readonly settings', props: { disabled: true }, rbac: false, value: 'Only me' },
  {
    reason: 'RBAC access configuration',
    props: {},
    rbac: true,
    value: 'Go to access configuration',
  },
])('prevents opening from $reason', async ({ props, rbac, value }) => {
  const { screen } = await setup(props, rbac)
  const trigger = screen.getByRole('button', { name: `Knowledge permission ${value}` })
  await expect.element(trigger).toBeDisabled()
  await userEvent.tab()
  await expect.element(trigger).not.toHaveFocus()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
})

it('allows the caller to handle RBAC and opens permission editing', async () => {
  const { screen } = await setup({ disableWhenRbacEnabled: false, invalid: true }, true)
  const trigger = screen.getByRole('button', { name: 'Knowledge permission Only me' })
  await expect.element(trigger).toHaveAttribute('aria-invalid', 'true')
  await trigger.click()
  await expect
    .element(screen.getByRole('dialog', { name: 'Permissions', exact: true }))
    .toBeVisible()
})
