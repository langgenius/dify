import type { ModelProvider } from '../../declarations'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { createEvent, fireEvent, screen } from '@testing-library/react'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createCredentialProvider } from '../../__tests__/credential-test-env'
import { CredentialFooter } from '../footer'

const locale = vi.hoisted(() => ({ current: 'en-US' }))
vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: () => locale.current,
}))

function renderFooter(help: unknown) {
  renderWithConsoleQuery(
    <Dialog defaultOpen>
      <DialogContent>
        <CredentialFooter
          payload={{
            type: 'provider-credential',
            provider: createCredentialProvider({ help: help as ModelProvider['help'] }),
          }}
        />
      </DialogContent>
    </Dialog>,
  )
}

beforeEach(() => {
  locale.current = 'en-US'
})

it('shows no help link when the provider has no help', () => {
  renderFooter(undefined)
  expect(screen.getByRole('button', { name: 'common.operation.save' })).toBeInTheDocument()
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
})

it.each([
  {
    case: 'the localized url when there is no title',
    help: { url: { zh_Hans: 'https://example.cn', en_US: 'https://example.com' } },
    name: 'https://example.cn',
    href: 'https://example.cn',
  },
  {
    case: 'the English url when the locale has none',
    help: { url: { en_US: 'https://example.com' } },
    name: 'https://example.com',
    href: 'https://example.com',
  },
])('labels the help link with $case', ({ help, name, href }) => {
  locale.current = 'zh-Hans'
  renderFooter(help)
  expect(
    screen.getByRole('link', { name: `${name} common.operation.opensInNewTab` }),
  ).toHaveAttribute('href', href)
})

it('does not navigate from a help title without a url', () => {
  locale.current = 'zh-Hans'
  renderFooter({ title: { en_US: 'English Help' } })
  const link = screen.getByText('English Help').closest('a')!
  const click = createEvent.click(link)
  fireEvent(link, click)
  expect(click.defaultPrevented).toBe(true)
})
