import { QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  render as renderWithoutRouter,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { httpErrorFromResponse } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { createCroppedAvatarImage } from '../avatar-image'
import AvatarWithEdit from '../AvatarWithEdit'

const render = createRouterTestRenderer(renderWithoutRouter)

const mocks = vi.hoisted(() => ({
  request: vi.fn(),
}))

vi.mock('@/config', () => ({
  API_PREFIX: '/console/api',
  DISABLE_UPLOAD_IMAGE_AS_ICON: false,
}))

// boundary: intercept Console HTTP transport so consoleQuery runs its real request/response contract.
vi.mock('@/service/base', () => ({
  request: mocks.request,
}))

// boundary: avatar-image.spec.ts independently verifies bitmap cropping and output size bounds.
vi.mock('../avatar-image', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../avatar-image')>()
  return {
    ...actual,
    createCroppedAvatarImage: vi.fn(),
  }
})

const mockedCreateCroppedAvatarImage = vi.mocked(createCroppedAvatarImage)

const createAccountResponse = (avatar = '') => ({
  id: 'user-id',
  name: 'Alice',
  email: 'alice@example.com',
  avatar,
  avatar_url: avatar ? 'https://example.com/avatar.png' : null,
  is_password_set: false,
})

const createUploadResponse = (id: string, name = 'avatar.png', size = 14) =>
  new Response(JSON.stringify({ id, name, size }), {
    status: 201,
    headers: { 'content-type': 'application/json' },
  })

const renderAvatar = (avatar: string | null = null, { withErrorToasts = false } = {}) => {
  const queryClient = createTestQueryClient(undefined, {
    ...(withErrorToasts && { caches: createErrorToastCaches() }),
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <AvatarWithEdit avatar={avatar} name="Alice" size="3xl" />
    </QueryClientProvider>,
  )
}

const getRequestsForPath = (pathSegment: string) =>
  mocks.request.mock.calls
    .filter(([url]) => typeof url === 'string' && url.includes(pathSegment))
    .map(([, , options]) => options?.request as Request)

const expectProfilePatch = async (avatar: string) => {
  await waitFor(() => expect(getRequestsForPath('/account/profile')).toHaveLength(1))
  const request = getRequestsForPath('/account/profile')[0]!
  expect(request.method).toBe('PATCH')
  await expect(request.json()).resolves.toEqual({ avatar })
}

const selectStaticAvatar = async (user: ReturnType<typeof userEvent.setup>, selectedFile: File) => {
  await user.click(screen.getByRole('button', { name: /avatar\.editAction/i }))
  const dialog = screen.getByRole('dialog', { name: /avatar\.editAction/i })
  const originalGetBoundingClientRect = HTMLElement.prototype.getBoundingClientRect
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement,
  ) {
    return dialog.contains(this)
      ? new DOMRect(0, 0, 320, 320)
      : originalGetBoundingClientRect.call(this)
  })
  await user.upload(
    screen.getByTestId('image-drop').querySelector<HTMLInputElement>('input[type="file"]')!,
    selectedFile,
  )
  await screen.findByRole('group', { name: /iconPicker\.crop/i })
  // The library image has no accessible name; select it only to supply native load/geometry.
  const cropperImage = dialog.querySelector('img')
  if (!cropperImage) throw new Error('Expected the real cropper image')
  Object.defineProperties(cropperImage, {
    naturalWidth: { value: 1200, configurable: true },
    naturalHeight: { value: 600, configurable: true },
    width: { value: 320, configurable: true },
    height: { value: 160, configurable: true },
    offsetWidth: { value: 320, configurable: true },
    offsetHeight: { value: 160, configurable: true },
  })
  vi.spyOn(cropperImage, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 80, 320, 160))
  fireEvent.load(cropperImage)
  return dialog
}

const selectAnimatedAvatar = async (
  user: ReturnType<typeof userEvent.setup>,
  animatedFile: File,
) => {
  await user.click(screen.getByRole('button', { name: /avatar\.editAction/i }))
  const dialog = screen.getByRole('dialog', { name: /avatar\.editAction/i })
  await user.upload(
    screen.getByTestId('image-drop').querySelector<HTMLInputElement>('input[type="file"]')!,
    animatedFile,
  )
  expect(await screen.findByRole('img', { name: /iconPicker\.image/i })).toBeInTheDocument()
  return dialog
}

describe('AvatarWithEdit', () => {
  beforeEach(() => {
    mocks.request.mockReset().mockImplementation(async (url: string) => {
      if (url.includes('/files/upload')) return createUploadResponse('uploaded-avatar-id')
      return new Response(JSON.stringify(createAccountResponse('uploaded-avatar-id')), {
        headers: { 'content-type': 'application/json' },
      })
    })
    mockedCreateCroppedAvatarImage.mockReset()
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:avatar-preview')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  })

  afterEach(() => vi.restoreAllMocks())

  it('uploads the bounded crop for a static avatar', async () => {
    const user = userEvent.setup()
    const croppedBlob = new Blob(['bounded-avatar'], { type: 'image/png' })
    const selectedFile = new File(['static-avatar'], 'avatar.png', { type: 'image/png' })
    mockedCreateCroppedAvatarImage.mockResolvedValue(croppedBlob)
    mocks.request.mockImplementationOnce(async () =>
      createUploadResponse('cropped-avatar-id', 'avatar.png', croppedBlob.size),
    )
    renderAvatar()

    const dialog = await selectStaticAvatar(user, selectedFile)
    await user.click(screen.getByRole('button', { name: /iconPicker\.ok/i }))

    await waitFor(() => expect(mockedCreateCroppedAvatarImage).toHaveBeenCalled())
    expect(mockedCreateCroppedAvatarImage).toHaveBeenCalledWith(
      'blob:avatar-preview',
      { x: 300, y: 0, width: 600, height: 600 },
      'avatar.png',
    )
    await waitFor(() => expect(getRequestsForPath('/files/upload')).toHaveLength(1))
    const uploadRequest = getRequestsForPath('/files/upload')[0]!
    expect(uploadRequest.method).toBe('POST')
    const uploadedFile = (await uploadRequest.formData()).get('file')
    if (!(uploadedFile instanceof File)) throw new TypeError('Expected an uploaded avatar file')
    expect(uploadedFile).toEqual(expect.objectContaining({ name: 'avatar.png', type: 'image/png' }))
    expect(Array.from(new Uint8Array(await uploadedFile.arrayBuffer()))).toEqual(
      Array.from(new Uint8Array(await croppedBlob.arrayBuffer())),
    )

    await expectProfilePatch('cropped-avatar-id')
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
  })

  it('updates an animated avatar through the account profile endpoint', async () => {
    const user = userEvent.setup()
    const animatedFile = new File(['GIF89a'], 'avatar.gif', { type: 'image/gif' })
    mocks.request.mockImplementationOnce(async () =>
      createUploadResponse('animated-avatar-id', animatedFile.name, animatedFile.size),
    )
    renderAvatar()

    const dialog = await selectAnimatedAvatar(user, animatedFile)
    await user.click(screen.getByRole('button', { name: /iconPicker\.ok/i }))

    expect(mockedCreateCroppedAvatarImage).not.toHaveBeenCalled()
    await waitFor(() => expect(getRequestsForPath('/files/upload')).toHaveLength(1))
    const uploadRequest = getRequestsForPath('/files/upload')[0]!
    expect(uploadRequest.method).toBe('POST')
    const uploadedFile = (await uploadRequest.formData()).get('file')
    if (!(uploadedFile instanceof File)) throw new TypeError('Expected an uploaded animated file')
    expect(uploadedFile).toEqual(
      expect.objectContaining({ name: animatedFile.name, type: animatedFile.type }),
    )
    expect(await uploadedFile.text()).toBe('GIF89a')

    await expectProfilePatch('animated-avatar-id')
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
  })

  it('keeps the confirm button pending while the avatar upload is in flight', async () => {
    const user = userEvent.setup()
    const animatedFile = new File(['GIF89a'], 'avatar.gif', { type: 'image/gif' })
    const uploadDeferred = createDeferred<Response>()
    mocks.request.mockImplementationOnce(() => uploadDeferred.promise)
    renderAvatar()

    const dialog = await selectAnimatedAvatar(user, animatedFile)
    const confirmButton = screen.getByRole('button', { name: /iconPicker\.ok/i })
    await user.click(confirmButton)

    await waitFor(() => expect(getRequestsForPath('/files/upload')).toHaveLength(1))
    expect(confirmButton).toHaveAttribute('aria-disabled', 'true')
    expect(getRequestsForPath('/account/profile')).toHaveLength(0)

    await act(async () => {
      uploadDeferred.resolve(
        createUploadResponse('pending-avatar-id', animatedFile.name, animatedFile.size),
      )
    })

    await expectProfilePatch('pending-avatar-id')
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
  })

  it('reports an upload failure once, recovers pending state, and allows retry', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const user = userEvent.setup()
    const animatedFile = new File(['GIF89a'], 'avatar.gif', { type: 'image/gif' })
    mocks.request
      .mockRejectedValueOnce(
        await httpErrorFromResponse(
          Response.json(
            { code: 'unsupported_file_type', message: 'Upload failed' },
            { status: 415 },
          ),
        ),
      )
      .mockResolvedValueOnce(
        createUploadResponse('retried-avatar-id', animatedFile.name, animatedFile.size),
      )
    renderAvatar(null, { withErrorToasts: true })

    const dialog = await selectAnimatedAvatar(user, animatedFile)
    const confirmButton = screen.getByRole('button', { name: /iconPicker\.ok/i })
    await user.click(confirmButton)

    await waitFor(() => expect(errorToast).toHaveBeenCalledOnce())
    expect(errorToast).toHaveBeenCalledWith('requestErrors.code.unsupported_file_type')
    expect(getRequestsForPath('/account/profile')).toHaveLength(0)
    expect(dialog).toBeInTheDocument()
    expect(confirmButton).not.toHaveAttribute('aria-disabled', 'true')

    await user.click(confirmButton)

    await expectProfilePatch('retried-avatar-id')
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(errorToast).toHaveBeenCalledOnce()
  })

  it('rejects cropped images over the 3 MB limit without uploading', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    const user = userEvent.setup()
    const oversizedBlob = new Blob([new Uint8Array(3 * 1024 * 1024 + 1)], { type: 'image/png' })
    const selectedFile = new File(['static-avatar'], 'avatar.png', { type: 'image/png' })
    mockedCreateCroppedAvatarImage.mockResolvedValue(oversizedBlob)
    renderAvatar()

    const dialog = await selectStaticAvatar(user, selectedFile)
    const confirmButton = screen.getByRole('button', { name: /iconPicker\.ok/i })
    await user.click(confirmButton)

    await waitFor(() => expect(errorToast).toHaveBeenCalledOnce())
    expect(errorToast).toHaveBeenCalledWith(
      'common.imageUploader.uploadFromComputerLimit:{"size":3}',
    )
    expect(mocks.request).not.toHaveBeenCalled()
    expect(dialog).toBeInTheDocument()
    expect(confirmButton).not.toHaveAttribute('aria-disabled', 'true')
  })

  it('ignores a late upload completion after the dialog is cancelled', async () => {
    const user = userEvent.setup()
    const animatedFile = new File(['GIF89a'], 'avatar.gif', { type: 'image/gif' })
    const uploadDeferred = createDeferred<Response>()
    mocks.request.mockImplementationOnce(() => uploadDeferred.promise)
    renderAvatar()

    const dialog = await selectAnimatedAvatar(user, animatedFile)
    await user.click(screen.getByRole('button', { name: /iconPicker\.ok/i }))
    await waitFor(() => expect(getRequestsForPath('/files/upload')).toHaveLength(1))

    await user.click(screen.getByRole('button', { name: /iconPicker\.cancel/i }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())

    await act(async () => {
      uploadDeferred.resolve(
        createUploadResponse('late-avatar-id', animatedFile.name, animatedFile.size),
      )
      await uploadDeferred.promise
    })

    expect(getRequestsForPath('/account/profile')).toHaveLength(0)
  })

  it('clears a saved avatar even after its image fails to load', async () => {
    const images: HTMLImageElement[] = []
    const NativeImage = window.Image
    vi.spyOn(window, 'Image').mockImplementation(
      class extends NativeImage {
        constructor() {
          super()
          images.push(this)
        }
      },
    )
    const user = userEvent.setup()
    renderAvatar('https://example.com/broken.png')
    await waitFor(() => expect(images.length).toBeGreaterThan(0))
    act(() => {
      for (const image of images) image.dispatchEvent(new Event('error'))
    })

    await user.click(screen.getByRole('button', { name: /avatar\.editAction/i }))
    await user.click(screen.getByRole('button', { name: /operation\.delete/i }))
    const confirmDialog = await screen.findByRole('dialog', { name: /avatar\.deleteTitle/i })
    await user.click(screen.getByRole('button', { name: /operation\.delete/i }))

    await expectProfilePatch('')
    await waitFor(() => expect(confirmDialog).not.toBeInTheDocument())
  })
})
