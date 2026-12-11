import type { ReactElement } from 'react'
import type { ConsoleQueryTestOptions } from './console/query-data'
import type { Features } from '@/app/components/base/features/types'
import { createFeaturesStore, FeaturesContext } from '@/app/components/base/features/store'
import { ModelCredentialDialog } from '@/app/components/header/account-setting/model-provider-page/model-modal/dialog'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { renderWithConsoleQuery } from './console/query-data'
import { createNuqsTestWrapper } from './nuqs-testing'

export function renderWithConfigurationModals(
  ui: ReactElement,
  { initialFeatures, ...options }: ConsoleQueryTestOptions & { initialFeatures?: Features } = {},
) {
  const featuresStore = createFeaturesStore(
    initialFeatures ? { features: initialFeatures } : undefined,
  )
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const view = renderWithConsoleQuery(
    <UrlState>
      <EventEmitterContextProvider>
        <FeaturesContext value={featuresStore}>
          <>
            {ui}
            <ModelCredentialDialog />
          </>
        </FeaturesContext>
      </EventEmitterContextProvider>
    </UrlState>,
    options,
  )
  return { ...view, featuresStore }
}
