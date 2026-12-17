import type { ReactNode } from 'react'
import { TriggerEventsLimitPrompt } from '@/app/components/billing/trigger-events-limit-modal/prompt'
import { ModelCredentialDialog } from '@/app/components/header/account-setting/model-provider-page/model-modal/dialog'
import { SystemModelDialog } from '@/app/components/header/account-setting/model-provider-page/system-model-selector/dialog'
import { OAuthRegistrationAnalytics } from '@/app/components/oauth-registration-analytics'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { ConsoleWorkspaceBoundary } from './console-workspace-boundary'
import { ExternalServiceSync } from './external-service-sync'
import { ConsoleHydrationBoundary } from './hydration-boundary'

export async function ConsoleRuntimeProviders({ children }: { children: ReactNode }) {
  return (
    <>
      <OAuthRegistrationAnalytics />
      <ConsoleHydrationBoundary>
        <ConsoleWorkspaceBoundary>
          <ExternalServiceSync />
          {children}
        </ConsoleWorkspaceBoundary>
      </ConsoleHydrationBoundary>
    </>
  )
}

export function ConsoleContextProviders({ children }: { children: ReactNode }) {
  return (
    <EventEmitterContextProvider>
      {children}
      <ModelCredentialDialog />
      <SystemModelDialog />
      <TriggerEventsLimitPrompt />
    </EventEmitterContextProvider>
  )
}
