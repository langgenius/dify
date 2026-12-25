import { page, userEvent } from 'vite-plus/test/browser'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { pendingResponse, setupFakeApi } from '@/test/fake-api'
import {
  agentRegion,
  guideButton,
  guideDialog,
  members,
  search,
  setup,
  spacesPage,
} from './new-knowledge-list-test-env'

const fake = setupFakeApi(() => ({
  console: {
    knowledgeFs: {
      spaces: {
        get: () => spacesPage(),
        post: pendingResponse,
        byControlSpaceId: { documents: { post: pendingResponse } },
      },
      uploads: { post: pendingResponse },
    },
    workspaces: { current: { members: { get: () => ({ accounts: members }) } } },
    datasets: { knowledgeFsUpgradeJobs: { get: () => ({ data: [] }) } },
    tags: { get: () => [] },
  },
}))

const create = () => agentRegion().getByRole('link', { name: 'knowledgeCreate.createTitle' })
const play = () => page.getByRole('button', { name: 'common.operation.play' })
const pause = () => page.getByRole('button', { name: 'common.operation.pause' })
const chapters = [
  'create',
  'upload',
  'overview',
  'segments',
  'ask',
  'analyze',
  'answer',
  'source',
] as const
const chapter = (name: (typeof chapters)[number]) =>
  page.getByRole('button', { name: `knowledgeSpace.guide.${name}` })

describe('NewKnowledgeList empty workspace', () => {
  beforeEach(async () => {
    await page.viewport(1000, 760)
  })

  // spec: knowledge-spaces/member-allowed-to-create-in-an-empty-workspace
  it('plays the guide inline and lets a creator start immediately with one link', async () => {
    await emulateReducedMotion(false)
    const { router } = await setup({ knowledgeFsFeatures: { upload_enabled: false } })

    await expect.element(pause()).toBeVisible()
    await expect.element(chapter('create')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(page.getByText('knowledgeSpace.guide.createHint')).toBeVisible()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    await expect.element(search()).not.toBeInTheDocument()
    await expect.element(create()).toHaveAttribute('href', '/datasets/new/create')
    await expect.element(guideButton()).toBeVisible()
    expect(page.getByRole('link').all()).toHaveLength(1)
    expect(router.push).not.toHaveBeenCalled()

    await create().click()
    expect(router.push).toHaveBeenCalledExactlyOnceWith('/datasets/new/create')
  })

  // spec: knowledge-spaces/reopen-the-guide-from-the-agent-list
  it('opens the full guide next to Create without losing the inline chapter', async () => {
    await setup()
    await expect.element(page.getByText('knowledgeSpace.emptyTitle')).toBeVisible()
    await chapter('answer').click()
    await expect.element(chapter('answer')).toHaveAttribute('aria-pressed', 'true')

    await guideButton().click()
    await expect.element(guideDialog().getByText('knowledgeSpace.guide.createHint')).toBeVisible()
    await expect.element(guideDialog().getByRole('link')).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await expect.element(guideDialog()).not.toBeInTheDocument()
    await expect.element(guideButton()).toHaveFocus()
    await expect.element(chapter('answer')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
    await expect.element(create()).toHaveFocus()
  })

  // spec: knowledge-spaces/watch-the-guide-with-reduced-motion
  it('starts paused with reduced motion and allows seeking, playback and pausing', async () => {
    await setup()
    await expect.element(play()).toBeVisible()
    await expect.element(chapter('create')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(page.getByText('knowledgeSpace.guide.createHint')).toBeVisible()

    await chapter('analyze').click()
    await expect.element(chapter('analyze')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(chapter('create')).toHaveAttribute('aria-pressed', 'false')
    await expect.element(page.getByText('knowledgeSpace.guide.analyzeHint')).toBeVisible()
    await play().click()
    await pause().click()
    await expect.element(play()).toBeVisible()

    await chapter('create').click()
    await expect.element(chapter('create')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(chapter('analyze')).toHaveAttribute('aria-pressed', 'false')
    await expect.element(page.getByText('knowledgeSpace.guide.createHint')).toBeVisible()
  })

  // spec: knowledge-spaces/explore-the-guide-without-changing-the-workspace
  it('jumps to each part and pauses without creating or uploading anything', async () => {
    await page.viewport(390, 844)
    const { router } = await setup()

    // Seek backwards to exercise direct navigation, including a jump from the form to the source.
    for (const name of [...chapters].reverse()) {
      await play().click()
      await expect.element(pause()).toBeVisible()
      await chapter(name).click()
      await expect.element(chapter(name)).toHaveAttribute('aria-pressed', 'true')
      await expect.element(play()).toBeVisible()
      const hint =
        name === 'source'
          ? /^knowledgeSpace\.guide\.sourceHint/
          : `knowledgeSpace.guide.${name}Hint`
      await expect.element(page.getByText(hint)).toBeVisible()
    }

    expect(fake.console.knowledgeFs.spaces.post).not.toHaveBeenCalled()
    expect(fake.console.knowledgeFs.uploads.post).not.toHaveBeenCalled()
    expect(fake.console.knowledgeFs.spaces.byControlSpaceId.documents.post).not.toHaveBeenCalled()
    expect(router.push).not.toHaveBeenCalled()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  })

  // spec: knowledge-spaces/check-the-source-of-a-research-answer
  it('pauses at the selected source and lets the reader return directly to the answer', async () => {
    const { router } = await setup()
    await play().click()
    await expect.element(pause()).toBeVisible()
    await chapter('source').click()
    await expect.element(chapter('source')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(page.getByText(/^knowledgeSpace\.guide\.sourceHint/)).toBeVisible()
    await expect.element(play()).toBeVisible()

    await chapter('answer').click()
    await expect.element(chapter('answer')).toHaveAttribute('aria-pressed', 'true')
    await expect.element(chapter('source')).toHaveAttribute('aria-pressed', 'false')
    await expect.element(page.getByText('knowledgeSpace.guide.answerHint')).toBeVisible()
    await expect.element(play()).toBeVisible()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    expect(router.push).not.toHaveBeenCalled()
  })

  // spec: knowledge-spaces/read-only-member-in-an-empty-workspace
  it.each([
    ['external-connect only', ['dataset.external.connect']],
    ['read-only', []],
  ])(
    'lets %s members inspect the inline guide without offering creation',
    async (_, workspacePermissionKeys) => {
      await page.viewport(390, 844)
      const { router } = await setup({ workspacePermissionKeys })
      await expect.element(page.getByText('knowledgeSpace.readOnlyEmpty')).toBeVisible()
      await expect.element(create()).not.toBeInTheDocument()
      await expect.element(guideButton()).toBeVisible()

      await chapter('answer').click()
      await expect.element(page.getByText('knowledgeSpace.guide.answerHint')).toBeVisible()
      await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(create()).not.toBeInTheDocument()
      expect(router.push).not.toHaveBeenCalled()
    },
  )
})
