import type {
  DocumentWithSegmentsResponse,
  GetDatasetsByDatasetIdDocumentsByDocumentIdResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { MetadataItemWithEdit, MetadataItemWithValue } from '../../types'
import { act, waitFor } from '@testing-library/react'
import { toast } from '@/app/notifications'
import { renderHookWithConsoleQuery as renderHook } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { DataType, UpdateType } from '../../types'
import useBatchEditDocumentMetadata from '../use-batch-edit-document-metadata'

const { getDocument, save } = vi.hoisted(() => ({
  getDocument: vi.fn(),
  save: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.byDocumentId.get': (input) => getDocument(input),
      'datasets.byDatasetId.documents.metadata.post': (input) => save(input),
    }),
  }
})
vi.mock('@/app/notifications', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}))
vi.mock('i18next', async (importOriginal) => {
  const actual = await importOriginal<typeof import('i18next')>()
  const { createI18nextMock } = await import('@/test/i18n-mock')
  return { ...actual, ...createI18nextMock() }
})

const title: MetadataItemWithValue = {
  id: 'title',
  name: 'title',
  type: DataType.string,
  value: 'A',
}
const score: MetadataItemWithValue = {
  id: 'score',
  name: 'score',
  type: DataType.number,
  value: 42,
}
const added: MetadataItemWithValue = { id: 'tag', name: 'tag', type: DataType.string, value: 'new' }
const document = (
  id: string,
  metadata?: MetadataItemWithValue[],
): DocumentWithSegmentsResponse => ({
  id,
  name: id,
  data_source_detail_dict: {},
  doc_metadata: metadata,
})
const docList = [document('doc-1', [title, score]), document('doc-2', [{ ...title, value: 'B' }])]
const setup = (overrides: Partial<Parameters<typeof useBatchEditDocumentMetadata>[0]> = {}) => {
  const onUpdate = vi.fn()
  return {
    onUpdate,
    ...renderHook(() =>
      useBatchEditDocumentMetadata({
        datasetId: 'ds-1',
        docList,
        onUpdate,
        ...overrides,
      }),
    ),
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  getDocument.mockReset()
  save.mockReset().mockResolvedValue({ result: 'success' })
})

describe('batch metadata editing', () => {
  it('merges shared fields, marks differing values and excludes built-in metadata', () => {
    const { result } = setup({
      docList: [
        ...docList,
        document('doc-3', [title, score, { ...title, id: 'built-in', name: 'created_at' }]),
        document('doc-4'),
      ],
    })
    expect(result.current.originalList).toEqual([
      { ...title, value: null, isMultipleValue: true },
      { ...score, isMultipleValue: false },
    ])
  })

  it('cancels without saving or refreshing documents', async () => {
    const { result, onUpdate } = setup()
    await act(async () => result.current.showEditModal())
    expect(result.current.isShowEditModal).toBe(true)
    act(() => result.current.hideEditModal())
    expect(result.current.isShowEditModal).toBe(false)
    expect(save).not.toHaveBeenCalled()
    expect(onUpdate).not.toHaveBeenCalled()
  })

  it('saves edits, removals and additions without editor-only fields', async () => {
    const { result, onUpdate } = setup()
    await act(async () => result.current.showEditModal())
    const edited: MetadataItemWithEdit = {
      ...title,
      value: 'Updated',
      updateType: UpdateType.changeValue,
      isUpdated: true,
      isMultipleValue: false,
    }
    await act(async () =>
      result.current.handleSave([edited], [{ ...added, isMultipleValue: false }], false),
    )
    expect(save).toHaveBeenCalledWith({
      params: { dataset_id: 'ds-1' },
      body: {
        operation_data: ['doc-1', 'doc-2'].map((document_id) => ({
          document_id,
          partial_update: false,
          metadata_list: [{ ...title, value: 'Updated' }, added],
        })),
      },
    })
    expect(onUpdate).toHaveBeenCalledTimes(1)
    expect(result.current.isShowEditModal).toBe(false)
  })

  it.each([false, true])(
    'applies missing edited fields only when apply-to-all is %s',
    async (applyToAll) => {
      const { result } = setup()
      await act(async () => result.current.showEditModal())
      await act(async () =>
        result.current.handleSave(
          [
            { ...title, value: null, isMultipleValue: true },
            { ...score, value: 100, updateType: UpdateType.changeValue },
          ],
          [],
          applyToAll,
        ),
      )
      expect(save).toHaveBeenCalledWith({
        params: { dataset_id: 'ds-1' },
        body: {
          operation_data: [
            {
              document_id: 'doc-1',
              partial_update: false,
              metadata_list: [title, { ...score, value: 100 }],
            },
            {
              document_id: 'doc-2',
              partial_update: false,
              metadata_list: [
                { ...title, value: 'B' },
                ...(applyToAll ? [{ ...score, value: 100 }] : []),
              ],
            },
          ],
        },
      })
    },
  )

  it('does not add a field with multiple values to a document missing that field', async () => {
    const { result } = setup({ docList: [...docList, document('doc-3', [])] })
    await act(async () => result.current.showEditModal())
    await act(async () =>
      result.current.handleSave(
        [
          { ...title, value: null, isMultipleValue: true, updateType: UpdateType.changeValue },
          score,
        ],
        [],
        true,
      ),
    )
    expect(save.mock.lastCall?.[0].body.operation_data).toEqual([
      {
        document_id: 'doc-1',
        partial_update: false,
        metadata_list: [{ ...title, value: null }, score],
      },
      { document_id: 'doc-2', partial_update: false, metadata_list: [{ ...title, value: null }] },
      { document_id: 'doc-3', partial_update: false, metadata_list: [] },
    ])
  })

  it('updates only selected documents when selectedDocumentIds is provided', async () => {
    const { result } = setup({ selectedDocumentIds: ['doc-1'] })
    await act(async () => result.current.showEditModal())
    await act(async () => result.current.handleSave(result.current.originalList, [added], false))
    expect(save).toHaveBeenCalledWith({
      params: { dataset_id: 'ds-1' },
      body: {
        operation_data: [
          {
            document_id: 'doc-1',
            partial_update: false,
            metadata_list: [title, score, added],
          },
        ],
      },
    })
  })

  it('does not save selected documents before their editing session is ready', async () => {
    const { result } = setup({ selectedDocumentIds: ['doc-1', 'doc-not-in-list'] })
    await act(async () => result.current.handleSave([], [], false))
    expect(save).not.toHaveBeenCalled()
  })

  it('keeps the editor open and avoids refreshing after a failed save', async () => {
    save.mockRejectedValueOnce(new Error('Save failed'))
    const { result, onUpdate } = setup()
    await act(async () => result.current.showEditModal())
    const originalList = result.current.originalList
    await act(async () => result.current.handleSave(originalList, [], false))
    expect(result.current.isShowEditModal).toBe(true)
    expect(result.current.originalList).toEqual(originalList)
    expect(onUpdate).not.toHaveBeenCalled()
    expect(toast.success).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledWith('actionMsg.modifiedUnsuccessfully')
  })

  describe('cross-page editing sessions', () => {
    const category: MetadataItemWithValue = {
      id: 'category',
      name: 'category',
      type: DataType.string,
      value: 'Current page',
    }
    const removable: MetadataItemWithValue = {
      id: 'removable',
      name: 'removable',
      type: DataType.string,
      value: 'Remove me',
    }
    const currentPageOnly: MetadataItemWithValue = {
      id: 'current-only',
      name: 'current_only',
      type: DataType.number,
      value: 42,
    }
    const otherPageOnly: MetadataItemWithValue = {
      id: 'other-only',
      name: 'other_only',
      type: DataType.string,
      value: 'Keep me',
    }
    const otherPageDocument: GetDatasetsByDatasetIdDocumentsByDocumentIdResponse = {
      id: 'other-page',
      doc_metadata: [{ ...category, value: 'Other page' }, removable, otherPageOnly],
    }
    const crossPageProps = {
      datasetId: 'ds-1',
      docList: [document('current-page', [category, removable, currentPageOnly])],
      selectedDocumentIds: ['other-page', 'current-page'],
      onUpdate: vi.fn(),
    }

    it('waits for the other page before showing mixed values and fields absent from the current page', async () => {
      const pending = createDeferred<GetDatasetsByDatasetIdDocumentsByDocumentIdResponse>()
      getDocument.mockReturnValueOnce(pending.promise)
      const { result } = setup(crossPageProps)
      let opening: Promise<void> | undefined

      act(() => {
        opening = result.current.showEditModal()
      })

      expect(result.current.isShowEditModal).toBe(false)
      expect(save).not.toHaveBeenCalled()

      await act(async () => {
        pending.resolve(otherPageDocument)
        await opening
      })

      expect(result.current.isShowEditModal).toBe(true)
      expect(result.current.originalList).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ id: 'category', isMultipleValue: true, value: null }),
          expect.objectContaining(otherPageOnly),
        ]),
      )
    })

    it('updates and removes fields on both pages while preserving untouched metadata per document', async () => {
      getDocument.mockResolvedValueOnce(otherPageDocument)
      const { result } = setup(crossPageProps)

      await act(async () => {
        await result.current.showEditModal()
      })

      const editedList = result.current.originalList
        .filter((item) => item.id !== removable.id)
        .map((item) =>
          item.id === category.id
            ? {
                ...item,
                value: 'Updated',
                isMultipleValue: false,
                updateType: UpdateType.changeValue,
              }
            : item,
        )
      const addedField: MetadataItemWithValue = {
        id: 'added',
        name: 'added',
        type: DataType.string,
        value: 'New field',
      }

      await act(async () => {
        await result.current.handleSave(editedList, [addedField], false)
      })

      const operations = save.mock.calls[0]![0].body.operation_data
      expect(operations).toHaveLength(2)
      for (const [documentId, untouched] of [
        ['current-page', currentPageOnly],
        ['other-page', otherPageOnly],
      ] as const) {
        const operation = operations.find(
          (item: { document_id: string }) => item.document_id === documentId,
        )
        expect(operation).toEqual({
          document_id: documentId,
          metadata_list: expect.arrayContaining([
            { ...category, value: 'Updated' },
            untouched,
            addedField,
          ]),
          partial_update: false,
        })
        expect(operation.metadata_list).toHaveLength(3)
      }
    })

    it('keeps the editor closed after a metadata load failure and allows retrying', async () => {
      getDocument.mockRejectedValueOnce(new Error('Metadata unavailable'))
      const { result } = setup(crossPageProps)

      await act(async () => {
        await result.current.showEditModal()
      })

      expect(result.current.isShowEditModal).toBe(false)
      expect(save).not.toHaveBeenCalled()
      expect(toast.error).toHaveBeenCalledWith('api.actionFailed')

      getDocument.mockResolvedValueOnce(otherPageDocument)
      await act(async () => {
        await result.current.showEditModal()
      })
      expect(result.current.isShowEditModal).toBe(true)
      expect(result.current.originalList).toEqual(
        expect.arrayContaining([expect.objectContaining(otherPageOnly)]),
      )
    })

    it.each([
      { type: 'unsupported', value: 'Unsupported type' },
      { type: DataType.string, value: true },
    ])(
      'rejects unsupported server metadata ($type, $value) without allowing edits',
      async (field) => {
        getDocument.mockResolvedValueOnce({
          id: 'other-page',
          doc_metadata: [{ ...otherPageOnly, ...field }],
        })
        const { result } = setup(crossPageProps)

        await act(async () => {
          await result.current.showEditModal()
        })
        await act(async () => {
          await result.current.handleSave([], [], false)
        })

        expect(result.current.isShowEditModal).toBe(false)
        expect(result.current.isLoadingMetadata).toBe(false)
        expect(save).not.toHaveBeenCalled()
        expect(toast.error).toHaveBeenCalledExactlyOnceWith('api.actionFailed')
      },
    )

    it('stops queued metadata requests when loading is cancelled without reporting an error', async () => {
      const pending = createDeferred<GetDatasetsByDatasetIdDocumentsByDocumentIdResponse>()
      getDocument.mockReturnValue(pending.promise)
      const { result } = setup({
        ...crossPageProps,
        docList: [],
        selectedDocumentIds: ['doc-1', 'doc-2', 'doc-3', 'doc-4', 'doc-5', 'doc-6'],
      })
      let opening: Promise<void> | undefined
      act(() => {
        opening = result.current.showEditModal()
      })
      await waitFor(() => expect(getDocument).toHaveBeenCalledTimes(4))

      act(() => result.current.hideEditModal())
      await act(async () => {
        pending.resolve(otherPageDocument)
        await opening
      })

      expect(getDocument).toHaveBeenCalledTimes(4)
      expect(result.current.isShowEditModal).toBe(false)
      expect(result.current.isLoadingMetadata).toBe(false)
      expect(save).not.toHaveBeenCalled()
      expect(toast.error).not.toHaveBeenCalled()
    })

    it('loads fresh metadata when the editing session is reopened', async () => {
      getDocument.mockResolvedValueOnce(otherPageDocument)
      const { result } = setup(crossPageProps)

      await act(async () => {
        await result.current.showEditModal()
      })
      expect(result.current.originalList).toEqual(
        expect.arrayContaining([expect.objectContaining(otherPageOnly)]),
      )

      act(() => result.current.hideEditModal())
      getDocument.mockResolvedValueOnce({
        ...otherPageDocument,
        doc_metadata: [{ ...otherPageOnly, value: 'Changed since closing' }],
      })
      await act(async () => {
        await result.current.showEditModal()
      })

      expect(result.current.originalList).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ ...otherPageOnly, value: 'Changed since closing' }),
        ]),
      )
    })

    it('does not close a newer editing session when an earlier save finishes', async () => {
      getDocument.mockResolvedValueOnce(otherPageDocument)
      const { result } = setup(crossPageProps)
      await act(async () => {
        await result.current.showEditModal()
      })

      const pendingSave = createDeferred<{ result: 'success' }>()
      save.mockReturnValueOnce(pendingSave.promise)
      let saving: Promise<void> | undefined
      act(() => {
        saving = result.current.handleSave(result.current.originalList, [], false)
      })
      act(() => result.current.hideEditModal())
      getDocument.mockResolvedValueOnce(otherPageDocument)
      await act(async () => {
        await result.current.showEditModal()
      })
      expect(result.current.isShowEditModal).toBe(true)

      await act(async () => {
        pendingSave.resolve({ result: 'success' })
        await saving
      })

      expect(result.current.isShowEditModal).toBe(true)
    })

    it('discards an in-flight editing session when switching datasets', async () => {
      const pending = createDeferred<GetDatasetsByDatasetIdDocumentsByDocumentIdResponse>()
      getDocument.mockReturnValueOnce(pending.promise)
      let props = crossPageProps
      const { result, rerender } = renderHook(() => useBatchEditDocumentMetadata(props))
      let opening: Promise<void> | undefined
      act(() => {
        opening = result.current.showEditModal()
      })

      props = { ...crossPageProps, datasetId: 'another-dataset' }
      rerender()
      await act(async () => {
        pending.resolve(otherPageDocument)
        await opening
      })

      props = crossPageProps
      rerender()
      expect(result.current.isShowEditModal).toBe(false)
      expect(result.current.isLoadingMetadata).toBe(false)
      expect(save).not.toHaveBeenCalled()
    })

    it('does not revive an old editing session after switching away and back to its dataset', async () => {
      getDocument.mockResolvedValueOnce(otherPageDocument)
      let props = crossPageProps
      const { result, rerender } = renderHook(() => useBatchEditDocumentMetadata(props))
      await act(async () => {
        await result.current.showEditModal()
      })
      expect(result.current.isShowEditModal).toBe(true)

      props = { ...crossPageProps, datasetId: 'another-dataset' }
      rerender()
      props = crossPageProps
      rerender()

      expect(result.current.isShowEditModal).toBe(false)
      expect(result.current.isLoadingMetadata).toBe(false)
    })

    it('ignores a repeated open action and edits each selected document once', async () => {
      const pending = createDeferred<GetDatasetsByDatasetIdDocumentsByDocumentIdResponse>()
      getDocument.mockReturnValueOnce(pending.promise)
      const { result } = setup({
        ...crossPageProps,
        selectedDocumentIds: ['other-page', 'current-page', 'other-page'],
      })
      let opening: Promise<void> | undefined
      await act(async () => {
        opening = result.current.showEditModal()
        await result.current.showEditModal()
      })
      expect(result.current.isShowEditModal).toBe(false)

      await act(async () => {
        pending.resolve(otherPageDocument)
        await opening
      })
      expect(result.current.documentCount).toBe(2)
      expect(getDocument).toHaveBeenCalledTimes(1)
      await act(async () => {
        await result.current.handleSave(result.current.originalList, [], false)
      })
      expect(save.mock.calls[0]![0].body.operation_data).toHaveLength(2)
    })

    it('does not reopen the editor when a cancelled metadata request finishes', async () => {
      const pending = createDeferred<GetDatasetsByDatasetIdDocumentsByDocumentIdResponse>()
      getDocument.mockReturnValueOnce(pending.promise)
      const { result } = setup(crossPageProps)
      let opening: Promise<void> | undefined

      act(() => {
        opening = result.current.showEditModal()
      })
      await waitFor(() => expect(getDocument).toHaveBeenCalledOnce())
      act(() => result.current.hideEditModal())
      await act(async () => {
        pending.resolve(otherPageDocument)
        await opening
      })

      expect(result.current.isShowEditModal).toBe(false)
      expect(result.current.isLoadingMetadata).toBe(false)
      expect(toast.error).not.toHaveBeenCalled()
      expect(save).not.toHaveBeenCalled()
    })
  })
})
