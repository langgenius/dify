import { createToast, createToastManager } from '@langgenius/dify-ui/toast'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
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
    keySeparator: false,
    resources: {
      'en-US': { common: en },
      'zh-Hans': { common: zh },
    },
    interpolation: { escapeValue: false },
  })
  return i18n
}

describe('AppToaster localization', () => {
  it('forwards localized default labels for the notifications region and close button', async () => {
    const i18n = await createI18n('zh-Hans')
    const manager = createToastManager()
    const toast = createToast(manager)

    const screen = await render(
      <I18nextProvider i18n={i18n}>
        <AppToaster toastManager={manager} timeout={0} />
      </I18nextProvider>,
    )

    toast.success('已保存')

    const region = screen.getByRole('region', { name: zh['toast.notifications'] })
    await expect.element(region).toBeInTheDocument()

    const dialog = region.getByRole('dialog', { name: '已保存' })
    await expect.element(dialog).toBeVisible()
    await dialog.hover()

    const closeButton = dialog.getByRole('button', { name: zh['toast.close'] })
    await expect.element(closeButton).toBeInTheDocument()
    await closeButton.click()

    await expect.element(dialog).not.toBeInTheDocument()
  })

  it('allows caller label overrides while keeping localized defaults for omitted entries', async () => {
    const i18n = await createI18n('zh-Hans')
    const manager = createToastManager()
    const toast = createToast(manager)

    const screen = await render(
      <I18nextProvider i18n={i18n}>
        <AppToaster toastManager={manager} timeout={0} labels={{ notifications: '应用通知' }} />
      </I18nextProvider>,
    )

    toast.info('已同步')

    const region = screen.getByRole('region', { name: '应用通知' })
    await expect.element(region).toBeInTheDocument()

    const dialog = region.getByRole('dialog', { name: '已同步' })
    await expect.element(dialog).toBeVisible()
    await dialog.hover()
    await expect
      .element(dialog.getByRole('button', { name: zh['toast.close'] }))
      .toBeInTheDocument()

    toast.dismiss()
  })
})
