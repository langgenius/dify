import {
  zGetAppsByAppIdExportResponse,
  zPostAppsByAppIdTextToAudioResponse,
  zPostAppsImportsBody,
} from '@dify/contracts/api/console/apps/zod.gen'
import { zPostFilesUploadBody } from '@dify/contracts/api/console/files/zod.gen'
import { zPostWorkspacesCurrentPluginUploadPkgBody } from '@dify/contracts/api/console/workspaces/zod.gen'
import {
  zPostTextToAudioBody,
  zPostTextToAudioResponse as serviceSpeech,
} from '@dify/contracts/api/service/zod.gen'
import { zPostTextToAudioResponse as webSpeech } from '@dify/contracts/api/web/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

describe('Service API speech input', () => {
  it.each([
    {},
    { user: 'x' },
    { text: '  ' },
    { message_id: 'not-a-uuid' },
    { message_id: 'bad', text: 'ok' },
  ])('rejects invalid speech commands %j', (body) => {
    expect(zPostTextToAudioBody.safeParse(body).success).toBe(false)
  })

  it('accepts nonblank text or a message UUID', () => {
    const message_id = '550e8400-e29b-41d4-a716-446655440000'
    expect(zPostTextToAudioBody.parse({ text: ' hello ' })).toEqual({ text: ' hello ' })
    expect(zPostTextToAudioBody.parse({ user: 'x', message_id })).toEqual({ user: 'x', message_id })
  })
})

describe('generated binary schemas', () => {
  it.each([
    ['console', zPostAppsByAppIdTextToAudioResponse],
    ['web', webSpeech],
    ['service', serviceSpeech],
  ] as const)('accepts only audio or null for %s speech', (_, schema) => {
    expect(schema.safeParse(new Blob(['speech'], { type: 'audio/mpeg' })).success).toBe(true)
    expect(schema.safeParse(null).success).toBe(true)
    expect(schema.safeParse({}).success).toBe(false)
  })

  it('accepts binary package imports alongside YAML import requests', () => {
    const file = new File(['PK'], 'agent.ifpkg', { type: 'application/zip' })
    expect(zPostAppsImportsBody.safeParse({ file }).success).toBe(true)
    expect(
      zPostAppsImportsBody.safeParse({ mode: 'yaml-content', yaml_content: 'kind: app' }).success,
    ).toBe(true)
    expect(zPostAppsImportsBody.safeParse({ file: 'not a binary file' }).success).toBe(false)
  })

  it('accepts both Agent archives and YAML JSON export responses', () => {
    const archive = new File(['PK'], 'agent.ifpkg', { type: 'application/zip' })
    expect(zGetAppsByAppIdExportResponse.safeParse(archive).success).toBe(true)
    expect(zGetAppsByAppIdExportResponse.safeParse({ data: 'kind: app' }).success).toBe(true)
    expect(zGetAppsByAppIdExportResponse.safeParse('kind: app').success).toBe(false)
  })

  it.each([
    ['file upload', zPostFilesUploadBody, 'file'],
    ['plugin package upload', zPostWorkspacesCurrentPluginUploadPkgBody, 'pkg'],
  ] as const)('validates %s values at runtime', (_, schema, field) => {
    const file = new File(['test'], 'test.txt', { type: 'text/plain' })

    expect(schema.safeParse({ [field]: file }).success).toBe(true)
    expect(schema.safeParse({ [field]: 123 }).success).toBe(false)
  })
})
