import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  ResourceCard,
  ResourceCardFooter,
  ResourceCardGrid,
  ResourceCardLink,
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
