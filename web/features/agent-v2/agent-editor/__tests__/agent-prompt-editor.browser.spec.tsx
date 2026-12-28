import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { AgentPromptEditor } from '../configuration/prompt-editor'
import { createAgentPromptEnvironment } from './agent-prompt-editor-test-env'

const menuName = /agentDetail\.configure\.prompt\.insert\.label/

it('replaces the slash at the native caret and keeps subsequent typing before the remaining prompt', async () => {
  // The owner must preserve a native selection through its pointer-driven menu and Lexical token replacement.
  const { wrap, store, queryClient } = createAgentPromptEnvironment()
  const screen = await render(wrap(<AgentPromptEditor />))
  const editor = screen.getByRole('textbox')
  await editor.fill('Review / now')
  await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}')
  const menu = screen.getByRole('dialog', { name: menuName })
  await expect.element(menu).toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(menu.getByRole('button', { name: 'Playwright' })).toBeVisible()
  await menu.getByRole('button', { name: 'Playwright' }).click()
  await expect.element(menu).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  await expect
    .poll(() => store.get(agentComposerPromptAtom))
    .toBe('Review [§skill:playwright:Playwright§] now')
  await userEvent.keyboard('next ')
  await expect
    .poll(() => store.get(agentComposerPromptAtom))
    .toBe('Review [§skill:playwright:Playwright§] next now')
  queryClient.clear()
})

it('navigates categories and submenus purely by keyboard, inserts with Enter, and returns focus from toolbar open', async () => {
  await page.viewport(800, 600)
  const { wrap, store, queryClient } = createAgentPromptEnvironment()
  const screen = await render(wrap(<AgentPromptEditor />))
  const editor = screen.getByRole('textbox')

  await editor.click()
  await userEvent.keyboard('Run /')
  const menu = screen.getByRole('dialog', { name: menuName })
  await expect.element(menu).toBeVisible()
  await expect.element(editor).toHaveAttribute('aria-controls', menu.element().id)

  // ArrowDown -> Skills -> ArrowRight -> Skills submenu -> ArrowLeft back to main -> re-enter -> insert Library Skill.
  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(menu.getByRole('button', { name: 'Library Skill' })).toBeVisible()

  await userEvent.keyboard('{ArrowLeft}')
  await expect
    .element(menu.getByRole('button', { name: /agentDetail\.configure\.skills\.label/ }))
    .toBeVisible()

  await userEvent.keyboard('{ArrowRight}')
  await expect.element(menu.getByRole('button', { name: 'Library Skill' })).toBeVisible()
  await userEvent.keyboard('{ArrowDown}')
  await userEvent.keyboard('{Enter}')

  await expect.element(menu).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  await expect
    .poll(() => store.get(agentComposerPromptAtom))
    .toBe('Run [§skill:library-skill:Library Skill§] ')

  // Toolbar `/` button focuses the first menu item and returns focus to the editor on Escape.
  const insertButton = screen.getByRole('button', { name: menuName })
  await insertButton.click()
  await expect.element(menu).toBeVisible()
  const skillsButton = menu.getByRole('button', { name: /agentDetail\.configure\.skills\.label/ })
  await expect.element(skillsButton).toHaveFocus()

  await userEvent.keyboard('{Escape}')
  await expect.element(menu).not.toBeInTheDocument()
  await expect.element(editor).toHaveFocus()
  queryClient.clear()
})

it('portals outside overflow-hidden clipping and flips above the caret near the viewport bottom', async () => {
  await page.viewport(640, 480)
  const { wrap, queryClient } = createAgentPromptEnvironment()
  const screen = await render(
    wrap(
      <div
        data-testid="clipped-panel"
        style={{
          position: 'fixed',
          left: 16,
          right: 16,
          bottom: 12,
          height: 150,
          overflow: 'hidden',
        }}
      >
        <AgentPromptEditor />
      </div>,
    ),
  )

  const editor = screen.getByRole('textbox')
  await editor.click()
  await userEvent.keyboard('{Enter}{Enter}{Enter}/')

  const menu = screen.getByRole('dialog', { name: menuName })
  await expect.element(menu).toBeVisible()
  const panelRect = page.getByTestId('clipped-panel').element().getBoundingClientRect()
  const menuRect = menu.element().getBoundingClientRect()

  // Portaled menu escapes the overflow-hidden panel and flips above the bottom-line caret.
  expect(menuRect.top).toBeLessThan(panelRect.top)
  expect(menuRect.top).toBeGreaterThanOrEqual(0)
  expect(menuRect.bottom).toBeLessThanOrEqual(window.innerHeight)
  queryClient.clear()
})

it('toggles toolbar slash menu without duplicating slashes and lets outside clicks and Tab take focus cleanly', async () => {
  await page.viewport(800, 600)
  const { wrap, store, queryClient } = createAgentPromptEnvironment()
  const screen = await render(
    wrap(
      <div>
        <AgentPromptEditor />
        <input aria-label="Outside note" />
      </div>,
    ),
  )

  const editor = screen.getByRole('textbox', { name: /agentDetail\.configure/ })
  const insertButton = screen.getByRole('button', { name: menuName })
  const outsideInput = screen.getByRole('textbox', { name: 'Outside note' })
  const menu = screen.getByRole('dialog', { name: menuName })

  const longLine = 'Line 1\nReview the deployment checklist thoroughly before running '
  await editor.fill(longLine)
  await insertButton.click()
  await expect.element(menu).toBeVisible()
  await expect.poll(() => store.get(agentComposerPromptAtom)).toBe(`${longLine}/`)

  // Clicking the toolbar button while open toggles it closed without inserting a second slash.
  await insertButton.click()
  await expect.element(menu).not.toBeInTheDocument()
  await expect.poll(() => store.get(agentComposerPromptAtom)).toBe(`${longLine}/`)

  // Typing `/` in the editor then clicking the toolbar button also toggles closed without `//`.
  await editor.click()
  await userEvent.keyboard(' /')
  await expect.element(menu).toBeVisible()
  await insertButton.click()
  await expect.element(menu).not.toBeInTheDocument()
  await expect.poll(() => store.get(agentComposerPromptAtom)).toBe(`${longLine}/ /`)

  // Clicking an outside input while the slash menu is open dismisses the menu and keeps focus on the input.
  await editor.click()
  await userEvent.keyboard(' /')
  await expect.element(menu).toBeVisible()
  await outsideInput.click()
  await expect.element(menu).not.toBeInTheDocument()
  await expect.element(outsideInput).toHaveFocus()

  // Pressing Tab from a toolbar-focused slash menu dismisses without trapping focus.
  await insertButton.click()
  await expect.element(menu).toBeVisible()
  await userEvent.keyboard('{Tab}')
  await expect.element(menu).not.toBeInTheDocument()
  await expect.element(insertButton).toHaveFocus()
  queryClient.clear()
})
