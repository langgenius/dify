import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import { createReactI18nextMock } from '@/test/i18n-mock'

export function createLogListI18nMock() {
  const translations = Object.fromEntries(
    Object.entries({ appLog, common }).flatMap(([namespace, copy]) =>
      Object.entries(copy).map(([key, value]) => [`${namespace}.${key}`, value]),
    ),
  )
  return createReactI18nextMock(translations)
}
