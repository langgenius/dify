import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { page, userEvent } from 'vite-plus/test/browser'
import { renderFeature } from '../../__tests__/feature-browser-test-env'
import ConversationOpener from '../index'

vi.unmock('react-i18next')

it('returns keyboard focus to the edit button in the open sheet after Escape', async () => {
  const onClose = vi.fn()
  await renderFeature(
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <SheetContent className="w-105">
        <SheetHeader>
          <SheetTitle>Features</SheetTitle>
          <SheetHeaderCloseButton aria-label="Close" />
        </SheetHeader>
        <SheetBody>
          <ConversationOpener />
        </SheetBody>
      </SheetContent>
    </Sheet>,
    { opening: { enabled: true, opening_statement: 'Hi there' } },
  )
  const sheet = page.getByRole('dialog', { name: 'Features' })
  const edit = sheet.getByRole('button', { name: 'Edit opener' })
  await expect.element(sheet).toBeVisible()
  ;(sheet.getByRole('switch').element() as HTMLElement).focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(edit).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  const editor = page.getByRole('dialog', { name: 'Conversation Opener' })
  await expect.element(editor).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(editor).not.toBeInTheDocument()
  await expect.element(edit).toHaveFocus()
  expect(onClose).not.toHaveBeenCalled()
})

it('keeps the opener summary visible after returning focus to a pointer-activated button', async () => {
  await renderFeature(
    <Sheet open>
      <SheetContent className="w-105">
        <SheetHeader>
          <SheetTitle>Features</SheetTitle>
          <SheetHeaderCloseButton aria-label="Close" />
        </SheetHeader>
        <SheetBody>
          <ConversationOpener />
        </SheetBody>
      </SheetContent>
    </Sheet>,
    { opening: { enabled: true, opening_statement: 'Hi there' } },
  )
  const sheet = page.getByRole('dialog', { name: 'Features' })
  const edit = sheet.getByRole('button', { name: 'Edit opener' })
  await sheet.getByText('Hi there').hover()
  await edit.click()
  const editor = page.getByRole('dialog', { name: 'Conversation Opener' })
  await expect.element(editor).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(editor).not.toBeInTheDocument()
  await sheet.getByRole('heading', { name: 'Features' }).hover()
  await expect.element(edit).toHaveFocus()
  await expect.element(sheet.getByText('Hi there')).toBeVisible()
})
