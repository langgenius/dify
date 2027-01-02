import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  ResourceCard,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardGrid,
  ResourceCardHeader,
  ResourceCardLink,
  ResourceCardSkeleton,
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
          <ResourceCardDescription className="px-6" data-testid="description">
            Text
          </ResourceCardDescription>
        </ResourceCardLink>
      </ResourceCard>
    </ResourceCardGrid>,
  )
  const card = screen.getByRole('listitem', { name: 'Compact' }).element()
  expect(card.getBoundingClientRect().height).toBe(80)
  const header = getComputedStyle(screen.getByTestId('header').element())
  expect(header.paddingInlineStart).toBe('24px')
  expect(header.paddingBlockStart).toBe('14px')
  const description = getComputedStyle(screen.getByTestId('description').element())
  expect(description.paddingInlineStart).toBe('24px')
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
        <ResourceCardFooter data-testid="footer">
          <button type="button">References</button>
        </ResourceCardFooter>
      </ResourceCard>
    </ResourceCardGrid>,
  )
  const opacity = (testId: string) => getComputedStyle(screen.getByTestId(testId).element()).opacity
  screen.getByRole('link', { name: 'Disabled' }).element().focus()
  expect([opacity('tags'), opacity('footer')]).toEqual(['0.3', '0.3'])
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('button', { name: 'Tags' })).toHaveFocus()
  expect([opacity('tags'), opacity('footer')]).toEqual(['1', '0.3'])
  await userEvent.keyboard('{Tab}')
  await expect.element(screen.getByRole('button', { name: 'References' })).toHaveFocus()
  expect([opacity('tags'), opacity('footer')]).toEqual(['0.3', '1'])
})

it.each(['icon', 'avatar'] as const)(
  'sizes the %s skeleton like the loaded card',
  async (media) => {
    // Real layout proves the list does not shift when the cards replace their placeholders.
    const screen = await render(
      <ResourceCardGrid data-testid="grid">
        <ResourceCard media={media}>
          <ResourceCardLink href="#">
            <ResourceCardHeader>
              <ResourceCardTitle>Loaded</ResourceCardTitle>
            </ResourceCardHeader>
          </ResourceCardLink>
        </ResourceCard>
        <li className="contents">
          <ResourceCardSkeleton count={1} media={media} />
        </li>
      </ResourceCardGrid>,
    )
    const card = screen.getByRole('listitem', { name: 'Loaded' }).element()
    const skeleton = screen.getByTestId('grid').element().querySelector('li:last-child > div')!
    const measure = (root: Element, header: Element) => ({
      height: root.getBoundingClientRect().height,
      paddingTop: getComputedStyle(header).paddingTop,
      paddingInlineStart: getComputedStyle(header).paddingInlineStart,
    })
    expect(measure(skeleton, skeleton.firstElementChild!)).toEqual(
      measure(card, card.querySelector('a > div')!),
    )
    expect(getComputedStyle(skeleton.firstElementChild!).paddingTop).not.toBe('0px')
  },
)
