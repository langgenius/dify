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
const createAction = () =>
  guideDialog('research').getByRole('button', { name: 'knowledgeCreate.createTitle' })

async function reachResearch() {
  await expect.element(agentRegion().getByText('knowledgeSpace.emptyTitle')).toBeVisible()
  await guideButton().click()
  for (const step of ['organize', 'add'] as const) {
    const dialog = guideDialog(step)
    await expect.element(dialog).toBeVisible()
    await expect
      .element(dialog.getByRole('button', { name: 'knowledgeCreate.createTitle' }))
      .not.toBeInTheDocument()
    await dialog.getByRole('button', { name: 'agentRoster.external.guide.next' }).click()
  }
  await expect.element(guideDialog('research')).toBeVisible()
}

describe('NewKnowledgeList empty workspace', () => {
  beforeEach(async () => {
    await page.viewport(1000, 760)
  })

  // spec: knowledge-spaces/member-allowed-to-create-in-an-empty-workspace
  it('offers the guide beside Create without starting a demo or blocking direct creation', async () => {
    await emulateReducedMotion(false)
    const { router } = await setup({ knowledgeFsFeatures: { upload_enabled: false } })

    await expect.element(agentRegion().getByText('knowledgeSpace.emptyTitle')).toBeVisible()
    await expect.element(agentRegion().getByText('knowledgeSpace.emptyDescription')).toBeVisible()
    await expect.element(search()).not.toBeInTheDocument()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    await expect
      .element(agentRegion().getByRole('button', { name: /^common\.operation\.(play|pause)$/ }))
      .not.toBeInTheDocument()
    await expect.element(create()).toHaveAttribute('href', '/datasets/new/create')
    await expect.element(guideButton()).toBeVisible()
    expect(page.getByRole('link').all()).toHaveLength(1)
    expect(router.push).not.toHaveBeenCalled()

    await create().click()
    expect(router.push).toHaveBeenCalledExactlyOnceWith('/datasets/new/create')
  })

  // spec: knowledge-spaces/reopen-the-guide-from-the-agent-list
  it('returns focus after dismissal and starts a new guide at the first step', async () => {
    await setup()
    await reachResearch()
    await guideDialog('research').getByRole('button', { name: 'common.operation.close' }).click()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    await expect.element(guideButton()).toHaveFocus()
    await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
    await expect.element(create()).toHaveFocus()

    await guideButton().click()
    await expect.element(guideDialog()).toBeVisible()
    await guideDialog().getByRole('button', { name: 'common.operation.skip' }).click()
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    await expect.element(guideButton()).toHaveFocus()
  })

  // spec: knowledge-spaces/check-the-source-of-a-research-answer
  // spec: knowledge-spaces/explore-the-guide-without-changing-the-workspace
  it('only navigates on the final Create action and never submits the example', async () => {
    const { router } = await setup()
    await reachResearch()
    await expect.element(createAction()).toBeVisible()
    expect(router.push).not.toHaveBeenCalled()

    await createAction().click()
    expect(router.push).toHaveBeenCalledExactlyOnceWith('/datasets/new/create')
    expect(fake.console.knowledgeFs.spaces.post).not.toHaveBeenCalled()
    expect(fake.console.knowledgeFs.uploads.post).not.toHaveBeenCalled()
    expect(fake.console.knowledgeFs.spaces.byControlSpaceId.documents.post).not.toHaveBeenCalled()
  })

  // spec: knowledge-spaces/read-only-member-in-an-empty-workspace
  it.each([
    ['external-connect only', ['dataset.external.connect']],
    ['read-only', []],
  ])(
    'lets %s members finish the guide without offering creation',
    async (_, workspacePermissionKeys) => {
      await page.viewport(390, 844)
      const { router } = await setup({ workspacePermissionKeys })
      await expect.element(page.getByText('knowledgeSpace.readOnlyEmpty')).toBeVisible()
      await expect.element(create()).not.toBeInTheDocument()

      await reachResearch()
      await expect.element(createAction()).not.toBeInTheDocument()
      await expect.element(guideDialog('research').getByRole('link')).not.toBeInTheDocument()
      await guideDialog('research')
        .getByRole('button', { name: 'agentRoster.external.guide.gotIt' })
        .click()
      await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
      await expect.element(guideButton()).toHaveFocus()
      await expect.element(create()).not.toBeInTheDocument()
      expect(router.push).not.toHaveBeenCalled()
    },
  )
})
