import { render, screen } from '@testing-library/react'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import agentRoster from '@/i18n/locales/de-DE/agent-roster.json'
import { RunTokenCount } from '../token-count'

vi.mock('react-i18next', async (importOriginal) => importOriginal())

it('uses the locale for external run tokens and preserves unknown and zero values', async () => {
  const i18n = createInstance()
  await i18n.init({
    lng: 'de-DE',
    resources: { 'de-DE': { agentRoster } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const renderTokens = (tokens?: number) => (
    <I18nextProvider i18n={i18n}>
      <RunTokenCount tokens={tokens} preserveUnknownTokens />
    </I18nextProvider>
  )
  const { rerender } = render(renderTokens())
  expect(screen.getByText(agentRoster['external.overview.testRun.notProvided'])).toBeInTheDocument()

  rerender(renderTokens(0))
  expect(screen.getByText('0 Tokens')).toBeInTheDocument()

  rerender(renderTokens(12_345))
  expect(screen.getByText('12.345 Tokens')).toBeInTheDocument()
})
