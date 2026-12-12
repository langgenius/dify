import { afterEach, expect, it } from 'vite-plus/test'
import { Context } from '@/kernel/context'
import { env } from './index'

const saved = { ...process.env }
afterEach(() => {
  process.env = { ...saved }
})

it('reads and validates DIFY_* variables into a frozen object', async () => {
  process.env.DIFY_SERVER = 'https://dify.example'
  process.env.DIFY_TOKEN = 'dfoa_x'
  process.env.DIFY_CONFIG_DIR = '/tmp/cfg'
  const e = await new Context().get(env)
  expect(e.server).toBe('https://dify.example')
  expect(e.configDir).toBe('/tmp/cfg')
  expect(Object.isFrozen(e)).toBe(true)
})

it('accepts valid http+unix DIFY_SERVER URLs', async () => {
  process.env.DIFY_SERVER = 'http+unix://%2Fvar%2Frun%2Fproxy.sock/difyctl'
  process.env.DIFY_TOKEN = 'tunnel_token'
  const e = await new Context().get(env)
  expect(e.server).toBe('http+unix://%2Fvar%2Frun%2Fproxy.sock/difyctl')
  expect(e.token).toBe('tunnel_token')
})

it('rejects malformed http+unix DIFY_SERVER URLs', async () => {
  process.env.DIFY_SERVER = 'http+unix://relative.sock/difyctl'
  await expect(new Context().get(env)).rejects.toMatchObject({ code: 'usage_invalid_flag' })
})

it('rejects a token without a server with exit 2', async () => {
  delete process.env.DIFY_SERVER
  process.env.DIFY_TOKEN = 'dfoa_x'
  await expect(new Context().get(env)).rejects.toMatchObject({ code: 'usage_invalid_flag' })
})

it('names the rename when the v1 DIFY_HOST stands in for DIFY_SERVER', async () => {
  delete process.env.DIFY_SERVER
  process.env.DIFY_HOST = 'https://dify.example'
  process.env.DIFY_TOKEN = 'dfoa_x'
  await expect(new Context().get(env)).rejects.toMatchObject({
    code: 'usage_invalid_flag',
    message: 'DIFY_TOKEN requires DIFY_SERVER to be set',
    hint: 'DIFY_HOST was renamed to DIFY_SERVER; set DIFY_SERVER instead',
  })
})

it('rejects a non-http server url', async () => {
  process.env.DIFY_SERVER = 'ftp://x'
  await expect(new Context().get(env)).rejects.toMatchObject({ code: 'usage_invalid_flag' })
})
