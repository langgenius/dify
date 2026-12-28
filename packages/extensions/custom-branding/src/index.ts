import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { createElement, lazy, Suspense } from 'react'

const LazyCustomPage = lazy(() => import('./custom-page'))

function CustomBrandingSettingsSlot() {
  return createElement(Suspense, { fallback: null }, createElement(LazyCustomPage))
}

export const extension: DifyWebExtension = {
  id: 'custom-branding',
  slots: {
    'settings.custom-branding': CustomBrandingSettingsSlot,
  },
}
