import type { Recipient } from '../../../../types'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { MemberList } from '../member-list'
import { members } from './recipient-test-data'

beforeEach(async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
})

const list = [
  { ...members[0]!, name: 'Owner', email: 'owner@example.com' },
  { ...members[1]!, name: 'Pending User', status: 'pending' },
]

function Caller({ searchValue }: { searchValue: string }) {
  const [value, setValue] = useState<Recipient[]>([{ type: 'member', user_id: 'member-1' }])
  return (
    <>
      <MemberList
        value={value}
        searchValue={searchValue}
        list={list}
        onSelect={(user_id) => setValue((previous) => [...previous, { type: 'member', user_id }])}
        email="owner@example.com"
      />
      <output aria-label="Recipients">{JSON.stringify(value)}</output>
    </>
  )
}

it('filters members by the typed text and applies selection so the same recipient cannot be added twice', async () => {
  const screen = await render(<Caller searchValue="OWNER" />)
  await expect.element(page.getByRole('button', { name: /Owner/ })).toBeDisabled()
  await expect.element(page.getByText('workspaceMembers.members.you')).toBeVisible()
  await expect.element(page.getByText('Pending User')).not.toBeInTheDocument()
  await screen.rerender(<Caller searchValue="pending" />)
  await expect.element(page.getByText('workspaceMembers.members.invited')).toBeVisible()
  const pending = page.getByRole('button', { name: /Pending User/ })
  await pending.click()
  await expect.element(pending).toBeDisabled()
  await expect
    .element(page.getByRole('status', { name: 'Recipients' }))
    .toHaveTextContent(
      '[{"type":"member","user_id":"member-1"},{"type":"member","user_id":"member-2"}]',
    )
})

it('renders nothing when no member matches', async () => {
  await render(<Caller searchValue="missing" />)
  await expect.element(page.getByRole('button')).not.toBeInTheDocument()
})
