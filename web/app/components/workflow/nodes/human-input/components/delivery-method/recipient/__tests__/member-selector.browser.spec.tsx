import type { Recipient } from '../../../../types'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import MemberSelector from '../member-selector'
import { members } from './recipient-test-data'

const triggerName =
  'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.title workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.trigger'

function Caller({
  initial = [],
  onSelect,
}: {
  initial?: Recipient[]
  onSelect?: (id: string) => void
}) {
  const [value, setValue] = useState<Recipient[]>(initial)
  return (
    <div style={{ margin: 40, width: 400 }}>
      <MemberSelector
        value={value}
        email="owner@example.com"
        list={members}
        onSelect={(user_id) => {
          onSelect?.(user_id)
          setValue((previous) => [...previous, { type: 'member', user_id }])
        }}
      />
      <output aria-label="Recipients">{JSON.stringify(value)}</output>
    </div>
  )
}

beforeEach(async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
})

it('names the trigger with the section title and its visible text', async () => {
  await render(<Caller />)
  await expect.element(page.getByRole('combobox', { name: triggerName })).toBeVisible()
})

it('filters members by name or email and shows the empty state', async () => {
  await render(<Caller />)
  await page.getByRole('combobox', { name: triggerName }).click()
  const search = page.getByRole('combobox', { name: 'common.operation.search' })
  await expect.element(search).toHaveFocus()
  await search.fill('MEMBER-2@')
  await expect.element(page.getByRole('option', { name: /Member Two/ })).toBeVisible()
  await expect.element(page.getByRole('option', { name: /Member One/ })).not.toBeInTheDocument()
  await search.fill('one')
  await expect.element(page.getByRole('option', { name: /Member One/ })).toBeVisible()
  await expect.element(page.getByRole('option', { name: /Member Two/ })).not.toBeInTheDocument()
  await search.fill('missing')
  await expect.element(page.getByText('common.noData')).toBeVisible()
  await expect.element(page.getByRole('option')).not.toBeInTheDocument()
})

it('sizes the popup to the whole selector row', async () => {
  await render(<Caller />)
  const trigger = page.getByRole('combobox', { name: triggerName })
  await trigger.click()
  const popup = page.getByRole('dialog', {
    name: 'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.title',
  })
  await expect.element(popup).toBeVisible()
  const row = trigger.element().parentElement!.parentElement!
  const rowRect = row.getBoundingClientRect()
  const positionerRect = popup.element().parentElement!.getBoundingClientRect()
  expect(positionerRect.width).toBeCloseTo(rowRect.width, 0)
  expect(positionerRect.left).toBeCloseTo(rowRect.left, 0)
})

it('appends members from the keyboard without closing and cannot add the same member twice', async () => {
  const onSelect = vi.fn()
  await render(<Caller initial={[{ type: 'member', user_id: 'member-1' }]} onSelect={onSelect} />)
  await page.getByRole('combobox', { name: triggerName }).click()
  const added = page.getByRole('option', { name: /Member One/ })
  await expect.element(added).toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(
      added.getByText(
        'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.added',
      ),
    )
    .toBeVisible()
  await added.click({ force: true })
  expect(onSelect).not.toHaveBeenCalled()
  const search = page.getByRole('combobox', { name: 'common.operation.search' })
  await search.fill('member')
  const addHint = page
    .getByRole('option', { name: /Member Two/ })
    .getByText(
      'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.add',
    )
  await expect.element(addHint).not.toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  const memberTwo = page.getByRole('option', { name: /Member Two/ })
  await expect.element(search).toHaveAttribute('aria-activedescendant', memberTwo.element().id)
  await expect.element(addHint).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect
    .element(page.getByRole('status', { name: 'Recipients' }))
    .toHaveTextContent(
      '[{"type":"member","user_id":"member-1"},{"type":"member","user_id":"member-2"}]',
    )
  expect(onSelect).toHaveBeenCalledTimes(1)
  expect(onSelect).toHaveBeenCalledWith('member-2')
  await expect.element(memberTwo).toHaveAttribute('aria-disabled', 'true')
  await expect.element(search).toBeVisible()
})

it('closes with Escape and returns focus to the trigger', async () => {
  await render(<Caller />)
  const trigger = page.getByRole('combobox', { name: triggerName })
  await trigger.click()
  const search = page.getByRole('combobox', { name: 'common.operation.search' })
  await expect.element(search).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(search).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})
