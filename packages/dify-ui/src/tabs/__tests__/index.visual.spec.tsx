import { expect } from 'vite-plus/test'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

describeVisual('tabs', {
  states: {
    width: 480,
    render: () => (
      <div className="flex flex-col gap-6">
        <Tabs defaultValue="analytics">
          <TabsList aria-label="Primary sections" className="border-b border-divider-subtle">
            <TabsTab value="overview">Overview</TabsTab>
            <TabsTab value="analytics">Analytics</TabsTab>
            <TabsTab value="logs">Logs</TabsTab>
            <TabsTab value="billing" disabled>
              Billing
            </TabsTab>
            <TabsIndicator data-testid="tabs-indicator-active" />
          </TabsList>
          <TabsPanel value="overview" className="pt-3 system-sm-regular text-text-secondary">
            Overview panel content
          </TabsPanel>
          <TabsPanel value="analytics" className="pt-3 system-sm-regular text-text-secondary">
            Analytics panel content with active tab indicator
          </TabsPanel>
          <TabsPanel value="logs" className="pt-3 system-sm-regular text-text-secondary">
            Logs panel content
          </TabsPanel>
          <TabsPanel value="billing" className="pt-3 system-sm-regular text-text-secondary">
            Billing panel content
          </TabsPanel>
        </Tabs>

        <Tabs defaultValue="locked">
          <TabsList aria-label="Disabled active tab" className="border-b border-divider-subtle">
            <TabsTab value="locked" disabled>
              Locked
            </TabsTab>
            <TabsTab value="settings">Settings</TabsTab>
            <TabsIndicator data-testid="tabs-indicator-disabled" />
          </TabsList>
          <TabsPanel value="locked" className="pt-3 system-sm-regular text-text-secondary">
            Disabled active tab dims both tab label and indicator
          </TabsPanel>
          <TabsPanel value="settings" className="pt-3 system-sm-regular text-text-secondary">
            Settings panel content
          </TabsPanel>
        </Tabs>
      </div>
    ),
    play: async ({ screen }) => {
      await expect
        .poll(
          () => screen.getByTestId('tabs-indicator-active').element().getBoundingClientRect().width,
        )
        .toBeGreaterThan(0)
      await expect
        .poll(
          () =>
            screen.getByTestId('tabs-indicator-disabled').element().getBoundingClientRect().width,
        )
        .toBeGreaterThan(0)
    },
  },
})
