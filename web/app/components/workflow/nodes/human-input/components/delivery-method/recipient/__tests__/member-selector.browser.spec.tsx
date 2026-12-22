import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Recipient } from '../../../../types'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import MemberSelector from '../member-selector'
import { members } from './recipient-test-data'

const triggerKey =
  'workflowHumanInput.nodes.humanInput.deliveryMethod.emailConfigure.memberSelector.trigger'
const sectionHeading = 'Email recipients'

const testMembers: AccountWithRoleResponse[] = [
  { ...members[0]!, id: 'member-1', name: 'Owner', email: 'owner@example.com' },
  {
    ...members[1]!,
    id: 'member-2',
    name: 'Pending User',
    email: 'pending@example.com',
    status: 'pending',
  },
  {
    ...members[0]!,
    id: 'member-3',
    name: 'Jane Smith',
    email: 'jane@example.com',
  },
  {
    ...members[0]!,
    id: 'member-4',
    name: 'Jane Doe',
    email: 'other@example.com',
  },
]

beforeEach(async () => {
  await page.viewport(1280, 900)
  onTestFinished(guardUnexpectedFetch())
})

const emptyRecipients: Recipient[] = []

function SelectorCaller({
  initial = emptyRecipients,
  list = testMembers,
  withHeading = true,
  triggerWidthClass = 'w-21.5',
  onSelectSpy,
}: {
  initial?: Recipient[]
  list?: AccountWithRoleResponse[]
  withHeading?: boolean
  triggerWidthClass?: string
  onSelectSpy?: (userId: string) => void
}) {
  const [value, setValue] = useState<Recipient[]>(initial)
  return (
    <>
      {withHeading ? <div id="recipient-heading">{sectionHeading}</div> : null}
      <div className={triggerWidthClass}>
        <MemberSelector
          value={value}
          email="owner@example.com"
          list={list}
          labelId={withHeading ? 'recipient-heading' : undefined}
          onSelect={(user_id) => {
            onSelectSpy?.(user_id)
            setValue((previous) => [...previous, { type: 'member', user_id }])
          }}
        />
      </div>
      <output aria-label="Recipients">{JSON.stringify(value)}</output>
    </>
  )
}

describe('MemberSelector', () => {
  it('names the trigger from the section heading and button text when labelId is provided', async () => {
    await render(<SelectorCaller />)

    const trigger = page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` })
    const triggerText = page.getByText(triggerKey)
    await expect.element(trigger).toBeVisible()
    await expect
      .element(trigger)
      .toHaveAttribute('aria-labelledby', `recipient-heading ${triggerText.element().id}`)
  })

  it('falls back to the button text as the trigger name when labelId is omitted', async () => {
    await render(<SelectorCaller withHeading={false} />)

    const trigger = page.getByRole('combobox', { name: triggerKey })
    const triggerText = page.getByText(triggerKey)
    await expect.element(trigger).toBeVisible()
    await expect.element(trigger).toHaveAttribute('aria-labelledby', triggerText.element().id)
  })

  it('supports continuous append-only selection while keeping already-added members disabled', async () => {
    const onSelectSpy = vi.fn()
    await render(
      <SelectorCaller
        initial={[{ type: 'member', user_id: 'member-1' }]}
        onSelectSpy={onSelectSpy}
      />,
    )

    const trigger = page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` })
    await trigger.click()
    const listbox = page.getByRole('listbox', { name: sectionHeading })
    await expect.element(listbox).toBeVisible()

    const ownerOption = page.getByRole('option', { name: /Owner/ })
    await expect.element(ownerOption).toHaveAttribute('aria-selected', 'true')
    await expect.element(ownerOption).toHaveAttribute('aria-disabled', 'true')
    await expect.element(page.getByText('workspaceMembers.members.you')).toBeVisible()
    await expect.element(page.getByText('workspaceMembers.members.invited')).toBeVisible()

    // Already-added option is highlighted on open, disabled, and cannot be removed via Enter.
    await expect.element(ownerOption).toHaveAttribute('data-highlighted')
    await userEvent.keyboard('{Enter}')
    expect(onSelectSpy).not.toHaveBeenCalled()
    await expect.element(ownerOption).toHaveAttribute('aria-selected', 'true')

    // Add two members continuously while the popup stays open.
    const pendingOption = page.getByRole('option', { name: /Pending User/ })
    await expect.element(pendingOption).toHaveAttribute('aria-selected', 'false')
    await expect.element(pendingOption).not.toHaveAttribute('aria-disabled')
    await pendingOption.click()
    await expect.element(listbox).toBeVisible()
    await expect.element(pendingOption).toHaveAttribute('aria-selected', 'true')
    await expect.element(pendingOption).toHaveAttribute('aria-disabled', 'true')

    const janeOption = page.getByRole('option', { name: /Jane Smith/ })
    await janeOption.click()
    await expect.element(listbox).toBeVisible()
    await expect.element(janeOption).toHaveAttribute('aria-selected', 'true')
    await expect.element(janeOption).toHaveAttribute('aria-disabled', 'true')

    expect(onSelectSpy).toHaveBeenCalledTimes(2)
    expect(onSelectSpy).toHaveBeenNthCalledWith(1, 'member-2')
    expect(onSelectSpy).toHaveBeenNthCalledWith(2, 'member-3')
    await expect.element(page.getByRole('status', { name: 'Recipients' })).toHaveTextContent(
      JSON.stringify([
        { type: 'member', user_id: 'member-1' },
        { type: 'member', user_id: 'member-2' },
        { type: 'member', user_id: 'member-3' },
      ]),
    )
  })

  it.each([
    { by: 'name', query: 'sMITH', expected: /Jane Smith/, excluded: /Jane Doe/ },
    { by: 'email', query: 'JANE@', expected: /Jane Smith/, excluded: /Jane Doe/ },
  ])(
    'filters members case-insensitively by $by without false punctuation matches',
    async ({ query, expected, excluded }) => {
      await render(<SelectorCaller />)

      await page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` }).click()
      const searchbox = page.getByRole('searchbox', { name: 'common.operation.search' })
      await expect.element(searchbox).toHaveFocus()
      await searchbox.fill(query)

      await expect.element(page.getByRole('option', { name: expected })).toBeVisible()
      await expect.element(page.getByRole('option', { name: excluded })).not.toBeInTheDocument()
      expect(page.getByRole('option').elements()).toHaveLength(1)
    },
  )

  it('shows empty state when no member matches and clears the query via the clear control', async () => {
    await render(<SelectorCaller />)

    await page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` }).click()
    const searchbox = page.getByRole('searchbox', { name: 'common.operation.search' })
    await searchbox.fill('missing-member')

    await expect.element(page.getByText(/^common\.noData\u2060?$/)).toBeVisible()
    expect(page.getByRole('option').elements()).toHaveLength(0)

    // `SelectClear` is aria-hidden by design, so locate the clear button within the input group.
    const clearButton = searchbox.element().parentElement!.querySelector('button')!
    await userEvent.click(clearButton)

    await expect.element(searchbox).toHaveValue('')
    await expect.element(searchbox).toHaveFocus()
    await expect.element(page.getByRole('option', { name: /Jane Smith/ })).toBeVisible()
    expect(page.getByRole('option').elements()).toHaveLength(testMembers.length)
  })

  it('navigates filtered options with keyboard, appends with Enter, and closes with Escape', async () => {
    await render(<SelectorCaller initial={[{ type: 'member', user_id: 'member-1' }]} />)

    const trigger = page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` })
    await expect.element(trigger).toBeVisible()
    ;(trigger.element() as HTMLElement).focus()

    await userEvent.keyboard(' ')
    const searchbox = page.getByRole('searchbox', { name: 'common.operation.search' })
    await expect.element(searchbox).toHaveFocus()

    await userEvent.keyboard('jane@')
    const janeOption = page.getByRole('option', { name: /Jane Smith/ })
    await expect.element(janeOption).toBeVisible()
    await expect.element(page.getByRole('option', { name: /Owner/ })).not.toBeInTheDocument()

    await userEvent.keyboard('{ArrowDown}')
    await expect.element(janeOption).toHaveAttribute('data-highlighted')

    await userEvent.keyboard('{Enter}')
    await expect.element(searchbox).toHaveValue('')
    await expect.element(searchbox).toHaveFocus()
    await expect.element(page.getByRole('listbox', { name: sectionHeading })).toBeVisible()
    await expect.element(page.getByRole('status', { name: 'Recipients' })).toHaveTextContent(
      JSON.stringify([
        { type: 'member', user_id: 'member-1' },
        { type: 'member', user_id: 'member-3' },
      ]),
    )

    await userEvent.keyboard('{Escape}')
    await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('follows the anchor width when the anchor is wide and stays readable for a narrow trigger', async () => {
    const { rerender } = await render(<SelectorCaller triggerWidthClass="w-105" />)

    const trigger = page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` })
    await trigger.click()
    const popup = page.getByRole('dialog', { name: sectionHeading })
    await expect.element(popup).toBeVisible()
    await expect.element(popup).not.toHaveAttribute('data-starting-style')
    expect(popup.element().getBoundingClientRect().width).toBeGreaterThanOrEqual(
      trigger.element().getBoundingClientRect().width - 1,
    )

    await userEvent.keyboard('{Escape}')
    await expect.element(popup).not.toBeInTheDocument()

    await rerender(<SelectorCaller triggerWidthClass="w-21.5" />)
    await trigger.click()
    await expect.element(popup).toBeVisible()
    await expect.element(popup).not.toHaveAttribute('data-starting-style')
    expect(popup.element().getBoundingClientRect().width).toBeGreaterThanOrEqual(319)
  })

  it('closes only the select popup on Escape inside a parent dialog', async () => {
    const onDialogOpenChange = vi.fn()
    await render(
      <Dialog defaultOpen onOpenChange={onDialogOpenChange}>
        <DialogTrigger>Open modal</DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Email settings</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <SelectorCaller />
          </DialogBody>
        </DialogContent>
      </Dialog>,
    )

    const parentDialog = page.getByRole('dialog', { name: 'Email settings' })
    await expect.element(parentDialog).toBeVisible()

    const trigger = page.getByRole('combobox', { name: `${sectionHeading} ${triggerKey}` })
    await trigger.click()
    await expect.element(page.getByRole('listbox', { name: sectionHeading })).toBeVisible()

    await userEvent.keyboard('{Escape}')

    await expect.element(page.getByRole('listbox')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
    await expect.element(parentDialog).toBeVisible()
    expect(onDialogOpenChange).not.toHaveBeenCalled()
  })
})
