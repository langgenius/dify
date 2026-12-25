import type { SelectorParam } from 'i18next'
import type { RouteMetadata } from './route-handle'
import type { Namespace } from '@/i18n/resources'
import { getTranslation } from '@/i18n/translation'

export async function getRouteMetadata<T extends Namespace>(
  namespace: T,
  selector: SelectorParam<T>,
): Promise<RouteMetadata> {
  const { t } = await getTranslation(namespace)

  return { title: t(selector, { ns: namespace }) }
}
