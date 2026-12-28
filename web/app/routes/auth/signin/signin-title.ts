import type { RouteTitleResolver } from '../../title'
import { getTranslation } from '@/i18n/translation'

export const resolveSignInTitle: RouteTitleResolver = async ({ searchParams }) => {
  const { t } = await getTranslation('login')
  return searchParams.get('step') === 'next'
    ? t(($) => $.oneMoreStep, { ns: 'login' })
    : t(($) => $.signBtn, { ns: 'login' })
}
