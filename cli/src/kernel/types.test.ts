import type { ServiceOf } from './plugin'
import { expect, expectTypeOf, it } from 'vite-plus/test'
import { definePlugin } from './plugin'

const env = definePlugin({ name: 'env', needs: [], build: () => ({ home: '/tmp' }) })
const session = definePlugin({
  name: 'session',
  needs: [env],
  build: async (ctx) => {
    const envService = await ctx.get(env)
    expectTypeOf(envService).toEqualTypeOf<{ home: string }>()
    return { dir: envService.home }
  },
})
const token = definePlugin({
  name: 'token',
  needs: [session],
  build: async (ctx) => {
    const s = await ctx.get(session)
    // @ts-expect-error env is not in needs
    await ctx.get(env)
    return { where: s.dir }
  },
})

it('preserves dependency-scoped plugin service inference', () => {
  expectTypeOf<ServiceOf<typeof env>>().toEqualTypeOf<{ home: string }>()
  expectTypeOf<ServiceOf<typeof session>>().toEqualTypeOf<{ dir: string }>()
  expectTypeOf<ServiceOf<typeof token>>().toEqualTypeOf<{ where: string }>()
  expect(token.needs).toEqual([session])
})
