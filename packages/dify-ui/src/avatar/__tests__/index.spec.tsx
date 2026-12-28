import { describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Avatar, AvatarFallback, AvatarGroup, AvatarGroupCount, AvatarImage } from '..'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { IconButton } from '../../icon-button'
import { Menu, MenuContent, MenuLinkItem, MenuTrigger } from '../../menu'

const avatarDataUrl = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=='

it('shares the group size through wrappers and keeps explicit avatar sizes', async () => {
  const screen = await render(
    <AvatarGroup size="sm">
      <button type="button" aria-label="Open Alice">
        <Avatar aria-hidden="true">
          <AvatarFallback>A</AvatarFallback>
        </Avatar>
      </button>
      <Avatar size="xs" role="img" aria-label="Bob">
        <AvatarFallback>B</AvatarFallback>
      </Avatar>
      <AvatarGroupCount role="img" aria-label="2 more people">
        +2
      </AvatarGroupCount>
    </AvatarGroup>,
  )

  const button = screen.getByRole('button', { name: 'Open Alice' }).element()
  const fallback = screen.getByText('A').element()
  const avatar = fallback.parentElement!
  // The separator border sits inside the avatar's size, so the fallback fills what is left.
  expect(avatar.getBoundingClientRect().width).toBe(24)
  expect(fallback.getBoundingClientRect().width).toBe(22)
  expect(getComputedStyle(avatar).borderWidth).toBe('1px')
  expect(getComputedStyle(avatar).boxShadow).toBe('none')
  expect(getComputedStyle(button).borderWidth).toBe('0px')
  expect(screen.getByRole('img', { name: 'Bob' }).element().getBoundingClientRect().width).toBe(20)
  expect(
    screen.getByRole('img', { name: '2 more people' }).element().getBoundingClientRect().width,
  ).toBe(24)
})

it.each(['ltr', 'rtl'])('lays out and stacks items from the inline start in %s', async (dir) => {
  const alice = (
    <button key="alice" type="button" aria-label="Open Alice">
      <Avatar aria-hidden="true">
        <AvatarFallback>A</AvatarFallback>
      </Avatar>
    </button>
  )
  const bob = (
    <Avatar key="bob" role="img" aria-label="Bob">
      <AvatarFallback>B</AvatarFallback>
    </Avatar>
  )
  const count = (
    <AvatarGroupCount key="count" data-testid="count">
      +2
    </AvatarGroupCount>
  )
  const screen = await render(<AvatarGroup dir={dir}>{[alice, bob, count]}</AvatarGroup>)
  const aliceButton = screen.getByRole('button', { name: 'Open Alice' }).element()
  const bobAvatar = screen.getByRole('img', { name: 'Bob' }).element()
  const overflowCount = screen.getByTestId('count').element()

  function expectOverlapWinner(front: Element, back: Element) {
    const frontRect = front.getBoundingClientRect()
    const backRect = back.getBoundingClientRect()
    expect(Math.sign(backRect.left - frontRect.left)).toBe(dir === 'ltr' ? 1 : -1)
    const left = Math.max(frontRect.left, backRect.left)
    const right = Math.min(frontRect.right, backRect.right)
    expect(right - left).toBeCloseTo(4)
    const hit = document.elementFromPoint((left + right) / 2, frontRect.top + frontRect.height / 2)
    expect(front.contains(hit)).toBe(true)
  }

  expectOverlapWinner(aliceButton, bobAvatar)
  expectOverlapWinner(bobAvatar, overflowCount)

  await screen.rerender(<AvatarGroup dir={dir}>{[bob, alice, count]}</AvatarGroup>)

  expectOverlapWinner(bobAvatar, aliceButton)
  expectOverlapWinner(aliceButton, overflowCount)
})

it('keeps a failed mounted image from covering the fallback and displays its replacement', async () => {
  const screen = await render(
    <Avatar role="img" aria-label="Alice">
      <AvatarFallback>A</AvatarFallback>
      <AvatarImage keepMounted src="data:image/png;base64,broken" alt="" />
    </Avatar>,
  )

  await expect.element(screen.getByText('A')).toBeVisible()
  const image = screen.container.querySelector('img')!
  await vi.waitFor(() => {
    expect(image).not.toBeVisible()
    expect(image.getBoundingClientRect().width).toBeGreaterThan(0)
  })
  await expect.element(screen.getByRole('img', { name: 'Alice' })).toBeVisible()

  await screen.rerender(
    <Avatar role="img" aria-label="Alice">
      <AvatarFallback>A</AvatarFallback>
      <AvatarImage keepMounted src={avatarDataUrl} alt="" />
    </Avatar>,
  )

  await vi.waitFor(() => expect(image).toBeVisible())
  await expect.element(screen.getByText('A')).not.toBeInTheDocument()
  await expect.element(screen.getByRole('img', { name: 'Alice' })).toBeVisible()
})

it('composes AvatarGroup inside a Menu trigger and restores focus on Escape', async () => {
  const collaborators = [
    { name: 'Emma', initial: 'E', color: 'bg-components-icon-bg-blue-solid', href: '#emma' },
    { name: 'Sam', initial: 'S', color: 'bg-components-icon-bg-orange-dark-solid', href: '#sam' },
    { name: 'Robin', initial: 'R', color: 'bg-components-icon-bg-teal-solid', href: '#robin' },
    { name: 'Alex', initial: 'A', color: 'bg-components-icon-bg-midnight-solid', href: '#alex' },
  ]

  const screen = await render(
    <Menu>
      <MenuTrigger
        render={
          <IconButton aria-label="ES+2: View 4 collaborators" variant="secondary">
            <span aria-hidden="true" className="inline-flex items-center gap-px">
              <AvatarGroup size="sm">
                {collaborators.slice(0, 2).map((person) => (
                  <Avatar key={person.name}>
                    <AvatarFallback className={person.color}>{person.initial}</AvatarFallback>
                  </Avatar>
                ))}
                <AvatarGroupCount>+{collaborators.length - 2}</AvatarGroupCount>
              </AvatarGroup>
            </span>
          </IconButton>
        }
      />
      <MenuContent>
        {collaborators.map((person) => (
          <MenuLinkItem key={person.name} href={person.href}>
            <Avatar size="sm" aria-hidden="true">
              <AvatarFallback className={person.color}>{person.initial}</AvatarFallback>
            </Avatar>
            {person.name}
          </MenuLinkItem>
        ))}
      </MenuContent>
    </Menu>,
  )

  const trigger = screen.getByRole('button', { name: 'ES+2: View 4 collaborators' })
  ;(trigger.element() as HTMLElement).focus()
  await userEvent.keyboard('{Enter}')

  const firstCollaborator = page.getByRole('menuitem', { name: 'Emma' })
  await expect.element(firstCollaborator).toBeVisible()
  await expect.element(firstCollaborator).toHaveFocus()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'true')

  await userEvent.keyboard('{Escape}')
  await expect.element(firstCollaborator).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
})

describe('accessibility', () => {
  it('has no axe violations across standalone, fallback, decorative, and grouped avatars in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-3">
          <Avatar size="xl" role="img" aria-label="Alex Doe">
            <AvatarFallback>A</AvatarFallback>
            <AvatarImage src={avatarDataUrl} alt="" />
          </Avatar>
          <Avatar size="md" role="img" aria-label="Emma">
            <AvatarFallback>E</AvatarFallback>
          </Avatar>
          <div className="flex items-center gap-2">
            <Avatar size="sm" aria-hidden="true">
              <AvatarFallback>S</AvatarFallback>
            </Avatar>
            <span>Sam</span>
          </div>
        </div>

        <AvatarGroup size="sm">
          <Avatar role="img" aria-label="Alex Doe">
            <AvatarFallback>A</AvatarFallback>
            <AvatarImage src={avatarDataUrl} alt="" />
          </Avatar>
          <Avatar role="img" aria-label="Emma">
            <AvatarFallback className="bg-components-icon-bg-blue-solid">E</AvatarFallback>
          </Avatar>
          <AvatarGroupCount role="img" aria-label="2 more people">
            +2
          </AvatarGroupCount>
        </AvatarGroup>
      </div>
    ))
  })
})
