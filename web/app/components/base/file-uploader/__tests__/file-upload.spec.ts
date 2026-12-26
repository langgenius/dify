// @vitest-environment node

import type { ConsoleClient } from '@/service/console'
import { fileUpload } from '../file-upload'

const publicUpload = vi.hoisted(() =>
  vi.fn<typeof import('@/service/webapp').webAppClient.files.upload.post>(),
)
vi.mock('@/service/webapp', () => ({
  webAppClient: { files: { upload: { post: publicUpload } } },
}))
const consoleUpload = vi.hoisted(() => vi.fn<ConsoleClient['files']['upload']['post']>())
const trialUpload = vi.hoisted(() =>
  vi.fn<ConsoleClient['trialApps']['byAppId']['files']['upload']['post']>(),
)
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'files.upload.post': consoleUpload,
      'trialApps.byAppId.files.upload.post': trialUpload,
    }),
  }
})

describe('fileUpload', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  const callbacks = () => ({
    onProgressCallback: vi.fn(),
    onSuccessCallback: vi.fn(),
    onErrorCallback: vi.fn(),
  })
  const uploaded = { id: '123', name: 'test.txt', size: 4 }

  it('uploads console files through the files contract', async () => {
    const mockFile = new File(['test'], 'test.txt')
    const mockCallbacks = callbacks()
    consoleUpload.mockResolvedValue(uploaded)

    fileUpload({ file: mockFile, ...mockCallbacks })

    expect(consoleUpload).toHaveBeenCalledExactlyOnceWith(
      { body: { file: mockFile } },
      { context: { onUploadProgress: expect.any(Function) } },
    )
    expect(publicUpload).not.toHaveBeenCalled()
    await vi.waitFor(() => {
      expect(mockCallbacks.onSuccessCallback).toHaveBeenCalledExactlyOnceWith(uploaded)
      expect(mockCallbacks.onErrorCallback).not.toHaveBeenCalled()
    })
  })

  it('uploads trial app files into the trial app tenant', async () => {
    const mockFile = new File(['test'], 'test.txt')
    const mockCallbacks = callbacks()
    trialUpload.mockResolvedValue(uploaded)

    fileUpload({ file: mockFile, ...mockCallbacks }, false, 'trial-1')

    expect(trialUpload).toHaveBeenCalledExactlyOnceWith(
      { params: { app_id: 'trial-1' }, body: { file: mockFile } },
      { context: { onUploadProgress: expect.any(Function) } },
    )
    expect(consoleUpload).not.toHaveBeenCalled()
    await vi.waitFor(() =>
      expect(mockCallbacks.onSuccessCallback).toHaveBeenCalledExactlyOnceWith(uploaded),
    )
  })

  it('uploads public web app files through the WebApp files contract', async () => {
    const mockFile = new File(['test'], 'test.txt')
    const mockCallbacks = callbacks()
    publicUpload.mockResolvedValue(uploaded)

    fileUpload({ file: mockFile, ...mockCallbacks }, true)

    await vi.waitFor(() =>
      expect(mockCallbacks.onSuccessCallback).toHaveBeenCalledExactlyOnceWith(uploaded),
    )
    expect(publicUpload).toHaveBeenCalledExactlyOnceWith(
      { body: { file: mockFile } },
      { context: { onUploadProgress: expect.any(Function) } },
    )
    expect(consoleUpload).not.toHaveBeenCalled()
    publicUpload.mock.calls[0]![1]!.context!.onUploadProgress!({ loaded: 1, total: 4 })
    expect(mockCallbacks.onProgressCallback).toHaveBeenCalledWith(25)
  })

  it('should call onErrorCallback when upload fails', async () => {
    const mockCallbacks = callbacks()
    const uploadError = new Error('Upload failed')
    consoleUpload.mockRejectedValue(uploadError)

    fileUpload({ file: new File(['test'], 'test.txt'), ...mockCallbacks })

    await vi.waitFor(() => {
      expect(mockCallbacks.onErrorCallback).toHaveBeenCalledExactlyOnceWith(uploadError)
      expect(mockCallbacks.onSuccessCallback).not.toHaveBeenCalled()
    })
  })

  it('reports console upload progress as a percentage', () => {
    const mockCallbacks = callbacks()
    consoleUpload.mockResolvedValue(uploaded)

    fileUpload({ file: new File(['test'], 'test.txt'), ...mockCallbacks })
    consoleUpload.mock.calls[0]![1]!.context!.onUploadProgress!({ loaded: 50, total: 100 })

    expect(mockCallbacks.onProgressCallback).toHaveBeenCalledWith(50)
  })
})
