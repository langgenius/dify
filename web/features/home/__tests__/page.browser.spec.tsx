import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import {
  LEARN_DIFY_COUNT_STORAGE_KEY,
  LEARN_DIFY_HIDDEN_STORAGE_KEY,
} from '@/app/components/explore/learn-dify/storage'
import explore from '@/i18n/locales/en-US/explore.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createStepByStepTourService } from '@/test/fixtures/onboarding'
import { render } from '@/test/render-with-router'
import { HomePage } from '../page'
import { homeRecentAppsQueryOptions } from '../queries'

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

const lessons = {
  recommended_apps: ['Lesson 1', 'Lesson 2', 'Lesson 3', 'Lesson 4'].map(createTemplate),
}

const fake = setupFakeApi(() => ({
  console: {
    apps: { recent: { get: () => ({ data: [] }) } },
    explore: { apps: { get: () => templates('Alpha', 'Beta'), learnDify: { get: () => lessons } } },
    onboarding: {
      stepByStepTour: { state: { get: () => createStepByStepTourService().state } },
    },
  },
}))

beforeEach(() => {
  localStorage.clear()
})

async function renderHome({ enableLearnApp = false } = {}) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { explore }, 'pt-BR': { explore } },
  })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { enable_learn_app: enableLearnApp },
  })
  const renderPage = () =>
    render(
      <Providers>
        <I18nextProvider i18n={i18n}>
          <NuqsTestingAdapter>
            <HomePage />
          </NuqsTestingAdapter>
        </I18nextProvider>
      </Providers>,
    )
  return { i18n, queryClient, renderPage }
}

const templatesHeading = () => page.getByRole('heading', { name: explore['apps.title'] })
const lessonsRegion = () => page.getByRole('region', { name: explore['learnDify.title'] })

it('keeps the template search when the interface language changes', async () => {
  const { i18n, renderPage } = await renderHome()
  await renderPage()

  const search = page.getByRole('searchbox')
  await search.fill('Alpha')
  await expect.element(page.getByText('Beta')).not.toBeInTheDocument()

  const translated = hold(fake.console.explore.apps.get)
  await i18n.changeLanguage('pt-BR')
  await translated.arrived
  await expect.element(page.getByRole('status')).toBeVisible()
  // The workspace has no recent apps, which the page already knows.
  await expect
    .element(page.getByRole('heading', { name: explore['continueWork.title'] }))
    .not.toBeInTheDocument()
  translated.resolve(templates('Alpha traduzido', 'Beta traduzido'))

  await expect.element(page.getByText('Alpha traduzido')).toBeVisible()
  await expect.element(search).toHaveValue('Alpha')
  await expect.element(page.getByText('Beta traduzido')).not.toBeInTheDocument()
})

it.each([
  { width: 1440, count: 4 },
  { width: 1000, count: 4 },
  { width: 1440, count: 0 },
])(
  'keeps the place of the $count lessons of the last visit at $width pixels',
  async ({ width, count }) => {
    await page.viewport(width, 900)
    localStorage.setItem(LEARN_DIFY_COUNT_STORAGE_KEY, String(count))
    // Without recent apps, whose place would be given up when the content arrives.
    const { queryClient, renderPage } = await renderHome({ enableLearnApp: true })
    queryClient.setQueryData(homeRecentAppsQueryOptions().queryKey, { data: [] })
    const pendingLessons = hold(fake.console.explore.apps.learnDify.get)
    await renderPage()
    await pendingLessons.arrived
    const placeholderTop = templatesHeading().element().getBoundingClientRect().top

    // The page does not wait for the lessons.
    await expect.element(page.getByText('Alpha')).toBeVisible()
    expect(templatesHeading().element().getBoundingClientRect().top).toBeCloseTo(placeholderTop, 0)

    pendingLessons.resolve({ recommended_apps: lessons.recommended_apps.slice(0, count) })

    await expect.poll(() => document.querySelector('section[aria-busy="true"]')).toBeNull()
    expect(page.getByRole('heading', { name: /^Lesson/ }).elements()).toHaveLength(count)
    expect(templatesHeading().element().getBoundingClientRect().top).toBeCloseTo(placeholderTop, 0)
  },
)

it('remembers how many lessons to keep a place for', async () => {
  const { renderPage } = await renderHome({ enableLearnApp: true })
  await renderPage()

  await expect.element(page.getByRole('heading', { name: 'Lesson 4' })).toBeVisible()
  expect(localStorage.getItem(LEARN_DIFY_COUNT_STORAGE_KEY)).toBe('4')
})

it('does not request or keep a place for lessons the user has hidden', async () => {
  localStorage.setItem(LEARN_DIFY_HIDDEN_STORAGE_KEY, 'true')
  const pendingTemplates = hold(fake.console.explore.apps.get)
  const { renderPage } = await renderHome({ enableLearnApp: true })
  await renderPage()
  await pendingTemplates.arrived
  await expect.element(page.getByRole('status')).toBeVisible()
  await expect.element(lessonsRegion()).not.toBeInTheDocument()

  pendingTemplates.resolve(templates('Alpha'))

  await expect.element(page.getByText('Alpha')).toBeVisible()
  expect(fake.console.explore.apps.learnDify.get).not.toHaveBeenCalled()
})
