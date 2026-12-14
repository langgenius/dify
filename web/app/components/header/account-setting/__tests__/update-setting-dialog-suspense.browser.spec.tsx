import type { Resource } from 'i18next'
import type { AutoUpdateConfig } from '@/app/components/plugins/reference-setting-modal/auto-update-setting/types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { Suspense } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  AUTO_UPDATE_MODE,
  AUTO_UPDATE_STRATEGY,
} from '@/app/components/plugins/reference-setting-modal/auto-update-setting/types'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { I18nClientProvider } from '@/app/components/provider/i18n'
import commonTranslations from '@/i18n/locales/en-US/common.json'
import pluginTagsTranslations from '@/i18n/locales/en-US/plugin-tags.json'
import pluginTranslations from '@/i18n/locales/en-US/plugin.json'
import timeTranslations from '@/i18n/locales/en-US/time.json'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { UpdateSettingDialog } from '../update-setting-dialog'

vi.unmock('react-i18next')
const mocks = vi.hoisted(() => ({ loadResource: vi.fn() }))
// boundary: defer the external translation load while keeping i18next and its consumers real.
vi.mock('@/i18n/load-resource', () => ({ loadI18nResource: mocks.loadResource }))

const initialResources: Resource = {
  'en-US': {
    common: commonTranslations,
    plugin: pluginTranslations,
  },
}

const defaultAutoUpgrade: AutoUpdateConfig = {
  strategy_setting: AUTO_UPDATE_STRATEGY.latest,
  upgrade_time_of_day: 0,
  upgrade_mode: AUTO_UPDATE_MODE.exclude,
  include_plugins: [],
  exclude_plugins: [],
}

let currentAutoUpgrade: AutoUpdateConfig = defaultAutoUpgrade

setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          autoUpgrade: {
            fetch: {
              get: () => ({
                category: PluginCategoryEnum.model,
                auto_upgrade: currentAutoUpgrade,
              }),
            },
          },
          list: {
            get: () => ({
              plugins: [],
              total: 0,
            }),
          },
        },
      },
    },
  },
}))

function deferNamespace(namespace: string, resource: Record<string, string>) {
  let finishLoading!: () => void
  let requested!: () => void
  const started = new Promise<void>((resolve) => {
    requested = resolve
  })
  const pending = new Promise<void>((resolve) => {
    finishLoading = resolve
  })
  mocks.loadResource.mockImplementation(async (_locale: string, name: string) => {
    if (name === namespace) {
      requested()
      await pending
      return { default: resource }
    }
    if (name === 'time') return { default: timeTranslations }
    if (name === 'pluginTags') return { default: pluginTagsTranslations }
    return { default: {} }
  })
  return { started, finishLoading }
}

function renderDialogInsidePageSuspense() {
  const queryClient = createConsoleQueryClient()
  const { wrapper: Wrapper } = createConsoleQueryWrapper({ queryClient })
  return render(
    <Wrapper>
      <I18nClientProvider locale="en-US" resource={structuredClone(initialResources)}>
        <NuqsTestingAdapter>
          <Suspense fallback={null}>
            <div>
              <p>Integrations background content</p>
              <UpdateSettingDialog category={PluginCategoryEnum.model} />
            </div>
          </Suspense>
        </NuqsTestingAdapter>
      </I18nClientProvider>
    </Wrapper>,
  )
}

beforeEach(() => {
  currentAutoUpgrade = defaultAutoUpgrade
  mocks.loadResource.mockImplementation(async (_locale: string, name: string) => {
    if (name === 'time') return { default: timeTranslations }
    if (name === 'pluginTags') return { default: pluginTagsTranslations }
    return { default: {} }
  })
})

it('keeps the background page visible while the time namespace loads on dialog open', async () => {
  const timeNamespace = deferNamespace('time', timeTranslations)
  await renderDialogInsidePageSuspense()

  const trigger = page.getByRole('button', {
    name: `${pluginTranslations['autoUpdate.autoUpdate']} ${pluginTranslations['autoUpdate.strategy.latest.name']}`,
  })
  await expect.element(trigger).toBeVisible()
  await expect.element(page.getByText('Integrations background content')).toBeVisible()

  await userEvent.click(trigger)
  await timeNamespace.started

  await expect.element(page.getByText('Integrations background content')).toBeVisible()
  await expect
    .element(
      page.getByRole('dialog', { name: pluginTranslations['autoUpdate.autoUpdateSettings'] }),
    )
    .toBeVisible()
  await expect.element(page.getByRole('status')).toMatchTextContent(commonTranslations.loading)

  timeNamespace.finishLoading()

  await expect
    .element(
      page.getByRole('radio', { name: pluginTranslations['autoUpdate.strategy.latest.name'] }),
    )
    .toBeChecked()
  await expect
    .element(page.getByRole('button', { name: commonTranslations['operation.save'] }))
    .toBeVisible()
})

it('keeps the auto-update form visible while the pluginTags namespace loads on tool picker open', async () => {
  const pluginTagsNamespace = deferNamespace('pluginTags', pluginTagsTranslations)
  await renderDialogInsidePageSuspense()

  const trigger = page.getByRole('button', {
    name: `${pluginTranslations['autoUpdate.autoUpdate']} ${pluginTranslations['autoUpdate.strategy.latest.name']}`,
  })
  await expect.element(trigger).toBeVisible()

  await userEvent.click(trigger)
  const selectButton = page.getByRole('button', {
    name: pluginTranslations['autoUpdate.operation.select'],
  })
  await expect.element(selectButton).toBeVisible()

  await userEvent.click(selectButton)
  await pluginTagsNamespace.started

  await expect.element(page.getByText('Integrations background content')).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: commonTranslations['operation.save'] }))
    .toBeVisible()

  pluginTagsNamespace.finishLoading()

  await expect
    .element(page.getByRole('searchbox', { name: pluginTranslations.searchTools }))
    .toBeVisible()
})
