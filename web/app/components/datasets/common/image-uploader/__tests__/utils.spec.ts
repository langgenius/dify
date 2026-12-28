// @vitest-environment node

import type { FileEntity } from '../types'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import {
  DEFAULT_IMAGE_FILE_BATCH_LIMIT,
  DEFAULT_IMAGE_FILE_SIZE_LIMIT,
  DEFAULT_SINGLE_CHUNK_ATTACHMENT_LIMIT,
} from '../constants'
import { fileIsUploaded, getFileType, getFileUploadConfig } from '../utils'

describe('image uploader utilities', () => {
  it.each([
    ['image.png', 'png'],
    ['archive.tar.gz', 'gz'],
    ['README', 'README'],
  ])('extracts the last extension from %s', (name, extension) => {
    expect(getFileType(new File([], name))).toBe(extension)
  })

  it.each([
    { uploadedId: 'server-id', progress: 50, uploaded: true },
    { uploadedId: undefined, progress: 100, uploaded: true },
    { uploadedId: undefined, progress: 50, uploaded: false },
  ])(
    'recognizes uploaded files for $uploadedId at $progress percent',
    ({ uploadedId, progress, uploaded }) => {
      const file: FileEntity = {
        id: 'file-1',
        name: 'image.png',
        mimeType: 'image/png',
        extension: 'png',
        size: 1024,
        uploadedId,
        progress,
      }
      expect(Boolean(fileIsUploaded(file))).toBe(uploaded)
    },
  )

  it('uses upload defaults before configuration is available', () => {
    expect(getFileUploadConfig(undefined)).toEqual({
      imageFileSizeLimit: DEFAULT_IMAGE_FILE_SIZE_LIMIT,
      imageFileBatchLimit: DEFAULT_IMAGE_FILE_BATCH_LIMIT,
      singleChunkAttachmentLimit: DEFAULT_SINGLE_CHUNK_ATTACHMENT_LIMIT,
    })
  })

  it('uses configured limits and falls back independently for unset limits', () => {
    expect(
      getFileUploadConfig(
        createFileUploadConfigFixture({
          image_file_batch_limit: 20,
          single_chunk_attachment_limit: 0,
          attachment_image_file_size_limit: 5,
        }),
      ),
    ).toEqual({
      imageFileSizeLimit: 5,
      imageFileBatchLimit: 20,
      singleChunkAttachmentLimit: DEFAULT_SINGLE_CHUNK_ATTACHMENT_LIMIT,
    })
  })
})
