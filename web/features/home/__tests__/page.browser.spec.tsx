import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import explore from '@/i18n/locales/en-US/explore.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createStepByStepTourService } from '@/test/fixtures/onboarding'
import { HomePage } from '../page'

vi.unmock('react-i18next')

const createTemplate = (name: string): RecommendedAppResponse => ({
  app_id: name,
  app: { id: name, name, icon_url: null },
  can_trial: false,
  categories: ['Writing'],
})
const templates = (...names: string[]) => ({
  categories: ['Writing'],
  recommended_apps: names.map(createTemplate),
})

const fake = setupFakeApi(() => ({
  console: {
    apps: { recent: { get: () => ({ data: [] }) } },
    explore: { apps: { get: () => templates('Alpha', 'Beta') } },
    onboarding: {
      stepByStepTour: { state: { get: () => createStepByStepTourService().state } },
    },
  },
}))

it('keeps the template search when the interface language changes', async () => {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { explore }, 'pt-BR': { explore } },
  })
  const { wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { enable_learn_app: false },
  })
  await render(
    <Providers>
      <I18nextProvider i18n={i18n}>
        <NuqsTestingAdapter>
          <HomePage />
        </NuqsTestingAdapter>
      </I18nextProvider>
    </Providers>,
  )

  const search = page.getByRole('searchbox')
  await search.fill('Alpha')
  await expect.element(page.getByText('Beta')).not.toBeInTheDocument()

  const translated = hold(fake.console.explore.apps.get)
  await i18n.changeLanguage('pt-BR')
  await translated.arrived
  await expect.element(search).not.toBeInTheDocument()
  translated.resolve(templates('Alpha traduzido', 'Beta traduzido'))

  await expect.element(page.getByText('Alpha traduzido')).toBeVisible()
  await expect.element(search).toHaveValue('Alpha')
  await expect.element(page.getByText('Beta traduzido')).not.toBeInTheDocument()
})
