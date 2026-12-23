import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  ResourceCard,
  ResourceCardFooter,
  ResourceCardGrid,
  ResourceCardHeader,
  ResourceCardLink,
  ResourceCardTags,
  ResourceCardTitle,
} from '..'

it('scrolls the whole card into view when its link receives keyboard focus', async () => {
  // Real scrolling proves the link is as tall as the card, so its focus outline is not cut off.
  const screen = await render(
    <div className="h-60 overflow-y-auto" data-testid="scroller">
      <ResourceCardGrid>
        {['First', 'Second'].map((name) => (
          <ResourceCard key={name}>
            <ResourceCardLink href="#">
              <ResourceCardTitle>{name}</ResourceCardTitle>
            </ResourceCardLink>
            <ResourceCardFooter>Footer</ResourceCardFooter>
          </ResourceCard>
        ))}
      </ResourceCardGrid>
    </div>,
  )
  const viewport = screen.getByTestId('scroller').element().getBoundingClientRect()
  const second = screen.getByRole('listitem', { name: 'Second' }).element()
  expect(second.getBoundingClientRect().bottom).toBeGreaterThan(viewport.bottom)

  screen.getByRole('link', { name: 'First' }).element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('link', { name: 'Second' })).toHaveFocus()
  expect(second.getBoundingClientRect().bottom - viewport.bottom).toBeLessThanOrEqual(1)
})

it('lets a card replace the preset size that comes with its media', async () => {
  // Real styles prove a caller's classes win, so a new layout does not need a new prop.
  const screen = await render(
    <ResourceCardGrid>
      <ResourceCard media="avatar" className="h-20">
        <ResourceCardLink href="#">
          <ResourceCardHeader className="ps-6" data-testid="header">
            <ResourceCardTitle>Compact</ResourceCardTitle>
          </ResourceCardHeader>
        </ResourceCardLink>
      </ResourceCard>
    </ResourceCardGrid>,
  )
  const card = screen.getByRole('listitem', { name: 'Compact' }).element()
  expect(card.getBoundingClientRect().height).toBe(80)
  const header = getComputedStyle(screen.getByTestId('header').element())
  expect(header.paddingInlineStart).toBe('24px')
  expect(header.paddingBlockStart).toBe('14px')
})

it('shows controls on a dimmed card at full strength while they have keyboard focus', async () => {
  // Real styles prove the parent's opacity does not wash out the control's focus outline.
  const screen = await render(
    <ResourceCardGrid>
      <ResourceCard dimmed>
        <ResourceCardLink href="#">
          <ResourceCardTitle>Disabled</ResourceCardTitle>
        </ResourceCardLink>
        <ResourceCardTags data-testid="tags">
          <button type="button">Tags</button>
        </ResourceCardTags>
      </ResourceCard>
    </ResourceCardGrid>,
  )
  const tags = screen.getByTestId('tags').element()
  expect(getComputedStyle(tags).opacity).toBe('0.3')
  screen.getByRole('link', { name: 'Disabled' }).element().focus()
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('button', { name: 'Tags' })).toHaveFocus()
  expect(getComputedStyle(tags).opacity).toBe('1')
})
