import type { TestNavigation } from '@/test/next-navigation'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { setAnalyticsConsent } from '@/app/components/base/analytics-consent/consent-store'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { autoAvatarLibraryRoutes, browserEmojiCatalogRoutes } from '@/test/auto-avatar'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import CreateAppModal from '../index'

const mocks = vi.hoisted(() => ({
  track: vi.fn(),
  flush: vi.fn(),
}))
// boundary: replace the external analytics client; attribution, event construction and awaiting remain real.
vi.mock('@/app/components/base/amplitude/init', () => ({
  getAmplitudeClient: () => ({ track: mocks.track, flush: mocks.flush }),
}))
// The emoji picker loads static emojibase data from the app origin, outside the API.
let navigation: TestNavigation
const uploadedAvatarId = '00000000-0000-4000-8000-00000000b1b2'
const fake = setupFakeApi(() => ({
  routes: [...autoAvatarLibraryRoutes(), ...browserEmojiCatalogRoutes()],
  console: {
    features: { get: () => createFeaturesFixture() },
    files: {
      upload: {
        post: ({ body }) => ({
          id: uploadedAvatarId,
          name: body.file instanceof File ? body.file.name : 'app-icon.png',
          size: body.file.size,
        }),
      },
    },
    apps: {
      post: () =>
        createAppDetailFixture({
          id: 'created-app',
          mode: 'advanced-chat',
          maintainer: 'user-1',
        }),
    },
  },
}))

async function renderModal({ quota = { size: 0, limit: 1 }, open: initialOpen = true } = {}) {
  fake.console.features.get.mockReturnValue(createFeaturesFixture({ apps: quota }))
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { apps: quota },
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management'],
  })
  function Owner({ forcedOpen }: { forcedOpen?: boolean }) {
    const [open, setOpen] = useState(initialOpen)
    const [templates, setTemplates] = useState(false)
    return (
      <>
        <button onClick={() => setOpen(true)}>Open create app</button>
        {templates && <h1>App templates</h1>}
        <CreateAppModal
          open={forcedOpen ?? open}
          onOpenChange={setOpen}
          onCreateFromTemplate={() => {
            setOpen(false)
            setTemplates(true)
          }}
          defaultAppMode="advanced-chat"
        />
        <AppToaster />
      </>
    )
  }
  navigation = createTestNavigation({ url: '/apps' })
  const { NavigationProvider } = navigation
  const ui = (forcedOpen?: boolean) => (
    <NavigationProvider>
      <Wrapper>
        <NuqsTestingAdapter>
          <Owner forcedOpen={forcedOpen} />
        </NuqsTestingAdapter>
      </Wrapper>
    </NavigationProvider>
  )
  const view = await render(ui())
  return { ...view, setOpen: (value: boolean) => view.rerender(ui(value)) }
}
const nameInput = () => page.getByRole('textbox', { name: 'app.newApp.name' })
const createButton = () => page.getByRole('button', { name: /app\.newApp\.Create/ })
const dialog = () => page.getByRole('dialog', { name: 'app.newApp.startFromBlank' })
const mod = navigator.platform.includes('Mac') ? 'Meta' : 'Control'
const submitShortcut = () => userEvent.keyboard(`{${mod}>}{Enter}{/${mod}}`)

beforeEach(async () => {
  await page.viewport(1440, 1000)
  mocks.track.mockReset().mockReturnValue({ promise: Promise.resolve() })
  mocks.flush.mockReset().mockReturnValue({ promise: Promise.resolve() })
  setAnalyticsConsent('granted')
  sessionStorage.clear()
})
afterEach(() => {
  toast.dismiss()
  setAnalyticsConsent('unknown')
  vi.restoreAllMocks()
})

it('labels the name and description independently and focuses the description from its label', async () => {
  await renderModal()
  await expect.element(page.getByRole('group', { name: 'app.newApp.captionName' })).toBeVisible()
  await expect.element(nameInput()).toBeVisible()
  await page.getByText('app.newApp.captionDescription', { exact: true }).click()
  await expect
    .element(page.getByRole('textbox', { name: 'app.newApp.captionDescription' }))
    .toHaveFocus()
})

it('creates the named app and keeps submission busy until navigation replaces the dialog', async () => {
  await renderModal()
  await nameInput().fill('My App')
  await createButton().click()
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/created-app/workflow']])
  expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
  expect(fake.console.apps.post).toHaveBeenCalledExactlyOnceWith({
    body: {
      name: 'My App',
      description: '',
      icon_type: 'image',
      icon: uploadedAvatarId,
      icon_background: undefined,
      mode: 'advanced-chat',
    },
  })
  await expect.element(dialog()).toBeVisible()
  await expect.element(createButton()).toHaveAttribute('aria-disabled', 'true')
  const bounds = createButton().element().getBoundingClientRect()
  await userEvent.pointer({
    keys: '[MouseLeft]',
    coords: { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 },
  })
  expect(fake.console.apps.post).toHaveBeenCalledOnce()
})

it('waits for analytics completion before navigating without submitting twice', async () => {
  const tracking = createDeferred<void>()
  mocks.track.mockReturnValue({ promise: tracking.promise })
  await renderModal()
  await nameInput().fill('Tracked App')
  await createButton().click()
  await expect.element(createButton()).toHaveAttribute('aria-disabled', 'true')
  await expect.poll(() => mocks.track.mock.calls.length).toBe(1)
  expect(navigation.router.push).not.toHaveBeenCalled()
  const bounds = createButton().element().getBoundingClientRect()
  await userEvent.pointer({
    keys: '[MouseLeft]',
    coords: { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 },
  })
  expect(fake.console.apps.post).toHaveBeenCalledOnce()
  tracking.resolve()
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/created-app/workflow']])
})

it('shows the creation error, reuses the uploaded avatar on retry, and keeps the dialog available', async () => {
  fake.console.apps.post.mockRejectedValueOnce(
    apiError({ status: 503, code: 'CREATE_FAILED', message: 'Creation failed' }),
  )
  await renderModal()
  await nameInput().fill('My App')
  await createButton().click()
  await expect.element(page.getByText('Creation failed', { exact: true })).toBeVisible()
  await expect.element(dialog()).toBeVisible()
  await expect.element(createButton()).not.toHaveAttribute('aria-disabled', 'true')
  expect(fake.console.files.upload.post).toHaveBeenCalledOnce()

  await createButton().click()
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/created-app/workflow']])
  expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
  expect(fake.console.apps.post).toHaveBeenCalledTimes(2)
  expect(fake.console.apps.post).toHaveBeenLastCalledWith({
    body: {
      name: 'My App',
      description: '',
      icon_type: 'image',
      icon: uploadedAvatarId,
      icon_background: undefined,
      mode: 'advanced-chat',
    },
  })
})

it('shows real quota usage and prevents button or keyboard creation when the workspace is full', async () => {
  await renderModal({ quota: { size: 1, limit: 1 } })
  await expect
    .element(page.getByRole('meter', { name: 'billing.usagePage.buildAppsIncludingAgents' }))
    .toHaveAttribute('aria-valuenow', '100')
  await expect
    .element(page.getByText('app.studio.activeAppLimit.description:{"count":1}'))
    .toBeVisible()
  await expect.element(page.getByText('1/1', { exact: true })).toBeVisible()
  await nameInput().fill('Full workspace')
  await expect.element(createButton()).toBeDisabled()
  await page.getByRole('button', { name: 'app.iconPicker.title' }).click()
  await expect.element(page.getByPlaceholder('app.iconPicker.search')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByPlaceholder('app.iconPicker.search')).not.toBeInTheDocument()
  await nameInput().click()
  await submitShortcut()
  expect(fake.console.apps.post).not.toHaveBeenCalled()
})

it('hands the template entry back to its owner and dismisses blank creation', async () => {
  await renderModal()
  await page.getByRole('button', { name: 'app.newApp.noIdeaTip' }).click()
  await expect.element(page.getByRole('heading', { name: 'App templates' })).toBeVisible()
  await expect.element(dialog()).not.toBeInTheDocument()
})

it('creates a beginner chat app with the selected icon color through the scoped native shortcut', async () => {
  fake.console.apps.post.mockResolvedValue(
    createAppDetailFixture({ id: 'chat-app', mode: 'chat', maintainer: 'user-1' }),
  )
  await renderModal()
  await page.getByRole('button', { name: 'app.newApp.forBeginners' }).click()
  await page.getByRole('button', { name: /app.types.chatbot/ }).click()
  await nameInput().fill('Keyboard App')
  await page.getByRole('button', { name: 'app.iconPicker.title' }).click()
  await page.getByPlaceholder('app.iconPicker.search').fill('robot')
  await submitShortcut()
  expect(fake.console.apps.post).not.toHaveBeenCalled()
  await page.getByRole('radio', { name: 'app.iconPicker.color.green' }).click()
  await page.getByRole('button', { name: /iconPicker\.ok/ }).click()
  await expect.element(page.getByPlaceholder('app.iconPicker.search')).not.toBeInTheDocument()
  await page
    .getByRole('textbox', { name: 'app.newApp.captionDescription' })
    .fill('Created from shortcut')
  await nameInput().click()
  await submitShortcut()
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/chat-app/configuration']])
  expect(fake.console.apps.post).toHaveBeenCalledExactlyOnceWith({
    body: {
      name: 'Keyboard App',
      description: 'Created from shortcut',
      icon_type: 'emoji',
      icon: '🤖',
      icon_background: '#F3FEE7',
      mode: 'chat',
    },
  })
})

it('restores keyboard creation after closing and reopening the outer dialog with the icon picker open', async () => {
  const view = await renderModal()
  await page.getByRole('button', { name: 'app.iconPicker.title' }).click()
  // The public open prop can hide the outer dialog while a nested overlay is open.
  await view.setOpen(false)
  await expect.element(page.getByPlaceholder('app.iconPicker.search')).not.toBeInTheDocument()
  await view.setOpen(true)
  await nameInput().fill('Reopened App')
  await submitShortcut()
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/created-app/workflow']])
  expect(fake.console.apps.post).toHaveBeenCalledExactlyOnceWith({
    body: expect.objectContaining({ name: 'Reopened App' }),
  })
})

it('keeps creation unavailable without a name', async () => {
  await renderModal()
  await nameInput().click()
  await submitShortcut()
  await expect.element(createButton()).toBeDisabled()
  expect(fake.console.apps.post).not.toHaveBeenCalled()
})

it('submits the final selected app type after switching between advanced and beginner types', async () => {
  await renderModal()
  await page.getByRole('button', { name: /app.types.workflow/ }).click()
  await page.getByRole('button', { name: /app.types.advanced/ }).click()
  await page.getByRole('button', { name: 'app.newApp.forBeginners' }).click()
  await page.getByRole('button', { name: /app.types.agent/ }).click()
  await page.getByRole('button', { name: /app.newApp.completeApp/ }).click()
  await nameInput().fill('Completion App')
  await createButton().click()
  await expect
    .poll(() => fake.console.apps.post.mock.calls)
    .toEqual([
      [
        expect.objectContaining({
          body: expect.objectContaining({ name: 'Completion App', mode: 'completion' }),
        }),
      ],
    ])
  // Wait for the post-create navigation so it cannot land in the next test.
  await expect
    .poll(() => navigation.router.push.mock.calls)
    .toEqual([['/app/created-app/workflow']])
})

it('keeps an in-flight create request single-submission until it succeeds', async () => {
  const pending = hold(fake.console.apps.post)
  await renderModal()
  await nameInput().fill('Slow App')
  await createButton().click()
  await expect.element(createButton()).toHaveAttribute('aria-disabled', 'true')
  const bounds = createButton().element().getBoundingClientRect()
  await userEvent.pointer({
    keys: '[MouseLeft]',
    coords: { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 },
  })
  await pending.arrived
  expect(fake.console.apps.post).toHaveBeenCalledOnce()
  expect(navigation.router.push).not.toHaveBeenCalled()
  pending.resolve(
    createAppDetailFixture({ id: 'slow-app', mode: 'advanced-chat', maintainer: 'user-1' }),
  )
  await expect.poll(() => navigation.router.push.mock.calls).toEqual([['/app/slow-app/workflow']])
})

it('generates and shuffles a live app logo preview while typing', async () => {
  await renderModal()
  await nameInput().fill('Invoice Workflow')
  const iconTrigger = page.getByRole('button', { name: 'app.iconPicker.title' })
  await expect
    .poll(() => iconTrigger.element().querySelector('img')?.getAttribute('src') ?? '')
    .toMatch(/^data:image\/png;base64,/)
  const firstSrc = iconTrigger.element().querySelector('img')!.getAttribute('src')!
  expect(fake.console.files.upload.post).not.toHaveBeenCalled()

  await page.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }).click()
  await expect
    .poll(() => {
      const src = iconTrigger.element().querySelector('img')?.getAttribute('src') ?? ''
      return src.startsWith('data:image/png;base64,') && src !== firstSrc ? src : ''
    })
    .toMatch(/^data:image\/png;base64,/)
})
