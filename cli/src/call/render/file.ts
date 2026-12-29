import type { Renderer } from './index'
import { writeFile } from 'node:fs/promises'
import { join, posix } from 'node:path'
import { CALL_FLAG } from '@/call/flags'
import { unpackInto } from '@/call/unpack'
import { BaseError, unknownError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { renderJson } from './object'

const CONTENT_DISPOSITION_HEADER = 'content-disposition'
const CONTENT_TYPE_HEADER = 'content-type'
const UNKNOWN_EXTENSION = 'bin'
const ZIP_MEDIA_TYPE = 'application/zip'
const EEXIST = 'EEXIST'
// A name the server picked never replaces a file; a path the caller named does.
const CREATE_ONLY = 'wx'
const CREATE_OR_REPLACE = 'w'

const EXTENSIONS: Readonly<Record<string, string>> = {
  'application/json': 'json',
  'application/x-yaml': 'yaml',
  'application/yaml': 'yaml',
  'text/yaml': 'yaml',
  'text/csv': 'csv',
  'text/plain': 'txt',
  [ZIP_MEDIA_TYPE]: 'zip',
  'application/pdf': 'pdf',
}

const EXTENDED_FILENAME = /(?:^|;)\s*filename\*=UTF-8'[^']*'([^;]*)/i

const QUOTED_FILENAME = /filename="([^"]+)"/i
const BARE_FILENAME = /filename=([^;]+)/i
const NOT_A_FILE_NAME: readonly string[] = ['', '.', '..']

// Only the last part of the server's name is used, so the file stays in the folder.
function baseName(raw: string | undefined): string | undefined {
  if (raw === undefined) return undefined
  const name = posix.basename(raw.replaceAll('\\', '/'))
  return NOT_A_FILE_NAME.includes(name) ? undefined : name
}

function filenameFromContentDisposition(value: string | null): string | undefined {
  if (value === null) return undefined
  const extended = EXTENDED_FILENAME.exec(value)?.[1]
  if (extended !== undefined) {
    try {
      const decoded = decodeURIComponent(extended.trim())
      // An extended filename is a name, never a directory supplied by the server.
      const name = baseName(decoded)
      if (name !== undefined && !/[\u0000-\u001F\u007F\u202A-\u202E\u2066-\u2069]/.test(name))
        return name
    } catch {
      // Invalid percent escapes or UTF-8 fall back to the ordinary filename.
    }
  }
  return baseName(QUOTED_FILENAME.exec(value)?.[1] ?? BARE_FILENAME.exec(value)?.[1]?.trim())
}

function mediaTypeOf(contentType: string | null): string {
  return contentType?.split(';')[0]?.trim().toLowerCase() ?? ''
}

function extensionOf(contentType: string | null): string {
  return EXTENSIONS[mediaTypeOf(contentType)] ?? UNKNOWN_EXTENSION
}

function assertZip(contentType: string | null): void {
  if (mediaTypeOf(contentType) === ZIP_MEDIA_TYPE) return
  throw new BaseError({
    code: ErrorCode.UsageInvalidFlag,
    message: `--${CALL_FLAG.Into} unpacks a zip; this download is ${contentType ?? 'of no stated type'}`,
    hint: `pass --${CALL_FLAG.Output} <path> to save it as a file`,
  })
}

export const fileRenderer: Renderer = async (res, io, options, opId) => {
  const bytes = new Uint8Array(await res.arrayBuffer())
  const contentType = res.headers.get(CONTENT_TYPE_HEADER)
  if (options.into !== undefined) {
    assertZip(contentType)
    return renderJson(io, { path: options.into, files: await unpackInto(options.into, bytes) })
  }
  const filename =
    filenameFromContentDisposition(res.headers.get(CONTENT_DISPOSITION_HEADER)) ??
    `${opId}.${extensionOf(contentType)}`
  const path = options.output ?? join(process.cwd(), filename)
  const flag = options.output === undefined ? CREATE_ONLY : CREATE_OR_REPLACE

  try {
    await writeFile(path, bytes, { flag })
  } catch (cause) {
    if ((cause as NodeJS.ErrnoException).code === EEXIST)
      throw new BaseError({
        code: ErrorCode.UsageMissingArg,
        message: `${path} already exists; not overwriting it`,
        hint: `pass --${CALL_FLAG.Output} <path> to choose where to save it`,
        cause,
      })
    throw unknownError(`failed to write file: ${path}`, cause)
  }

  // A content type the server never sent is absent, not empty.
  const receipt: Record<string, unknown> = { path, size: bytes.byteLength }
  if (contentType !== null) receipt.content_type = contentType
  return renderJson(io, receipt)
}
