import type { SelectorParam } from 'i18next'
import type { Namespace } from '@/i18n/resources'
import type { Metadata } from '@/next'
import { getTranslation } from '@/i18n/server'

export async function getRouteMetadata<T extends Namespace>(
  namespace: T,
  selector: SelectorParam<T>,
): Promise<Metadata> {
  const { t } = await getTranslation(namespace)

  return { title: t(selector, { ns: namespace }) }
}
