import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { resetAutoAvatarGeneratorCache } from '@/app/components/base/auto-avatar/runtime'
import { autoAvatarLibraryRoutes, browserEmojiCatalogRoutes } from '@/test/auto-avatar'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createTestNavigation } from '@/test/next-navigation'
import { basePath } from '@/utils/var'
import { CreateAgentDialog } from '../create-agent-dialog'

// boundary: pin the build-time policy flag to true to verify image-icon upload disablement in Chromium.
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  DISABLE_UPLOAD_IMAGE_AS_ICON: true,
}))

const agentFacesModelBase = `${basePath.replace(/\/$/, '')}/agent-faces/model5`

const fake = setupFakeApi(() => ({
  routes: [...autoAvatarLibraryRoutes(), ...browserEmojiCatalogRoutes()],
  console: {
    files: {
      upload: {
        post: ({ body }) => ({
          id: '00000000-0000-4000-8000-00000000a1a9',
          name: body.file instanceof File ? body.file.name : 'agent-avatar.png',
          size: body.file.size,
        }),
      },
    },
    agent: {
      post: ({ body }) =>
        createAgentFixture({
          id: '00000000-0000-4000-8000-00000000a009',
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

beforeEach(async () => {
  await page.viewport(1280, 900)
  resetAutoAvatarGeneratorCache()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('CreateAgentDialog with DISABLE_UPLOAD_IMAGE_AS_ICON enabled', () => {
  it('hides AutoAvatarButton, skips /agent-faces/* requests, and submits default emoji without uploading', async () => {
    const { wrapper: Wrapper } = createConsoleQueryWrapper()
    const { NavigationProvider } = createTestNavigation({ url: '/agents' })

    function Owner() {
      const [open, setOpen] = useState(true)
      return <CreateAgentDialog open={open} onOpenChange={setOpen} />
    }

    await render(
      <NavigationProvider>
        <Wrapper>
          <Owner />
        </Wrapper>
      </NavigationProvider>,
    )

    const dialog = page.getByRole('dialog', { name: 'agentRoster.roster.createDialog.title' })
    await expect
      .element(dialog.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }))
      .not.toBeInTheDocument()
    await expect
      .element(dialog.getByRole('button', { name: 'app.iconPicker.generateAvatar' }))
      .not.toBeInTheDocument()

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await dialog
        .getByRole('textbox', { name: 'agentRoster.roster.createForm.nameLabel' })
        .fill('Policy Agent')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }

    const avatarTrigger = dialog.getByRole('button', {
      name: 'agentRoster.roster.createForm.changeIcon',
    })
    await expect.element(avatarTrigger).toHaveTextContent('🧸')
    expect(avatarTrigger.element().querySelector('img')).toBeNull()
    expect(
      fake.route('GET', 'origin', `${agentFacesModelBase}/library.json`),
    ).not.toHaveBeenCalled()

    await dialog.getByRole('button', { name: 'common.operation.create' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    expect(fake.console.files.upload.post).not.toHaveBeenCalled()
    expect(fake.console.agent.post).toHaveBeenCalledExactlyOnceWith({
      body: {
        name: 'Policy Agent',
        role: '',
        description: '',
        icon_type: 'emoji',
        icon: '🧸',
        icon_background: '#F5F3FF',
      },
    })
  })
})
