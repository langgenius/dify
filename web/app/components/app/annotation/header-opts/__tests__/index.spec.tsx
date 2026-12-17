import type { Window } from 'happy-dom'
import type { ComponentProps } from 'react'
import type { Mock } from 'vite-plus/test'
import type { Locale } from '@/i18n/locale'
import type { consoleClient } from '@/service/console'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocale } from '#i18n'
import { LanguagesSupported } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import HeaderOptions from '../index'

const mockJsonToCSV = vi.fn((_: unknown) => 'csv-content')
const mockCSVDownloader = vi.fn(({ children }) => <>{children}</>)

vi.mock('react-papaparse', () => ({
  useCSVDownloader: () => ({
    CSVDownloader: (
      props: ComponentProps<
        ReturnType<typeof import('react-papaparse').useCSVDownloader>['CSVDownloader']
      >,
    ) => mockCSVDownloader(props),
    Type: { Link: 'link' },
  }),
  jsonToCSV: (data: unknown) => mockJsonToCSV(data),
}))

const { mockedFetchAnnotations, addAnnotation, batchImport, batchImportStatus } = vi.hoisted(
  () => ({
    addAnnotation: vi.fn<typeof consoleClient.apps.byAppId.annotations.post>(),
    mockedFetchAnnotations: vi.fn(),
    batchImport: vi.fn<typeof consoleClient.apps.byAppId.annotations.batchImport.post>(),
    batchImportStatus:
      vi.fn<typeof consoleClient.apps.byAppId.annotations.batchImportStatus.byJobId.get>(),
  }),
)

// boundary: Exercise annotation creation independently of the downgrade preview.
vi.mock(import('@/features/subscription-downgrade/preview-config'), async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    subscriptionDowngradePreview: {
      ...actual.subscriptionDowngradePreview,
      hideAnnotationCreation: false,
    },
  }
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.annotations.batchImport.post': (input) => batchImport(input),
      'apps.byAppId.annotations.batchImportStatus.byJobId.get': (input) => batchImportStatus(input),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.annotations.post': (input) => addAnnotation(input),
      'apps.byAppId.annotations.export.get': (input) => mockedFetchAnnotations(input),
    }),
  }
})

const { mockedRequest } = vi.hoisted(() => ({
  mockedRequest:
    vi.fn<(url: string, init: RequestInit, options: { request: Request }) => Promise<Response>>(),
}))

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: mockedRequest,
}))

vi.mock('@/app/components/billing/annotation-full', () => ({
  default: () => <div data-testid="annotation-full" />,
}))

vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: vi.fn(() => LanguagesSupported[0]),
}))

type HeaderOptionsProps = ComponentProps<typeof HeaderOptions>

const renderComponent = (
  props: Partial<HeaderOptionsProps> = {},
  locale: Locale = LanguagesSupported[0]!,
) => {
  ;(useLocale as Mock).mockReturnValue(locale)

  const defaultProps: HeaderOptionsProps = {
    appId: 'test-app-id',
    onAdded: vi.fn(),
    ...props,
  }

  return render(<HeaderOptions {...defaultProps} />)
}

const openOperationsPopover = async (user: ReturnType<typeof userEvent.setup>) => {
  const trigger = screen.getByRole<HTMLButtonElement>('button', { name: 'common.operation.more' })
  await user.click(trigger)
}

const expandExportMenu = async (user: ReturnType<typeof userEvent.setup>) => {
  await openOperationsPopover(user)
  const exportItem = await screen.findByRole('menuitem', {
    name: /appAnnotation\.table\.header\.bulkExport/i,
  })
  await user.click(exportItem)
}

const getExportItems = async () => {
  const csvItem = await screen.findByRole('menuitem', { name: 'CSV' })
  const jsonItem = await screen.findByRole('menuitem', { name: 'JSONL' })
  return {
    csvItem,
    jsonItem,
  }
}

const clickMenuItem = async (user: ReturnType<typeof userEvent.setup>, item: HTMLElement) => {
  item.focus()
  await user.keyboard('{Enter}')
}

const clickOperationAction = async (
  user: ReturnType<typeof userEvent.setup>,
  translationKey: string,
) => {
  const item = await screen.findByRole('menuitem', { name: translationKey })
  await clickMenuItem(user, item)
}

const captureDownloadAnchor = () => {
  const anchor = document.createElement('a')
  const clickSpy = vi.spyOn(anchor, 'click').mockImplementation(vi.fn())
  const createElementSpy = vi
    .spyOn(document, 'createElement')
    .mockImplementation((tagName: string) => {
      if (tagName === 'a') return anchor
      return document.createElementNS('http://www.w3.org/1999/xhtml', tagName)
    })
  let capturedBlob: Blob | null = null
  const objectURLSpy = vi.spyOn(URL, 'createObjectURL').mockImplementation((obj) => {
    capturedBlob = obj instanceof Blob ? obj : null
    return 'blob://mock-url'
  })
  const revokeSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(vi.fn())

  return {
    anchor,
    clickSpy,
    revokeSpy,
    getBlob: () => capturedBlob,
    readBlob: () =>
      new Promise<string>((resolve) => {
        const reader = new FileReader()
        reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
        reader.readAsText(capturedBlob!)
      }),
    restore: () => {
      clickSpy.mockRestore()
      createElementSpy.mockRestore()
      objectURLSpy.mockRestore()
      revokeSpy.mockRestore()
    },
  }
}

const mockAnnotations = [
  {
    question: 'Question 1',
    answer: 'Answer 1',
  },
]

describe('HeaderOptions', () => {
  const originalUrl = window.location.href

  beforeEach(() => {
    vi.resetAllMocks()
    vi.useRealTimers()
    mockJsonToCSV.mockReturnValue('csv-content')
    mockedFetchAnnotations.mockResolvedValue({ data: [] })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    // Earlier cases can leave the test window on a URL the console client cannot build requests from.
    ;(window as unknown as Window).happyDOM.setURL(originalUrl)
  })

  it('should fetch annotations on mount and render enabled export actions when data exist', async () => {
    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    const user = userEvent.setup()
    renderComponent()

    await waitFor(() => {
      expect(mockedFetchAnnotations).toHaveBeenCalledWith({ params: { app_id: 'test-app-id' } })
    })

    await expandExportMenu(user)

    const { csvItem, jsonItem } = await getExportItems()

    expect(csvItem).not.toHaveAttribute('data-disabled')
    expect(jsonItem).not.toHaveAttribute('data-disabled')

    await clickMenuItem(user, csvItem)

    expect(mockJsonToCSV).toHaveBeenCalledWith([
      ['Question', 'Answer'],
      ['Question 1', 'Answer 1'],
    ])
  })

  it('should trigger CSV download with locale-specific filename', async () => {
    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    const user = userEvent.setup()
    const download = captureDownloadAnchor()

    renderComponent({}, LanguagesSupported[1])

    await expandExportMenu(user)

    const { csvItem } = await getExportItems()
    await clickMenuItem(user, csvItem)

    expect(mockJsonToCSV).toHaveBeenCalledWith([
      ['问题', '答案'],
      ['Question 1', 'Answer 1'],
    ])
    expect(download.anchor.download).toBe(`annotations-${LanguagesSupported[1]}.csv`)
    expect(download.clickSpy).toHaveBeenCalled()
    expect(download.revokeSpy).toHaveBeenCalledWith('blob://mock-url')

    const capturedBlob = download.getBlob()
    expect(capturedBlob).toBeInstanceOf(Blob)
    expect(capturedBlob!.type).toBe('text/csv;charset=utf-8;')

    await expect(download.readBlob()).resolves.toBe('csv-content')

    download.restore()
  })

  it('should disable export actions when there are no annotations', async () => {
    const user = userEvent.setup()
    renderComponent()

    await expandExportMenu(user)

    const { csvItem, jsonItem } = await getExportItems()

    expect(csvItem).toHaveAttribute('data-disabled')
    expect(jsonItem).toHaveAttribute('data-disabled')
    expect(mockJsonToCSV).not.toHaveBeenCalled()
  })

  it('creates an annotation through the dialog and refreshes the export data from the cache', async () => {
    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    const user = userEvent.setup()
    const onAdded = vi.fn()
    addAnnotation.mockResolvedValue({ id: 'annotation-id' })
    renderComponent({ onAdded })

    await waitFor(() => expect(mockedFetchAnnotations).toHaveBeenCalled())

    await user.click(
      screen.getByRole('button', { name: 'appAnnotation.table.header.addAnnotation' }),
    )

    await screen.findByText('appAnnotation.addModal.title')
    const questionInput = screen.getByPlaceholderText('appAnnotation.addModal.queryPlaceholder')
    const answerInput = screen.getByPlaceholderText('appAnnotation.addModal.answerPlaceholder')

    await user.type(questionInput, 'Integration question')
    await user.type(answerInput, 'Integration answer')
    await user.click(screen.getByRole('button', { name: 'common.operation.add' }))

    await waitFor(() => {
      expect(addAnnotation).toHaveBeenCalledWith({
        params: { app_id: 'test-app-id' },
        body: { question: 'Integration question', answer: 'Integration answer' },
      })
      expect(mockedFetchAnnotations).toHaveBeenCalledTimes(2)
    })
    expect(onAdded).not.toHaveBeenCalled()
  })

  it('should allow bulk import through the batch modal', async () => {
    const user = userEvent.setup()
    const onAdded = vi.fn()
    renderComponent({ onAdded })

    await openOperationsPopover(user)
    await clickOperationAction(user, 'appAnnotation.table.header.bulkImport')

    expect(await screen.findByText('appAnnotation.batchModal.title')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'appAnnotation.batchModal.cancel' }))
    expect(onAdded).not.toHaveBeenCalled()
  })

  it('should trigger JSONL download with locale-specific filename', async () => {
    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    const user = userEvent.setup()
    const download = captureDownloadAnchor()

    renderComponent({}, LanguagesSupported[1])

    await expandExportMenu(user)

    const { jsonItem } = await getExportItems()
    await clickMenuItem(user, jsonItem)

    expect(download.anchor.download).toBe(`annotations-${LanguagesSupported[1]}.jsonl`)
    expect(download.clickSpy).toHaveBeenCalled()
    expect(download.revokeSpy).toHaveBeenCalledWith('blob://mock-url')

    // Verify the blob was created with correct content
    const capturedBlob = download.getBlob()
    expect(capturedBlob).toBeInstanceOf(Blob)
    expect(capturedBlob!.type).toBe('application/jsonl')

    const blobContent = await download.readBlob()
    const lines = blobContent.trim().split('\n')
    expect(lines).toHaveLength(1)
    expect(JSON.parse(lines[0]!)).toEqual({
      messages: [
        { role: 'system', content: '' },
        { role: 'user', content: 'Question 1' },
        { role: 'assistant', content: 'Answer 1' },
      ],
    })

    download.restore()
  })

  it('should clear all annotations when confirmation succeeds', async () => {
    mockedRequest.mockResolvedValue(Response.json({ result: 'success' }))
    const user = userEvent.setup()
    const onAdded = vi.fn()
    renderComponent({ onAdded })

    await openOperationsPopover(user)
    await clickOperationAction(user, 'appAnnotation.table.header.clearAll')

    await screen.findByText('appAnnotation.table.header.clearAllConfirm')
    const confirmButton = screen.getByRole('button', { name: 'common.operation.confirm' })
    expect(mockedRequest).not.toHaveBeenCalled()
    await user.click(confirmButton)

    await waitFor(() => {
      expect(onAdded).toHaveBeenCalled()
    })
    const [url, , options] = mockedRequest.mock.calls[0]!
    expect(url).toMatch(/\/apps\/test-app-id\/annotations$/)
    expect(options.request.method).toBe('DELETE')
    await waitFor(() => {
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    })
  })

  it('should keep the clear all confirmation open when clearing fails', async () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(vi.fn())
    mockedRequest.mockRejectedValue(new Error('network'))
    const user = userEvent.setup()
    const onAdded = vi.fn()
    renderComponent({ onAdded })

    await openOperationsPopover(user)
    await clickOperationAction(user, 'appAnnotation.table.header.clearAll')
    await screen.findByText('appAnnotation.table.header.clearAllConfirm')
    const confirmButton = screen.getByRole('button', { name: 'common.operation.confirm' })
    expect(mockedRequest).not.toHaveBeenCalled()
    await user.click(confirmButton)

    await waitFor(() => {
      expect(mockedRequest).toHaveBeenCalled()
    })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'common.operation.cancel' })).toBeEnabled()
    })
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(onAdded).not.toHaveBeenCalled()

    consoleSpy.mockRestore()
  })

  it('reloads export data changed elsewhere when the page is opened again', async () => {
    const user = userEvent.setup()
    const first = renderComponent()
    await waitFor(() => expect(mockedFetchAnnotations).toHaveBeenCalledTimes(1))
    first.unmount()

    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    ;(useLocale as Mock).mockReturnValue(LanguagesSupported[0])
    render(<HeaderOptions appId="test-app-id" onAdded={vi.fn()} />, {
      queryClient: first.queryClient,
    })

    await waitFor(() => expect(mockedFetchAnnotations).toHaveBeenCalledTimes(2))
    await expandExportMenu(user)
    const { csvItem } = await getExportItems()
    expect(csvItem).not.toHaveAttribute('data-disabled')
  })

  it('enables export once an invalidated annotations key brings back data', async () => {
    const user = userEvent.setup()
    const view = renderComponent()
    await waitFor(() => expect(mockedFetchAnnotations).toHaveBeenCalledTimes(1))

    mockedFetchAnnotations.mockResolvedValue({ data: mockAnnotations })
    await view.queryClient.invalidateQueries({
      queryKey: consoleQuery.apps.byAppId.annotations.key({
        input: { params: { app_id: 'test-app-id' } },
      }),
    })

    expect(mockedFetchAnnotations).toHaveBeenCalledTimes(2)
    await expandExportMenu(user)
    const { csvItem, jsonItem } = await getExportItems()
    expect(csvItem).not.toHaveAttribute('data-disabled')
    expect(jsonItem).not.toHaveAttribute('data-disabled')
  })

  it('keeps polling and calls onAdded after dismissing the bulk import modal while processing', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const onAdded = vi.fn()
    batchImport.mockResolvedValueOnce({ job_id: 'job-header', job_status: 'processing' })
    batchImportStatus
      .mockResolvedValueOnce({ job_id: 'job-header', job_status: 'processing', error_msg: '' })
      .mockResolvedValueOnce({ job_id: 'job-header', job_status: 'completed', error_msg: '' })

    render(<HeaderOptions appId="test-app-id" onAdded={onAdded} />, {
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { annotation_quota_limit: { size: 0, limit: 10 } },
    })

    await openOperationsPopover(user)
    await clickOperationAction(user, 'appAnnotation.table.header.bulkImport')
    await screen.findByRole('dialog')

    const csvFile = new File(['question,answer'], 'batch.csv', { type: 'text/csv' })
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
    await user.upload(input, csvFile)

    await user.click(screen.getByRole('button', { name: 'appAnnotation.batchModal.run' }))
    await waitFor(() => expect(batchImportStatus).toHaveBeenCalledTimes(1))

    await user.click(screen.getByRole('button', { name: 'appAnnotation.batchModal.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await act(async () => {
      vi.runOnlyPendingTimers()
    })

    await waitFor(() => {
      expect(batchImportStatus).toHaveBeenCalledTimes(2)
      expect(onAdded).toHaveBeenCalledTimes(1)
    })
    vi.useRealTimers()
  })
})
