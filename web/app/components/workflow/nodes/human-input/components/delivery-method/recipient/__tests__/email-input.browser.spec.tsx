import type { Recipient } from '../../../../types'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import EmailInput from '../email-input'
import { members } from './recipient-test-data'

function Caller({ initial = [], disabled = false }: { initial?: Recipient[]; disabled?: boolean }) {
  const [value, setValue] = useState(initial)
  return (
    <>
      <span id="recipient-label">Email recipients</span>
      <EmailInput
        email="owner@example.com"
        value={value}
        list={members}
        labelId="recipient-label"
        onAdd={(email) => setValue((previous) => [...previous, { type: 'external', email }])}
        onSelect={(user_id) => setValue((previous) => [...previous, { type: 'member', user_id }])}
        onDelete={(removed) =>
          setValue((previous) => previous.filter((item) => !removed.includes(item)))
        }
        disabled={disabled}
      />
      <button type="button">Save</button>
      <output aria-label="Recipients">{JSON.stringify(value)}</output>
    </>
  )
}

const input = () => page.getByRole('combobox', { name: 'Email recipients' })
const recipients = () => page.getByRole('status', { name: 'Recipients' })

beforeEach(async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
})

it('highlights the first match while typing and adds the highlighted member with Enter', async () => {
  await render(<Caller initial={[{ type: 'member', user_id: 'member-1' }]} />)
  await input().click()
  await userEvent.keyboard('member')
  const added = page.getByRole('option', { name: /Member One/ })
  await expect.element(added).toHaveAttribute('aria-disabled', 'true')
  await expect.element(added).toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(input()).toHaveValue('member')
  await userEvent.keyboard('{ArrowDown}')
  await expect
    .element(page.getByRole('option', { name: /Member Two/ }))
    .toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(input()).toHaveValue('')
  await expect.element(input()).toHaveFocus()
  await expect.element(recipients()).toHaveTextContent(
    JSON.stringify([
      { type: 'member', user_id: 'member-1' },
      { type: 'member', user_id: 'member-2' },
    ]),
  )
})

it('keeps typed text when it stops matching members and offers a valid address as an option', async () => {
  await render(<Caller />)
  await input().click()
  await userEvent.keyboard('m')
  await expect.element(page.getByRole('option', { name: /Member One/ })).toBeVisible()
  await userEvent.keyboard('x')
  await expect.element(page.getByRole('option', { name: /Member One/ })).not.toBeInTheDocument()
  await expect.element(input()).toHaveValue('mx')
  await userEvent.keyboard('@foo.com')
  await expect
    .element(page.getByRole('option', { name: /mx@foo\.com/ }))
    .toHaveAttribute('data-highlighted')
  await userEvent.keyboard('{Enter}')
  await expect.element(input()).toHaveValue('')
  await expect
    .element(recipients())
    .toHaveTextContent(JSON.stringify([{ type: 'external', email: 'mx@foo.com' }]))
})

it('commits a typed address when a click outside closes the suggestions', async () => {
  await render(<Caller />)
  await input().click()
  await userEvent.keyboard('member-2@example.com')
  await expect.element(page.getByRole('option', { name: /Member Two/ })).toBeVisible()
  await page.getByText('Email recipients', { exact: true }).click()
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect
    .element(recipients())
    .toHaveTextContent(JSON.stringify([{ type: 'member', user_id: 'member-2' }]))
})

it('closes suggestions with Escape, then clears every recipient with Escape', async () => {
  await render(
    <Caller
      initial={[
        { type: 'external', email: 'first@example.com' },
        { type: 'external', email: 'second@example.com' },
      ]}
    />,
  )
  await input().click()
  await userEvent.keyboard('member')
  await expect.element(page.getByRole('listbox')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  await expect.element(input()).toHaveValue('')
  expect(recipients().element().textContent).toContain('second@example.com')
  await userEvent.keyboard('{Escape}')
  await expect.element(recipients()).toHaveTextContent('[]')
  await expect.element(input()).toHaveFocus()
})

it('Tab leaves the open suggestions without adding the highlighted member', async () => {
  await render(<Caller />)
  await input().click()
  await userEvent.keyboard('member')
  await expect
    .element(page.getByRole('option', { name: /Member One/ }))
    .toHaveAttribute('data-highlighted')
  await userEvent.tab()
  await expect.element(page.getByRole('button', { name: 'Save' })).toHaveFocus()
  await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
  expect(recipients().element().textContent).toBe('[]')
})

it('commits addresses with comma and space and rejects duplicates and invalid text', async () => {
  await render(<Caller initial={[{ type: 'external', email: 'existing@example.com' }]} />)
  await input().click()
  await userEvent.keyboard('member-2@example.com,')
  await expect.element(input()).toHaveValue('')
  await userEvent.keyboard('new@example.com ')
  await expect.element(input()).toHaveValue('')
  await userEvent.keyboard('existing@example.com,')
  await expect.element(input()).toHaveValue('existing@example.com')
  await input().fill('bad-email')
  await userEvent.keyboard(',')
  await expect.element(input()).toHaveValue('bad-email')
  await userEvent.tab()
  await expect.element(input()).toHaveValue('')
  await expect.element(recipients()).toHaveTextContent(
    JSON.stringify([
      { type: 'external', email: 'existing@example.com' },
      { type: 'member', user_id: 'member-2' },
      { type: 'external', email: 'new@example.com' },
    ]),
  )
})

it.each(['', 'bad-email', 'existing@example.com', 'new@example.com'])(
  'Tab leaves "%s" and commits a valid address only once across keydown and blur',
  async (value) => {
    const initial: Recipient[] = [{ type: 'external', email: 'existing@example.com' }]
    await render(<Caller initial={initial} />)
    await input().fill(value)
    await userEvent.tab()
    await expect.element(page.getByRole('button', { name: 'Save' })).toHaveFocus()
    await expect
      .element(recipients())
      .toHaveTextContent(
        JSON.stringify(
          value === 'new@example.com' ? [...initial, { type: 'external', email: value }] : initial,
        ),
      )
  },
)

it('keeps typing focused and isolates native keys from workflow listeners', async () => {
  const onParentKeyDown = vi.fn()
  const onWindowKeyDown = vi.fn()
  document.body.addEventListener('keydown', onParentKeyDown)
  window.addEventListener('keydown', onWindowKeyDown)
  onTestFinished(() => {
    document.body.removeEventListener('keydown', onParentKeyDown)
    window.removeEventListener('keydown', onWindowKeyDown)
  })
  await render(<Caller />)
  await input().click()
  await userEvent.keyboard('a')
  await expect.element(input()).toHaveValue('a')
  await expect.element(input()).toHaveFocus()
  expect(onParentKeyDown).not.toHaveBeenCalled()
  expect(onWindowKeyDown).not.toHaveBeenCalled()
})

it('removes recipients from the chips with Backspace, Left Arrow and the remove button', async () => {
  await render(
    <Caller
      initial={[
        { type: 'external', email: 'first@example.com' },
        { type: 'external', email: 'second@example.com' },
        { type: 'member', user_id: 'missing-member' },
      ]}
    />,
  )
  await input().click()
  await userEvent.keyboard('{Backspace}')
  await expect.element(recipients()).not.toHaveTextContent('missing-member')
  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(page.getByText('second@example.com', { exact: true })).toBeVisible()
  await userEvent.keyboard('{Delete}')
  await expect
    .element(page.getByText('second@example.com', { exact: true }))
    .not.toBeInTheDocument()
  await page.getByRole('button', { name: /recipients\.remove/ }).click()
  await expect.element(recipients()).toHaveTextContent('[]')
})

it('hides the input and remove buttons while disabled', async () => {
  await render(<Caller initial={[{ type: 'external', email: 'first@example.com' }]} disabled />)
  await expect.element(page.getByText('first@example.com', { exact: true })).toBeVisible()
  await expect.element(page.getByRole('combobox')).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('button', { name: /recipients\.remove/ }))
    .not.toBeInTheDocument()
})

it('marks a removed member invalid and describes the selection on the input', async () => {
  await render(
    <Caller
      initial={[
        { type: 'external', email: 'guest@example.com' },
        { type: 'member', user_id: 'removed-member' },
      ]}
    />,
  )
  await expect
    .element(input())
    .toHaveAccessibleDescription('workflow.nodes.humanInputV2.recipients.selectionHint:{"count":2}')
  await userEvent.click(input())
  await userEvent.keyboard('{ArrowLeft}')
  expect(document.activeElement).toHaveAttribute('aria-invalid', 'true')
  await userEvent.keyboard('{ArrowLeft}')
  expect(document.activeElement).toMatchTextContent('guest@example.com')
  expect(document.activeElement).not.toHaveAttribute('aria-invalid')
})
