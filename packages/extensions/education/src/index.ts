import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { EducationExpireNotice } from './expire-notice'

export const extension: DifyWebExtension = {
  id: 'education',
  slots: {
    'apps.list.overlay': EducationExpireNotice,
  },
}
