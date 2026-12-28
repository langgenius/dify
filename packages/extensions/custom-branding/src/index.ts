import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { customBrandingAccountSettingTab } from './account-setting-tab'

export const extension: DifyWebExtension = {
  id: 'custom-branding',
  accountSettingTabs: [customBrandingAccountSettingTab],
}
