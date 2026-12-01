import type { Meta, StoryObj } from '@storybook/nextjs-vite'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useState } from 'react'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { AppPlanLockedDetails } from './app-plan-locked-details'

type PreviewProps = Readonly<{
  variant: 'details' | 'recents-owner' | 'recents-editor'
}>

const title = 'This app is unavailable'
const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
queryClient.setQueryData(
  systemFeaturesQueryOptions().queryKey,
  createSystemFeaturesFixture({ deployment_edition: 'CLOUD' }),
)

function Preview({ variant }: PreviewProps) {
  const [open, setOpen] = useState(true)
  return (
    <NuqsTestingAdapter>
      <div className="grid min-h-100 place-items-center bg-background-body p-8">
        {variant === 'details' ? (
          <AppPlanLockedDetails
            title={title}
            description="This app can’t be viewed, edited, published, or run due to plan limits."
            studioLinkLabel="Back to Studio"
          />
        ) : (
          <PlanLimitDialog
            title={title}
            description={
              variant === 'recents-owner'
                ? 'This app is unavailable due to plan limits. Upgrade your plan to restore access.'
                : 'This app is unavailable due to plan limits. Contact workspace owner or an admin to upgrade plan'
            }
            dismissLabel="Close"
            upgradeLabelKey={variant === 'recents-owner' ? 'upgradeBtn.encourageShort' : null}
            open={open}
            onClose={() => setOpen(false)}
          />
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
