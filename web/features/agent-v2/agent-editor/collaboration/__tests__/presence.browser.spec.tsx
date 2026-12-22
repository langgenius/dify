import type { AgentPresence } from '../client'
import type { useAgentCollaboration } from '../use-agent-collaboration'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import PromptEditor from '@/app/components/base/prompt-editor'
import { AgentCollaborationContext } from '../context'
import { AgentCollaborationSection, AgentCollaborators } from '../presence'
import { AgentPromptPresence } from '../prompt-presence'

const alice: AgentPresence = {
  session_id: 'alice-tab',
  user_id: 'alice',
  name: 'Alice',
  avatar_url: null,
  section: 'skills',
  cursor: null,
}
const bob: AgentPresence = {
  session_id: 'bob-tab',
  user_id: 'bob',
  name: 'Bob',
  avatar_url: null,
  section: 'prompt',
  cursor: { anchor: 3, focus: 3 },
}
const me = { ...alice, session_id: 'my-tab', user_id: 'me', name: 'Me' }
const otherAlice = { ...alice, session_id: 'alice-tab-2' }
const setPresence = vi.fn()
const applyPrompt = vi.fn()

function collaboration(
  users: AgentPresence[],
  prompt = 'A😀BC',
): ReturnType<typeof useAgentCollaboration> {
  return {
    users,
    currentUserId: me.user_id,
    config: { prompt: { system_prompt: prompt } },
    pending: false,
    status: 'ready',
    enabled: true,
    flush: async () => undefined,
    reconnect: () => undefined,
    setPresence,
    applyPrompt,
  }
}

beforeEach(() => {
  setPresence.mockReset()
  applyPrompt.mockReset()
})

function EditorPresence({ users }: { users: AgentPresence[] }) {
  return (
    <AgentCollaborationContext value={collaboration(users)}>
      <section aria-label="Online">
        <AgentCollaborators />
      </section>
      <section aria-label="Skills">
        <AgentCollaborationSection section="skills">
          <AgentCollaborators section="skills" />
          <input aria-label="Skill name" />
        </AgentCollaborationSection>
      </section>
    </AgentCollaborationContext>
  )
}

// spec: agent-v2-authoring/one-account-edits-in-two-tabs
it('counts tabs in the header but shows only other accounts once per section', async () => {
  const myOtherTab = { ...me, session_id: 'my-other-tab' }
  const screen = await render(<EditorPresence users={[me, myOtherTab]} />)
  const online = page.getByRole('region', { name: 'Online' })
  const skills = page.getByRole('region', { name: 'Skills' })
  expect(online.getByRole('img', { name: 'Me' }).all()).toHaveLength(2)
  expect(skills.getByRole('img').all()).toHaveLength(0)

  await screen.rerender(<EditorPresence users={[me, alice, otherAlice]} />)
  expect(online.getByRole('img', { name: 'Alice' }).all()).toHaveLength(2)
  expect(skills.getByRole('img').all()).toHaveLength(1)
  await expect.element(skills.getByRole('img', { name: 'Alice' })).toBeVisible()

  await screen.rerender(<EditorPresence users={[me, otherAlice]} />)
  expect(online.getByRole('img', { name: 'Alice' }).all()).toHaveLength(1)
  await expect.element(skills.getByRole('img', { name: 'Alice' })).toBeVisible()
})

// spec: agent-v2-authoring/a-collaborator-has-an-uploaded-profile-picture
it('shows the other account’s picture throughout the editor and falls back to its initial', async () => {
  const editor = { ...alice, avatar_url: '/logo/logo.svg' }
  const screen = await render(
    <EditorPresence users={[me, editor, bob, { ...bob, session_id: 'bob-tab-2' }]} />,
  )
  const online = page.getByRole('region', { name: 'Online' })
  const skills = page.getByRole('region', { name: 'Skills' })
  for (const group of [online, skills]) {
    const picture = group.getByRole('img', { name: 'Alice' }).getByAltText('')
    await expect.element(picture).toBeVisible()
    await expect.element(picture).toHaveAttribute('src', editor.avatar_url)
  }
  await online.getByRole('button').click()
  await expect
    .element(page.getByRole('dialog').getByAltText(''))
    .toHaveAttribute('src', editor.avatar_url)

  await screen.rerender(<EditorPresence users={[alice]} />)
  await expect.element(skills.getByRole('img', { name: 'Alice' })).toHaveTextContent('A')
})

// spec: agent-v2-authoring/more-than-three-tabs-share-an-avatar-group
it('counts all online tabs and only distinct other accounts in the section overflow', async () => {
  const carol = { ...alice, session_id: 'carol-tab', user_id: 'carol', name: 'Carol' }
  const dana = { ...alice, session_id: 'dana-tab', user_id: 'dana', name: 'Dana' }
  const eve = { ...alice, session_id: 'eve-tab', user_id: 'eve', name: 'Eve' }
  const screen = await render(
    <EditorPresence users={[me, alice, bob, otherAlice, carol, dana, eve]} />,
  )
  const online = page.getByRole('region', { name: 'Online' })
  const skills = page.getByRole('region', { name: 'Skills' })
  expect(online.getByRole('img').all()).toHaveLength(2)
  expect(skills.getByRole('img').all()).toHaveLength(2)
  await expect.element(online.getByRole('button').getByText('+5', { exact: true })).toBeVisible()
  await expect.element(skills.getByRole('button').getByText('+2', { exact: true })).toBeVisible()

  const list = page.getByRole('dialog')
  await online.getByRole('button').click()
  await expect.element(list.getByText('Bob')).toBeVisible()
  expect(list.getByRole('listitem').all()).toHaveLength(7)
  expect(list.getByText('Alice').all()).toHaveLength(2)
  await userEvent.keyboard('{Escape}')
  await expect.element(list).not.toBeInTheDocument()

  await skills.getByRole('button').click()
  await expect.element(list.getByText('Dana')).toBeVisible()
  expect(list.getByRole('listitem').all()).toHaveLength(4)
  expect(list.getByText('Alice').all()).toHaveLength(1)
  await expect.element(list.getByText('Me')).not.toBeInTheDocument()
  await expect.element(list.getByText('Bob')).not.toBeInTheDocument()
  expect(setPresence).not.toHaveBeenCalled()

  await screen.rerender(<EditorPresence users={[me, alice, otherAlice, carol, dana]} />)
  await expect.element(list).not.toBeInTheDocument()
  await expect.element(online.getByRole('button').getByText('+3', { exact: true })).toBeVisible()
  expect(skills.getByRole('img').all()).toHaveLength(3)
  await expect.element(skills.getByRole('button')).not.toBeInTheDocument()
})

// Real browser focus chooses a region; disconnected sessions disappear from both scopes.
it('shows online and region avatars and clears them when collaborators disconnect', async () => {
  const screen = await render(<EditorPresence users={[alice, bob]} />)
  await expect
    .element(page.getByRole('region', { name: 'Online' }).getByRole('img', { name: 'Alice' }))
    .toBeVisible()
  await expect
    .element(page.getByRole('region', { name: 'Online' }).getByRole('img', { name: 'Bob' }))
    .toBeVisible()
  await expect
    .element(page.getByRole('region', { name: 'Skills' }).getByRole('img', { name: 'Alice' }))
    .toBeVisible()
  await expect
    .element(page.getByRole('region', { name: 'Skills' }).getByRole('img', { name: 'Bob' }))
    .not.toBeInTheDocument()
  await page.getByRole('textbox', { name: 'Skill name' }).click()
  expect(setPresence).toHaveBeenLastCalledWith('skills')
  await screen.rerender(<EditorPresence users={[]} />)
  await expect.element(page.getByRole('img', { name: 'Alice' })).not.toBeInTheDocument()
  await expect.element(page.getByRole('img', { name: 'Bob' })).not.toBeInTheDocument()
})

function PromptPresence({ users, text = 'A😀BC' }: { users: AgentPresence[]; text?: string }) {
  return (
    <AgentCollaborationContext value={collaboration(users, text)}>
      <AgentCollaborationSection section="prompt">
        <div className="m-8 w-96 p-4">
          <PromptEditor
            aria-label="Prompt"
            value={text}
            rosterReferenceBlock={{ show: true }}
            disableSlashPicker
            disableBracePicker
          >
            <AgentPromptPresence />
          </PromptEditor>
        </div>
      </AgentCollaborationSection>
    </AgentCollaborationContext>
  )
}

it('reports the Prompt caret without clearing it on repeated clicks and clears it on exit', async () => {
  await render(
    <>
      <PromptPresence users={[]} />
      <button type="button">Preview</button>
    </>,
  )
  const prompt = page.getByRole('textbox', { name: 'Prompt' })
  await prompt.click()
  await expect.poll(() => setPresence.mock.lastCall?.[1]).toEqual({ anchor: 4, focus: 4 })
  await prompt.click()
  for (const call of setPresence.mock.calls)
    expect(call).toEqual(['prompt', { anchor: 4, focus: 4 }])
  await page.getByRole('button', { name: 'Preview' }).click()
  expect(setPresence).toHaveBeenLastCalledWith(null)
})

// Chromium owns Lexical input, selection offsets and the actual remote caret geometry.
it('renders a remote Prompt caret and sends Unicode positions and the real previous input', async () => {
  const myOtherTab = {
    ...me,
    session_id: 'my-other-tab',
    section: 'prompt',
    cursor: { anchor: 1, focus: 1 },
  }
  await render(<PromptPresence users={[myOtherTab, bob]} />)
  const prompt = page.getByRole('textbox', { name: 'Prompt' })
  const caret = page.getByRole('img', { name: 'Bob' })
  await expect.element(caret).toBeVisible()
  await expect.element(page.getByRole('img', { name: 'Me' })).not.toBeInTheDocument()
  const promptRect = prompt.element().getBoundingClientRect()
  const caretRect = caret.element().getBoundingClientRect()
  expect(caretRect.left).toBeGreaterThan(promptRect.left)
  expect(caretRect.right).toBeLessThan(promptRect.right)
  await prompt.click()
  await userEvent.keyboard('{End}')
  await expect.poll(() => setPresence.mock.lastCall?.[1]?.focus).toBe(4)
  await userEvent.keyboard('!')
  await expect.element(prompt).toHaveTextContent('A😀BC!')
  expect(applyPrompt).toHaveBeenLastCalledWith('A😀BC', 'A😀BC!')
})

// spec: agent-v2-authoring/another-tab-selects-prompt-text
it('matches the native multiline selection in both directions without moving the local selection', async () => {
  const text = 'A😀BC\nDEF'
  const screen = await render(<PromptPresence users={[]} text={text} />)
  const prompt = page.getByRole('textbox', { name: 'Prompt' })
  await userEvent.tab()
  await expect.element(prompt).toHaveFocus()
  await userEvent.keyboard('{Home}{ArrowRight}{Shift>}{ArrowRight>6/}{/Shift}')
  await expect.poll(() => setPresence.mock.lastCall?.[1]).toEqual({ anchor: 1, focus: 7 })
  const selection = document.getSelection()!
  const range = selection.getRangeAt(0).cloneRange()
  expect(range.toString()).toBe('😀BCDE')
  await userEvent.keyboard('{ArrowRight}{Shift>}{ArrowRight}{/Shift}')
  expect(selection.toString()).toBe('F')

  const localTab = { ...me, section: 'prompt', cursor: { anchor: 7, focus: 8 } }
  const otherTab = { ...localTab, session_id: 'my-other-tab', cursor: { anchor: 0, focus: 3 } }
  const caret = page.getByRole('img', { name: 'Bob' })
  const highlights = page.getByTestId('agent-prompt-selection')
  for (const cursor of [
    { anchor: 1, focus: 7 },
    { anchor: 7, focus: 1 },
  ]) {
    await screen.rerender(
      <PromptPresence users={[localTab, otherTab, { ...bob, cursor }]} text={text} />,
    )
    await expect.element(caret).toBeVisible()
    expect(page.getByRole('img', { name: 'Me' }).all()).toHaveLength(0)
    const lines = Array.from(range.getClientRects()).filter((rect) => rect.width > 0)
    expect(lines).toHaveLength(2)
    expect(highlights.all()).toHaveLength(2)
    for (const [index, line] of lines.entries()) {
      const highlight = highlights.nth(index).element()
      const rect = highlight.getBoundingClientRect()
      expect(rect.left).toBeCloseTo(line.left, 0)
      expect(rect.right).toBeCloseTo(line.right, 0)
      expect(rect.top).toBeCloseTo(line.top, 0)
      expect(getComputedStyle(highlight).backgroundColor).toBe(
        getComputedStyle(caret.element()).borderColor,
      )
    }
    const focus = caret.element().getBoundingClientRect()
    expect(focus.left).toBeCloseTo(cursor.focus === 1 ? lines[0]!.left : lines[1]!.right, 0)
    expect(selection.toString()).toBe('F')
    await expect.element(prompt).toHaveFocus()
  }
  expect(applyPrompt).not.toHaveBeenCalled()
})

it('highlights an inline reference through the end of the displayed chip', async () => {
  const token = '[§skill:playwright:Playwright§]'
  const text = `Use ${token} now`
  const cursor = { anchor: 4, focus: 4 + token.length }
  await render(<PromptPresence users={[{ ...bob, cursor }]} text={text} />)
  const label = page.getByText('Playwright', { exact: true })
  await expect.element(label).toBeVisible()
  const highlight = page.getByTestId('agent-prompt-selection')
  await expect.element(highlight).toBeVisible()
  const labelRect = label.element().getBoundingClientRect()
  const selection = highlight.element().getBoundingClientRect()
  expect(selection.left).toBeLessThan(labelRect.left)
  expect(selection.right).toBeGreaterThan(labelRect.right)
  const caret = page.getByRole('img', { name: 'Bob' })
  expect(caret.element().getBoundingClientRect().left).toBeCloseTo(selection.right, 0)
})

// spec: agent-v2-authoring/a-collaborator-clears-a-prompt-selection
it('clears only the affected highlight on collapse, leaving the Prompt or disconnecting', async () => {
  const selectingBob = { ...bob, cursor: { anchor: 1, focus: 3 } }
  const selectingAlice = { ...alice, section: 'prompt', cursor: { anchor: 0, focus: 1 } }
  const screen = await render(<PromptPresence users={[selectingAlice, selectingBob]} />)
  const highlights = page.getByTestId('agent-prompt-selection')
  const bobCaret = page.getByRole('img', { name: 'Bob' })
  const aliceCaret = page.getByRole('img', { name: 'Alice' })
  await expect.element(bobCaret).toBeVisible()
  expect(highlights.all()).toHaveLength(2)
  await screen.rerender(<PromptPresence users={[selectingAlice, bob]} />)
  await expect.element(bobCaret).toBeVisible()
  expect(highlights.all()).toHaveLength(1)
  await screen.rerender(<PromptPresence users={[alice, selectingBob]} />)
  await expect.element(aliceCaret).not.toBeInTheDocument()
  await expect.element(bobCaret).toBeVisible()
  expect(highlights.all()).toHaveLength(1)
  await screen.rerender(<PromptPresence users={[alice]} />)
  await expect.element(bobCaret).not.toBeInTheDocument()
  await expect.element(highlights).not.toBeInTheDocument()
})
