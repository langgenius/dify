import { describe, expect, it, vi } from 'vite-plus/test'
import { generateMetadata } from '../page'

vi.mock('server-only', () => ({}))

describe('Skills route metadata', () => {
  it('provides the localized document title for the Skills route', async () => {
    await expect(generateMetadata()).resolves.toMatchObject({ title: 'Skills' })
  })
})
