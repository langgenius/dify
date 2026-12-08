import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

function SettingsSection({
  title,
  defaultOpen,
  settings,
}: {
  title: string
  defaultOpen?: boolean
  settings: { name: string; value: string }[]
}) {
  return (
    <Collapsible defaultOpen={defaultOpen} className="py-1 first:pt-0 last:pb-0">
      <CollapsibleTrigger className="group flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2 text-start system-sm-semibold text-text-secondary transition-colors hover:bg-state-base-hover hover:text-text-primary active:bg-state-base-active data-panel-open:text-text-primary">
        {title}
        <span
          aria-hidden="true"
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-150 ease-out group-data-panel-open:rotate-90 motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100 [&:dir(rtl)]:group-data-panel-open:-rotate-90"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <dl className="flex flex-col gap-2 px-2 pt-1 pb-2.5 system-sm-regular">
          {settings.map((setting) => (
            <div key={setting.name} className="flex items-baseline justify-between gap-4">
              <dt className="text-text-tertiary">{setting.name}</dt>
              <dd className="text-text-secondary tabular-nums">{setting.value}</dd>
            </div>
          ))}
        </dl>
      </CollapsiblePanel>
    </Collapsible>
  )
}

export function CollapsibleHeroDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col divide-y divide-divider-subtle">
      <SettingsSection
        title="Retry on failure"
        defaultOpen
        settings={[
          { name: 'Max retries', value: '3' },
          { name: 'Retry interval', value: '1,000 ms' },
        ]}
      />
      <SettingsSection
        title="Error handling"
        settings={[
          { name: 'On failure', value: 'Default value' },
          { name: 'Fallback output', value: 'Empty string' },
        ]}
      />
    </div>
  )
}
