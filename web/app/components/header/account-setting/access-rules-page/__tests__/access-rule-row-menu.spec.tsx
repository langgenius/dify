import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import AccessRuleRowMenu from '../access-rule-row-menu'

const mocks = vi.hoisted(() => ({ locale: 'en-US', request: vi.fn() }))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: mocks.request,
}))
vi.mock('@/context/i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/context/i18n')>()),
  useLocale: () => mocks.locale,
}))

describe('AccessRuleRowMenu', () => {
  it.each([
    { locale: 'ja-JP', language: 'ja' },
    { locale: 'zh-Hans', language: 'zh' },
    { locale: 'en-US', language: 'en' },
    { locale: 'fr-FR', language: 'en' },
  ])(
    'copies a permission set in $language when viewing in $locale',
    async ({ locale, language }) => {
      const sent: Request[] = []
      mocks.locale = locale
      mocks.request.mockImplementation(
        async (_url: string, _init: RequestInit, options: { request: Request }) => {
          sent.push(options.request)
          return Response.json(createAccessPolicyFixture({ id: 'copied-rule' }), { status: 201 })
        },
      )
      renderWithConsoleQuery(
        <AccessRuleRowMenu
          rule={createAccessPolicyFixture({ id: 'built-in-rule', is_builtin: true })}
        />,
      )

      await userEvent.click(screen.getByRole('button', { name: 'common.operation.moreActions' }))
      await userEvent.click(
        screen.getByRole('menuitem', { name: 'permission.common.duplicateAction' }),
      )

      await waitFor(() => expect(sent.filter((req) => req.method === 'POST')).toHaveLength(1))
      const url = new URL(sent.find((req) => req.method === 'POST')!.url)
      expect(url.pathname).toMatch(/\/access-policies\/built-in-rule\/copy$/)
      expect(url.search).toBe(`?language=${language}`)
    },
  )
})
