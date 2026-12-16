import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { resetAutoAvatarGeneratorCache } from '@/app/components/base/auto-avatar/runtime'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { autoAvatarLibraryRoutes, browserEmojiCatalogRoutes } from '@/test/auto-avatar'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createTestNavigation } from '@/test/next-navigation'
import { CreateAgentDialog } from '../create-agent-dialog'

const uploadedFileId = '00000000-0000-4000-8000-00000000a1a2'

const fake = setupFakeApi(() => ({
  routes: [...autoAvatarLibraryRoutes(), ...browserEmojiCatalogRoutes()],
  console: {
    files: {
      upload: {
        post: ({ body }) => ({
          id: uploadedFileId,
          name: body.file instanceof File ? body.file.name : 'agent-avatar.png',
          size: body.file.size,
        }),
      },
    },
    agent: {
      post: ({ body }) =>
        createAgentFixture({
          id: '00000000-0000-4000-8000-00000000a001',
          name: body.name,
          description: body.description ?? '',
          role: body.role ?? '',
          icon_type: body.icon_type ?? 'emoji',
          icon: body.icon ?? '🧸',
          icon_background: body.icon_background ?? null,
        }),
    },
  },
}))

async function renderDialog() {
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  const navigation = createTestNavigation({ url: '/agents' })
  const { NavigationProvider } = navigation

  function Owner() {
    const [open, setOpen] = useState(true)
    return (
      <>
        <CreateAgentDialog open={open} onOpenChange={setOpen} />
        <AppToaster />
      </>
    )
  }

  await render(
    <NavigationProvider>
      <Wrapper>
        <Owner />
      </Wrapper>
    </NavigationProvider>,
  )
  return { navigation }
}

const dialog = () => page.getByRole('dialog', { name: 'agentRoster.roster.createDialog.title' })
const nameInput = () =>
  dialog().getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
const roleInput = () =>
  dialog().getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ })
const descInput = () =>
  dialog().getByPlaceholder('agentRoster.roster.createForm.descriptionPlaceholder')
const createButton = () => dialog().getByRole('button', { name: 'common.operation.create' })

beforeEach(async () => {
  await page.viewport(1280, 900)
  resetAutoAvatarGeneratorCache()
})

afterEach(() => {
  toast.dismiss()
  vi.useRealTimers()
})

describe('CreateAgentDialog auto-avatar integration', () => {
  it('generates a live avatar preview from name/role/description, shuffles variants, and uploads PNG on create', async () => {
    const { navigation } = await renderDialog()

    await nameInput().fill('Code Reviewer')
    await roleInput().fill('Security Auditor')
    await descInput().fill('Reviews pull requests for bugs and security issues')

    const avatarTrigger = dialog().getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    await expect
      .poll(() => avatarTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    const initialSrc = avatarTrigger.element().querySelector('img')!.getAttribute('src')!
    // Typing and previewing must not upload orphan files before submit.
    expect(fake.console.files.upload.post).not.toHaveBeenCalled()

    await dialog().getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }).click()
    await expect
      .poll(() => {
        const src = avatarTrigger.element().querySelector('img')?.getAttribute('src') ?? ''
        return src.startsWith('data:image/png;base64,') && src !== initialSrc ? src : ''
      })
      .toMatch(/^data:image\/png;base64,/)

    await createButton().click()

    await expect.element(dialog()).not.toBeInTheDocument()
    expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
      '/agents/00000000-0000-4000-8000-00000000a001/configure',
    )

    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    const uploadedFile = fake.console.files.upload.post.mock.lastCall![0].body.file
    expect(uploadedFile.type).toBe('image/png')
    expect(uploadedFile.size).toBeGreaterThan(0)

    expect(fake.console.agent.post).toHaveBeenCalledExactlyOnceWith({
      body: {
        name: 'Code Reviewer',
        role: 'Security Auditor',
        description: 'Reviews pull requests for bugs and security issues',
        icon_type: 'image',
        icon: uploadedFileId,
        icon_background: undefined,
      },
    })
  })

  it('locks manual icon selection from IconPicker across subsequent debounced text edits', async () => {
    await renderDialog()

    await nameInput().fill('Research Agent')
    const avatarTrigger = dialog().getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    await expect
      .poll(() => avatarTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    await avatarTrigger.click()
    const picker = page.getByRole('dialog', { name: 'app.iconPicker.title' })
    await picker.getByPlaceholder('app.iconPicker.search').fill('robot')
    await picker.getByRole('gridcell', { name: /robot/i }).click()
    await picker.getByRole('radio', { name: 'app.iconPicker.color.green' }).click()
    await picker.getByRole('button', { name: 'app.iconPicker.ok' }).click()
    await expect.element(picker).not.toBeInTheDocument()

    // Editing text and letting the 250ms debounce window elapse must not overwrite the manual emoji.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await descInput().fill('Updated description after manual pick')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }
    await expect.element(avatarTrigger).toHaveTextContent('🤖')
    expect(avatarTrigger.element().querySelector('img')).toBeNull()

    // Submitting keeps the manual emoji without uploading a PNG.
    await createButton().click()
    await expect.element(dialog()).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).not.toHaveBeenCalled()
    expect(fake.console.agent.post).toHaveBeenCalledExactlyOnceWith({
      body: {
        name: 'Research Agent',
        role: '',
        description: 'Updated description after manual pick',
        icon_type: 'emoji',
        icon: '🤖',
        icon_background: '#F3FEE7',
      },
    })
  })

  it('switches back from manual emoji to auto-generated avatar and uploads a PNG on submit', async () => {
    await renderDialog()

    const avatarTrigger = dialog().getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    await avatarTrigger.click()
    const picker = page.getByRole('dialog', { name: 'app.iconPicker.title' })
    await picker.getByRole('radio', { name: 'app.iconPicker.color.green' }).click()
    await picker.getByRole('button', { name: 'app.iconPicker.ok' }).click()
    await expect.element(picker).not.toBeInTheDocument()

    await nameInput().fill('Support Helper')
    await dialog().getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => avatarTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    await createButton().click()
    await expect.element(dialog()).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    expect(fake.console.agent.post).toHaveBeenCalledExactlyOnceWith({
      body: {
        name: 'Support Helper',
        role: '',
        description: '',
        icon_type: 'image',
        icon: uploadedFileId,
        icon_background: undefined,
      },
    })
  })

  it('shows an error toast on PNG upload failure and recovers cleanly on retry', async () => {
    fake.console.files.upload.post.mockRejectedValueOnce(
      apiError({ status: 500, message: 'Avatar upload failed' }),
    )
    const { navigation } = await renderDialog()

    await nameInput().fill('Retry Agent')
    const avatarTrigger = dialog().getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    await expect
      .poll(() => avatarTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    await createButton().click()
    await expect
      .element(
        page.getByText('common.imageUploader.uploadFromComputerUploadError', { exact: true }),
      )
      .toBeVisible()
    expect(fake.console.agent.post).not.toHaveBeenCalled()
    await expect.element(createButton()).not.toHaveAttribute('aria-disabled', 'true')

    await createButton().click()
    await expect.element(dialog()).not.toBeInTheDocument()
    expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
      '/agents/00000000-0000-4000-8000-00000000a001/configure',
    )
    expect(fake.console.files.upload.post).toHaveBeenCalledTimes(2)
    expect(fake.console.agent.post).toHaveBeenCalledOnce()
  })
})
