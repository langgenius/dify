import { createInstance } from 'i18next'
import { Suspense } from 'react'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import modelProvider from '@/i18n/locales/en-US/model-provider.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import {
  createCatalogModelFixture,
  createDefaultModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { SystemModelDialog } from '../dialog'
import { systemModelDialog } from '../handle'

vi.unmock('react-i18next')

const catalog = [
  createModelCatalogFixture({
    models: [createCatalogModelFixture({ model: 'gpt-4', label: { en_US: 'GPT-4' } })],
  }),
]

setupFakeApi({
  console: {
    workspaces: {
      current: {
        defaultModel: {
          get: ({ query: { model_type } }) => ({
            data: model_type === 'llm' ? createDefaultModelFixture() : null,
          }),
          post: () => ({ result: 'success' }),
        },
        models: {
          modelTypes: {
            byModelType: {
              get: ({ params: { model_type } }) => ({
                data: catalog
                  .map((provider) => ({
                    ...provider,
                    models: provider.models.filter((model) => model.model_type === model_type),
                  }))
                  .filter((provider) => provider.models.length > 0),
              }),
            },
          },
        },
      },
    },
  },
})

function createDeferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

async function createDeferredI18n({
  preloadCommon,
  commonBundle,
  modelProviderBundle,
  pluginBundle,
}: {
  preloadCommon: boolean
  commonBundle?: Promise<typeof common>
  modelProviderBundle: Promise<typeof modelProvider>
  pluginBundle: Promise<typeof plugin>
}) {
  const i18n = createInstance()
  i18n.use(initReactI18next).use({
    type: 'backend' as const,
    read(
      _language: string,
      namespace: string,
      callback: (err: Error | null, data?: unknown) => void,
    ) {
      if (namespace === 'common') {
        if (commonBundle) {
          void commonBundle.then((bundle) => callback(null, bundle))
          return
        }
        callback(null, common)
        return
      }
      if (namespace === 'modelProvider') {
        void modelProviderBundle.then((bundle) => callback(null, bundle))
        return
      }
      if (namespace === 'plugin') {
        void pluginBundle.then((bundle) => callback(null, bundle))
        return
      }
      callback(null, {})
    },
  })

  await i18n.init({
    lng: 'en-US',
    load: 'currentOnly',
    fallbackLng: 'en-US',
    ns: preloadCommon ? ['common'] : [],
    keySeparator: false,
    fallbackNS: false,
    react: { useSuspense: true },
  })
  return i18n
}

async function renderDialogWithI18n(i18n: ReturnType<typeof createInstance>) {
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['plugin.model_config'],
  })
  onTestFinished(() => queryClient.clear())
  seedModelProviderQueries(queryClient, catalog)
  const { wrapper: UrlState } = createNuqsTestWrapper()
  return render(
    <UrlState>
      <I18nextProvider i18n={i18n}>
        <ConsoleProvider>
          <Suspense fallback={<div>Outer Suspense fallback</div>}>
            <SystemModelDialog />
          </Suspense>
        </ConsoleProvider>
      </I18nextProvider>
    </UrlState>,
  )
}

it('keeps the outer Suspense boundary intact and renders Cancel/Save footer while modelProvider and plugin load', async () => {
  const modelProviderBundle = createDeferred<typeof modelProvider>()
  const pluginBundle = createDeferred<typeof plugin>()
  const i18n = await createDeferredI18n({
    preloadCommon: true,
    modelProviderBundle: modelProviderBundle.promise,
    pluginBundle: pluginBundle.promise,
  })

  const screen = await renderDialogWithI18n(i18n)
  systemModelDialog.open(null)

  const dialog = page.getByRole('dialog')
  await expect.element(dialog).toBeVisible()
  await expect.element(screen.getByText('Outer Suspense fallback')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('status', { name: 'Loading' })).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'Cancel' })).toBeEnabled()
  await expect.element(dialog.getByRole('button', { name: 'Save' })).toBeDisabled()

  modelProviderBundle.resolve(modelProvider)
  await expect.element(page.getByRole('dialog', { name: 'Default Model Settings' })).toBeVisible()
  await expect.element(screen.getByText('Outer Suspense fallback')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('button', { name: 'Save' })).toBeDisabled()

  pluginBundle.resolve(plugin)
  await expect
    .element(dialog.getByRole('button', { name: 'System Reasoning Model GPT-4' }))
    .toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'Save' })).toBeEnabled()
  await expect.element(screen.getByText('Outer Suspense fallback')).not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
})

it('does not leak Suspense when common is also pending and allows canceling during Suspense fallback', async () => {
  const commonBundle = createDeferred<typeof common>()
  const modelProviderBundle = createDeferred<typeof modelProvider>()
  const pluginBundle = createDeferred<typeof plugin>()
  const i18n = await createDeferredI18n({
    preloadCommon: false,
    commonBundle: commonBundle.promise,
    modelProviderBundle: modelProviderBundle.promise,
    pluginBundle: pluginBundle.promise,
  })

  const screen = await renderDialogWithI18n(i18n)
  systemModelDialog.open(null)

  const dialog = page.getByRole('dialog')
  await expect.element(dialog).toBeVisible()
  await expect.element(screen.getByText('Outer Suspense fallback')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('status')).toBeVisible()
  await expect
    .element(dialog.getByText('modelProvider.systemModelSettingsTitle'))
    .not.toBeInTheDocument()
  await expect.element(dialog.getByText('operation.save')).not.toBeInTheDocument()

  await dialog.getByRole('button', { name: 'operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(screen.getByText('Outer Suspense fallback')).not.toBeInTheDocument()
})
