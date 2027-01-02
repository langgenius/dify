import type { TagResponse } from '@dify/contracts/api/console/tags/types.gen'
import type { SkillDetailResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { useMemo, useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createSkillDraftMutationCoordinator } from '../mutations'
import { SkillTagsEditor } from '../tags-editor'

const SKILL_ID = '11111111-1111-4111-8111-111111111111'

const createDetail = (tags: string[] = [], updatedAt = 100): SkillDetailResponse => ({
  id: SKILL_ID,
  name: 'customer-triage',
  display_name: 'Customer Triage',
  icon: '📄',
  description: 'Classify customer tickets.',
  tags,
  visibility: 'workspace',
  created_at: 10,
  updated_at: updatedAt,
})

let serverDetail = createDetail()
let serverSkillTags = [
  { tag: 'Search', count: 2 },
  { tag: 'Productivity', count: 1 },
]
let serverWorkspaceTags: TagResponse[] = [
  {
    id: '22222222-2222-4222-8222-222222222222',
    name: 'Search',
    type: 'skill',
    binding_count: '2',
  },
]

const fake = setupFakeApi(() => ({
  console: {
    tags: {
      get: () => serverWorkspaceTags,
    },
    workspaces: {
      current: {
        skills: {
          tags: {
            get: () => ({ data: serverSkillTags }),
          },
          bySkillId: {
            get: () => serverDetail,
            patch: ({ body }) => {
              serverDetail = {
                ...serverDetail,
                tags: body.tags ?? serverDetail.tags,
                updated_at: serverDetail.updated_at + 1,
              }
              return serverDetail
            },
          },
        },
      },
    },
  },
}))

beforeEach(() => {
  serverDetail = createDetail()
  serverSkillTags = [
    { tag: 'Search', count: 2 },
    { tag: 'Productivity', count: 1 },
  ]
  serverWorkspaceTags = [
    {
      id: '22222222-2222-4222-8222-222222222222',
      name: 'Search',
      type: 'skill',
      binding_count: '2',
    },
  ]
})

afterEach(() => {
  toast.dismiss()
})

function EditorHarness({
  initialDetail,
  readonly = false,
}: {
  initialDetail: SkillDetailResponse
  readonly?: boolean
}) {
  const [detail, setDetail] = useState(initialDetail)
  const coordinator = useMemo(() => {
    const next = createSkillDraftMutationCoordinator(SKILL_ID, setDetail)
    next.updateLatestDetail(initialDetail)
    return next
  }, [initialDetail])

  return (
    <SkillTagsEditor
      detail={detail}
      draftMutationCoordinator={coordinator}
      readonly={readonly}
      skillId={SKILL_ID}
    />
  )
}

async function renderEditor({
  tags = [],
  readonly = false,
  permissions = ['dataset.tag.manage'],
}: {
  tags?: string[]
  readonly?: boolean
  permissions?: string[]
} = {}) {
  serverDetail = createDetail(tags)
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: permissions,
  })
  return render(
    <Wrapper>
      <section aria-label="Skill tags">
        <EditorHarness initialDetail={serverDetail} readonly={readonly} />
      </section>
      <AppToaster />
    </Wrapper>,
  )
}

const tagsRegion = () => page.getByRole('region', { name: 'Skill tags' })
const addTagTrigger = () =>
  page.getByRole('combobox', { name: 'skill.skillManagement.detail.addTag' })
const searchInput = () => page.getByRole('searchbox', { name: 'common.tag.selectorPlaceholder' })

it('toggles existing workspace tags and saves once in a batch when the popup closes', async () => {
  await renderEditor({ tags: ['Search'] })

  await addTagTrigger().click()
  const searchOption = page.getByRole('option', { name: 'Search' })
  const productivityOption = page.getByRole('option', { name: 'Productivity' })
  await expect.element(searchOption).toHaveAttribute('aria-selected', 'true')
  await expect.element(productivityOption).toHaveAttribute('aria-selected', 'false')

  await productivityOption.click()
  await expect.element(productivityOption).toHaveAttribute('aria-selected', 'true')
  expect(fake.console.workspaces.current.skills.bySkillId.patch).not.toHaveBeenCalled()

  await userEvent.keyboard('{Escape}')
  await expect.element(searchInput()).not.toBeInTheDocument()
  await expect.element(tagsRegion().getByText('Productivity')).toBeVisible()
  await expect
    .poll(() => fake.console.workspaces.current.skills.bySkillId.patch.mock.calls)
    .toEqual([
      [
        {
          params: { skill_id: SKILL_ID },
          body: { expected_updated_at: 100, tags: ['Search', 'Productivity'] },
        },
      ],
    ])
  await expect.element(page.getByText('skill.skillManagement.detail.addTagSuccess')).toBeVisible()
})

it('creates a new tag from the filter input and persists it on close', async () => {
  await renderEditor()

  await addTagTrigger().click()
  await expect.element(searchInput()).toHaveFocus()
  await searchInput().fill('search')
  await expect.element(page.getByRole('option', { name: 'Search' })).toBeVisible()
  await expect
    .element(page.getByRole('option', { name: /common\.tag\.create/ }))
    .not.toBeInTheDocument()

  await searchInput().fill('Automation')
  await page.getByRole('option', { name: "common.tag.create 'Automation'" }).click()

  await expect.element(searchInput()).toHaveValue('')
  await expect
    .element(page.getByRole('option', { name: 'Automation' }))
    .toHaveAttribute('aria-selected', 'true')
  expect(fake.console.workspaces.current.skills.bySkillId.patch).not.toHaveBeenCalled()

  await userEvent.keyboard('{Escape}')
  await expect.element(searchInput()).not.toBeInTheDocument()
  await expect.element(tagsRegion().getByText('Automation')).toBeVisible()
  await expect
    .poll(() => fake.console.workspaces.current.skills.bySkillId.patch.mock.calls)
    .toEqual([
      [
        {
          params: { skill_id: SKILL_ID },
          body: { expected_updated_at: 100, tags: ['Automation'] },
        },
      ],
    ])
})

it('removes a tag badge directly without opening the select popup', async () => {
  await renderEditor({ tags: ['Search', 'Productivity'] })

  await page.getByText('Search').hover()
  await page
    .getByRole('button', { name: 'skill.skillManagement.detail.removeTag:{"tag":"Search"}' })
    .click()

  await expect
    .poll(() => fake.console.workspaces.current.skills.bySkillId.patch.mock.calls)
    .toEqual([
      [
        {
          params: { skill_id: SKILL_ID },
          body: { expected_updated_at: 100, tags: ['Productivity'] },
        },
      ],
    ])
  await expect.element(page.getByText('Search')).not.toBeInTheDocument()
  await expect.element(page.getByText('Productivity')).toBeVisible()
})

it('opens the Manage tags dialog and closes the select popup', async () => {
  await renderEditor()

  await addTagTrigger().click()
  await expect.element(searchInput()).toHaveFocus()
  await page.getByRole('button', { name: 'common.tag.manageTags' }).click()

  await expect.element(searchInput()).not.toBeInTheDocument()
  const dialog = page.getByRole('dialog', { name: 'common.tag.manageTags' })
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog.getByRole('textbox', { name: 'common.tag.addNew' })).toBeVisible()
})

it('renders readonly state without editing controls', async () => {
  await renderEditor({ tags: [], readonly: true })

  await expect.element(page.getByText('common.tag.noTag')).toBeVisible()
  await expect.element(addTagTrigger()).not.toBeInTheDocument()
})
