import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { EducationExpireNotice } from './expire-notice'
import { standaloneRoutes } from './routes'

export const extension: DifyWebExtension = {
  id: 'education',
  routes: {
    standalone: standaloneRoutes,
  },
  slots: {
    'apps.list.overlay': EducationExpireNotice,
  },
}
