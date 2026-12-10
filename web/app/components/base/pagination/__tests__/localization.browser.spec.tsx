import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import en from '@/i18n/locales/en-US/common.json'
import zh from '@/i18n/locales/zh-Hans/common.json'

vi.unmock('react-i18next')

async function createI18n(language: 'en-US' | 'zh-Hans') {
  const i18n = createInstance()
  await i18n.init({
    lng: language,
    fallbackLng: 'en-US',
    defaultNS: 'common',
    ns: ['common'],
    resources: {
      'en-US': { common: en },
      'zh-Hans': { common: zh },
    },
    interpolation: { escapeValue: false },
  })
  return i18n
}

describe('Localized Pagination', () => {
  it('injects localized default labels across controls and allows caller overrides', async () => {
    const i18n = await createI18n('zh-Hans')

    const screen = await render(
      <I18nextProvider i18n={i18n}>
        <Pagination
          page={2}
          totalPages={5}
          onPageChange={vi.fn()}
          labels={{ previous: '自定义上一页' }}
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
            <PaginationPageSize value={25} options={[10, 25, 50]} onValueChange={vi.fn()} />
          </PaginationContent>
        </Pagination>
      </I18nextProvider>,
    )

    await expect.element(screen.getByRole('button', { name: '自定义上一页' })).toBeInTheDocument()
    await expect
      .element(screen.getByRole('button', { name: zh['pagination.next'] }))
      .toBeInTheDocument()
    await expect
      .element(screen.getByRole('radiogroup', { name: zh['pagination.perPage'] }))
      .toBeInTheDocument()
    await expect.element(screen.getByText(zh['pagination.perPage'])).toBeInTheDocument()

    const expectedEditLabel = zh['pagination.editPageNumber']
      .replace('{{page}}', '2')
      .replace('{{totalPages}}', '5')
    await screen.getByRole('button', { name: expectedEditLabel }).click()
    await expect
      .element(screen.getByRole('textbox', { name: zh['pagination.pageNumber'] }))
      .toBeInTheDocument()
  })
})
