import type { UpdateAppPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps } from 'react'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useRef, useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { renderAutoAvatarPngFile } from '@/app/components/base/auto-avatar/render'
import { resetAutoAvatarGeneratorCache } from '@/app/components/base/auto-avatar/runtime'
import { generateFromLibrary } from '@/app/components/base/auto-avatar/spec'
import {
  autoAvatarLibraryRoutes,
  browserEmojiCatalogRoutes,
  sampleAutoAvatarLibrary,
} from '@/test/auto-avatar'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { AppMetadataForm } from '../index'

const uploadedFileId = '00000000-0000-4000-8000-00000000d1d2'

const fake = setupFakeApi(() => ({
  routes: [...autoAvatarLibraryRoutes(), ...browserEmojiCatalogRoutes()],
  console: {
    features: { get: () => createFeaturesFixture({ apps: { size: 1, limit: 10 } }) },
    files: {
      upload: {
        post: ({ body }) => ({
          id: uploadedFileId,
          name: body.file instanceof File ? body.file.name : 'app-icon.png',
          size: body.file.size,
        }),
      },
    },
  },
}))

const baseApp: ComponentProps<typeof AppMetadataForm>['appDetail'] = {
  name: 'Support Bot',
  description: 'Handles billing escalations and refunds',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFEAD5',
  icon_url: null,
  mode: 'chat',
  use_icon_as_answer_icon: true,
  max_active_requests: 5,
}

async function renderMetadataDialog({
  operation = 'edit',
  autoGenerateIcon = false,
  appDetail = baseApp,
  error = '',
  onSubmit = vi.fn<(body: UpdateAppPayload) => void>(),
}: {
  operation?: ComponentProps<typeof AppMetadataForm>['operation']
  autoGenerateIcon?: boolean
  appDetail?: ComponentProps<typeof AppMetadataForm>['appDetail']
  error?: string
  onSubmit?: ReturnType<typeof vi.fn<(body: UpdateAppPayload) => void>>
} = {}) {
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    features: { apps: { size: 1, limit: 10 } },
  })

  function Owner({ forcedOpen }: { forcedOpen?: boolean }) {
    const [open, setOpen] = useState(true)
    const nameInputRef = useRef<HTMLInputElement>(null)
    const preparingRef = useRef(false)
    return (
      <Dialog
        open={forcedOpen ?? open}
        disablePointerDismissal
        onOpenChange={(nextOpen, details) => {
          if (!nextOpen && details.reason !== 'imperative-action' && preparingRef.current) {
            details.cancel()
            return
          }
          setOpen(nextOpen)
        }}
      >
        <DialogContent initialFocus={nameInputRef}>
          <AppMetadataForm
            appDetail={appDetail}
            operation={operation}
            autoGenerateIcon={autoGenerateIcon}
            nameInputRef={nameInputRef}
            isPending={false}
            error={error}
            onPreparingChange={(preparing) => {
              preparingRef.current = preparing
            }}
            onSubmit={onSubmit}
          />
        </DialogContent>
      </Dialog>
    )
  }

  const ui = (forcedOpen?: boolean) => (
    <Wrapper>
      <Owner forcedOpen={forcedOpen} />
    </Wrapper>
  )
  const view = await render(ui())
  return {
    onSubmit,
    queryClient,
    setOpen: (open: boolean) => view.rerender(ui(open)),
  }
}

const iconTrigger = () => page.getByRole('button', { name: 'app.iconPicker.title' })
const nameInput = () => page.getByRole('textbox', { name: 'app.newApp.name' })

beforeEach(async () => {
  await page.viewport(1280, 900)
  resetAutoAvatarGeneratorCache()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('AppMetadataForm auto-avatar', () => {
  it('keeps edit icon on text edits and uploads generated PNG', async () => {
    const { onSubmit } = await renderMetadataDialog({ operation: 'edit', autoGenerateIcon: false })

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await nameInput().fill('Updated Support Bot')
      await vi.advanceTimersByTimeAsync(300)
    } finally {
      vi.useRealTimers()
    }

    await expect.element(iconTrigger()).toHaveTextContent('🤖')
    expect(iconTrigger().element().querySelector('img')).toBeNull()

    await page.getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => iconTrigger().element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)
    await expect
      .element(page.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }))
      .toBeVisible()

    await page.getByRole('button', { name: /common\.operation\.save/ }).click()
    await expect.poll(() => onSubmit.mock.calls.length).toBe(1)
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      name: 'Updated Support Bot',
      description: 'Handles billing escalations and refunds',
      icon_type: 'image',
      icon: uploadedFileId,
      icon_background: undefined,
      use_icon_as_answer_icon: true,
      max_active_requests: 5,
    })
  })

  it('keeps duplicate description aligned when shuffling avatar', async () => {
    const { onSubmit } = await renderMetadataDialog({
      operation: 'duplicate',
      autoGenerateIcon: false,
      appDetail: {
        ...baseApp,
        name: 'Billing Bot',
        description: 'Non-empty source description that is not rendered in duplicate mode',
      },
    })

    await nameInput().fill('Support Bot Copy')
    await page.getByRole('button', { name: 'app.iconPicker.generateAvatar' }).click()
    await expect
      .poll(() => iconTrigger().element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)
    const variant0Src = iconTrigger().element().querySelector('img')!.getAttribute('src')!

    // Shuffle to variant 1; if duplicate mode lost description between onChange and submit,
    // variantState.forTextKey would miss and silently upload variant 0 instead.
    await page.getByRole('button', { name: 'app.iconPicker.shuffleAvatar' }).click()
    await expect
      .poll(() => {
        const src = iconTrigger().element().querySelector('img')?.getAttribute('src') ?? ''
        return src.startsWith('data:image/png;base64,') && src !== variant0Src ? src : ''
      })
      .toMatch(/^data:image\/png;base64,/)

    await page.getByRole('button', { name: /app\.duplicate/ }).click()
    await expect.poll(() => onSubmit.mock.calls.length).toBe(1)

    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()
    const uploadedFile = fake.console.files.upload.post.mock.lastCall![0].body.file
    const uploadedBytes = new Uint8Array(await uploadedFile.arrayBuffer())
    const expectedVariant1 = await renderAutoAvatarPngFile(
      generateFromLibrary(sampleAutoAvatarLibrary, 'Support Bot Copy', 1),
      'app-icon.png',
    )
    const expectedVariant0 = await renderAutoAvatarPngFile(
      generateFromLibrary(sampleAutoAvatarLibrary, 'Support Bot Copy', 0),
      'app-icon.png',
    )
    expect(uploadedBytes).toEqual(new Uint8Array(await expectedVariant1!.arrayBuffer()))
    expect(uploadedBytes).not.toEqual(new Uint8Array(await expectedVariant0!.arrayBuffer()))

    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      name: 'Support Bot Copy',
      icon_type: 'image',
      icon: uploadedFileId,
      icon_background: undefined,
    })
  })

  it('guards mid-upload dismissal, double-submit, and unmount', async () => {
    const pendingUpload = hold(fake.console.files.upload.post)
    const { onSubmit, queryClient, setOpen } = await renderMetadataDialog({
      operation: 'create',
      autoGenerateIcon: true,
      appDetail: { ...baseApp, name: '', description: '' },
    })

    await nameInput().fill('Blank Auto App')
    await expect
      .poll(() => iconTrigger().element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    const submitButton = page.getByRole('button', { name: /common\.operation\.create/ })
    await submitButton.click()
    await pendingUpload.arrived

    // Dismissal and repeated submit attempts must be blocked while PNG upload is in flight.
    await userEvent.keyboard('{Escape}')
    await expect.element(page.getByRole('dialog')).toBeVisible()
    const bounds = submitButton.element().getBoundingClientRect()
    await userEvent.pointer({
      keys: '[MouseLeft]',
      coords: { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 },
    })
    expect(fake.console.files.upload.post).toHaveBeenCalledOnce()

    // Unmounting mid-upload must prevent stale onSubmit mutation after close.
    await setOpen(false)
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
    pendingUpload.resolve({ id: uploadedFileId, name: 'app-icon.png', size: 128 })
    await expect.poll(() => queryClient.isMutating()).toBe(0)
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('surfaces upload error over stale parent error and retries', async () => {
    fake.console.files.upload.post.mockRejectedValueOnce(
      apiError({ status: 500, message: 'Icon upload rejected' }),
    )
    const { onSubmit } = await renderMetadataDialog({
      operation: 'create',
      autoGenerateIcon: true,
      appDetail: { ...baseApp, name: 'Retry App', description: '' },
      error: 'Stale parent error',
    })

    await expect
      .poll(() => iconTrigger().element().querySelector('img')?.getAttribute('src') ?? '')
      .toMatch(/^data:image\/png;base64,/)

    await page.getByRole('button', { name: /common\.operation\.create/ }).click()
    await expect
      .element(page.getByRole('alert'))
      .toHaveTextContent('common.imageUploader.uploadFromComputerUploadError')
    expect(onSubmit).not.toHaveBeenCalled()

    await page.getByRole('button', { name: /common\.operation\.create/ }).click()
    await expect.poll(() => onSubmit.mock.calls.length).toBe(1)
    expect(fake.console.files.upload.post).toHaveBeenCalledTimes(2)
    expect(onSubmit).toHaveBeenCalledExactlyOnceWith({
      name: 'Retry App',
      description: '',
      icon_type: 'image',
      icon: uploadedFileId,
      icon_background: undefined,
    })
  })
})
