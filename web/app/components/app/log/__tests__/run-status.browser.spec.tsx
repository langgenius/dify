import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import en from '@/i18n/locales/en-US/app-log.json'
import zh from '@/i18n/locales/zh-Hans/app-log.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import ConversationList from '../list'
import { sampleConversation } from './log-export-fixtures'

vi.unmock('react-i18next')

it('prioritizes paused and failed runs in a chatflow and localizes the failure count', async () => {
  onTestFinished(guardUnexpectedFetch())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { appLog: en }, 'zh-Hans': { appLog: zh } },
    keySeparator: false,
  })
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const cases = [
    ['Review order', { paused: 1, failed: 1, partial_success: 0, success: 0 }, 'Paused', '已暂停'],
    ['Track delivery', { paused: 0, failed: 0, partial_success: 0, success: 2 }, 'Success', '成功'],
    [
      'Check stock',
      { paused: 0, failed: 0, partial_success: 1, success: 1 },
      'Partial Success',
      '部分成功',
    ],
    [
      'Return item',
      { paused: 0, failed: 1, partial_success: 1, success: 0 },
      '1 Failure',
      '1 次失败',
    ],
    [
      'Issue refund',
      { paused: 0, failed: 2, partial_success: 0, success: 0 },
      '2 Failures',
      '2 次失败',
    ],
  ] as const
  const data = cases.map(([name, status_count]) => ({
    ...sampleConversation,
    id: name,
    name,
    status_count,
  }))
  const screen = await render(
    <Providers>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <ConversationList
            appDetail={createAppDetailFixture({ mode: 'advanced-chat' })}
            logs={{ data, total: data.length, page: 1, limit: 10, has_more: false }}
            onRefresh={vi.fn()}
          />
        </I18nextProvider>
      </UrlState>
    </Providers>,
  )

  const row = (name: string) => screen.getByRole('row', { name: new RegExp(name) })
  for (const [name, , label] of cases)
    await expect.element(row(name).getByRole('cell', { name: label })).toBeVisible()
  await i18n.changeLanguage('zh-Hans')
  for (const [name, , , label] of cases)
    await expect.element(row(name).getByRole('cell', { name: label })).toBeVisible()
})
