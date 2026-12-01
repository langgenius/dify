import type { Meta, StoryObj } from '@storybook/nextjs-vite'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { AppPlanLockDialog } from './app-plan-lock-dialog'
import { AppPlanLockedDetails } from './app-plan-locked-details'

type PreviewProps = Readonly<{
  variant: 'details' | 'recents-owner' | 'recents-editor'
}>

const lockedApp = createAppDetailFixture({
  name: 'Code Companion',
  icon: '🤖',
  icon_background: '#F0FDF9',
})
const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
queryClient.setQueryData(
  systemFeaturesQueryOptions().queryKey,
  createSystemFeaturesFixture({ deployment_edition: 'CLOUD' }),
)

function Preview({ variant }: PreviewProps) {
  const [dialog] = useState(() => createDialogHandle())
  return (
    <NuqsTestingAdapter>
      <div className="flex min-h-100 flex-col bg-background-body">
        {variant === 'details' ? (
          <AppPlanLockedDetails app={lockedApp} canExport canUpgrade />
        ) : (
          <AppPlanLockDialog canUpgrade={variant === 'recents-owner'} handle={dialog} defaultOpen />
        )}
      </div>
    </NuqsTestingAdapter>
  )
}

const meta = {
  title: 'Features/Subscription Downgrade/App Plan Lock',
  component: Preview,
  decorators: [
    (Story) => (
      <QueryClientProvider client={queryClient}>
        <Story />
      </QueryClientProvider>
    ),
  ],
} satisfies Meta<typeof Preview>

export default meta
type Story = StoryObj<typeof meta>

export const RecentsOwner: Story = { args: { variant: 'recents-owner' } }

export const RecentsEditor: Story = { args: { variant: 'recents-editor' } }

export const StudioDetails: Story = { args: { variant: 'details' } }
