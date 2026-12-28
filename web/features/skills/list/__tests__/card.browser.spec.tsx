import type { SkillResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { ResourceCardGrid } from '@/app/components/base/resource-card'
import { renderWithTags } from '@/test/tag-management'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { SkillCard } from '../card'

const skill: SkillResponse = {
  id: 'skill-1',
  name: 'release-writer',
  display_name: 'Release writer',
  description: 'Writes release notes.',
  icon: '',
  tags: ['support'],
  reference_count: 2,
  visibility: 'workspace',
  created_at: 1_700_000_000,
  updated_at: 1_700_000_000,
}

beforeEach(() => {
  onTestFinished(guardUnexpectedFetch())
})

it('tabs from the Skill link to its actions and tags, and opens the Skill from the footer', async () => {
  // Real layout proves the link covers the footer, which renders outside of it.
  await renderWithTags(
    <ResourceCardGrid className="w-80">
      <SkillCard canDelete canEdit skill={skill} onDelete={vi.fn()} onOpenTagManagement={vi.fn()} />
    </ResourceCardGrid>,
    [{ id: 'support-id', name: 'support', type: 'skill' }],
  )
  const card = page.getByRole('listitem', { name: 'Release writer' })
  const link = card.getByRole('link', { name: 'Release writer' })
  link.element().focus()
  await expect.element(link).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect
    .element(card.getByRole('button', { name: /skill\.skillManagement\.moreActions/ }))
    .toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect
    .element(card.getByRole('combobox', { name: 'support: Release writer' }))
    .toHaveFocus()

  const footer = card.getByText(/skill\.skillManagement\.editedAt/).element()
  const { height, left, top, width } = footer.getBoundingClientRect()
  const target = document.elementFromPoint(left + width / 2, top + height / 2)
  expect(link.element().contains(target)).toBe(true)
})
