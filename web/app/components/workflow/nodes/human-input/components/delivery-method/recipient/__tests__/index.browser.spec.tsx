import type { RecipientData } from '../../../../types'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import Recipient from '../index'

const i18nPrefix = 'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure'

const members = {
  accounts: [
    {
      id: 'member-1',
      email: 'member-1@example.com',
      name: 'Member One',
      avatar_url: null,
      role: 'normal',
      status: 'active',
      member_status: 'active' as const,
    },
    {
      id: 'member-2',
      email: 'member-2@example.com',
      name: 'Member Two',
      avatar_url: null,
      role: 'normal',
      status: 'active',
      member_status: 'active' as const,
    },
  ],
}

it('retains member and external recipients through additions, deletions and workspace delivery changes', async () => {
  function RecipientForm() {
    const [data, setData] = useState<RecipientData>({ whole_workspace: false, items: [] })
    return (
      <>
        <Recipient data={data} onChange={setData} />
        <output aria-label="Recipients">{JSON.stringify(data)}</output>
      </>
    )
  }
  await page.viewport(1280, 900)
  onTestFinished(
    installFakeApi({
      console: { workspaces: { current: { members: { get: () => members } } } },
    }),
  )
  const { wrapper } = createConsoleQueryWrapper({
    accountProfile: { email: 'owner@example.com' },
    currentWorkspace: { name: "Dify's Lab" },
  })
  await render(<RecipientForm />, { wrapper })
  const memberTrigger = page.getByRole('combobox', {
    name: `${i18nPrefix}.memberSelector.title ${i18nPrefix}.memberSelector.trigger`,
  })
  await userEvent.click(memberTrigger)
  const memberOne = page.getByRole('option', { name: /Member One/ })
  await userEvent.click(memberOne)
  await expect.element(memberOne).toHaveAttribute('aria-selected', 'true')
  await expect.element(memberOne).toHaveAttribute('aria-disabled', 'true')
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  const chips = page.getByRole('toolbar', { name: `${i18nPrefix}.memberSelector.title` })
  await expect.element(chips.getByText('member-1@example.com')).toBeVisible()
  const input = page.getByRole('combobox', { name: `${i18nPrefix}.memberSelector.title` })
  await input.fill('external@example.com')
  await userEvent.keyboard('{Enter}')
  await expect.element(chips.getByText('external@example.com')).toBeVisible()
  await input.fill('member-2@example.com')
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('status', { name: 'Recipients' })).toHaveTextContent(
    JSON.stringify({
      whole_workspace: false,
      items: [
        { type: 'member', user_id: 'member-1' },
        { type: 'external', email: 'external@example.com' },
        { type: 'member', user_id: 'member-2' },
      ],
    }),
  )
  await userEvent.keyboard('{Backspace}')
  await expect.element(chips.getByText('member-2@example.com')).not.toBeInTheDocument()
  await userEvent.keyboard('{Backspace}')
  await expect.element(chips.getByText('external@example.com')).not.toBeInTheDocument()
  await expect.element(chips.getByText('member-2@example.com')).not.toBeInTheDocument()
  await userEvent.click(page.getByRole('switch', { name: /allMembers/ }))
  await expect.element(page.getByRole('switch')).toBeChecked()
  await expect.element(page.getByRole('status', { name: 'Recipients' })).toHaveTextContent(
    JSON.stringify({
      whole_workspace: true,
      items: [{ type: 'member', user_id: 'member-1' }],
    }),
  )
})
