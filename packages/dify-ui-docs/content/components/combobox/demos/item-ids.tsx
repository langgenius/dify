import { Button } from '@langgenius/dify-ui/button'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxLabel,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  ComboboxValue,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import * as React from 'react'

type App = {
  id: string
  name: string
  mode: string
  published: boolean
}

const apps: App[] = [
  { id: 'app_3f9a', name: 'Customer support bot', mode: 'Chatflow', published: true },
  { id: 'app_81c2', name: 'Invoice extractor', mode: 'Workflow', published: true },
  { id: 'app_5d0e', name: 'Release note writer', mode: 'Completion', published: true },
  { id: 'app_c47b', name: 'Research agent', mode: 'Agent', published: false },
  { id: 'app_9e16', name: 'Meeting summarizer', mode: 'Workflow', published: true },
]

const appItems = createComboboxItems(apps, {
  getValue: (app) => app.id,
  getLabel: (app) => app.name,
})

export function ComboboxItemIdsDemo() {
  const [appId, setAppId] = React.useState<string | null>('app_81c2')

  return (
    <div className="flex w-72 flex-col items-start gap-1">
      <Combobox<string, false, App> items={appItems} value={appId} onValueChange={setAppId}>
        <ComboboxLabel>Fallback app</ComboboxLabel>
        <ComboboxTrigger
          render={
            <Button
              variant="secondary"
              className="w-full justify-between data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover"
            />
          }
        >
          <ComboboxValue placeholder="Select an app" />
          <ComboboxIcon />
        </ComboboxTrigger>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup aria-label="Fallback app">
              <ComboboxInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <ComboboxInput aria-label="Search apps" placeholder="Search apps…" />
              </ComboboxInputGroup>
              <ComboboxEmpty>No app matches.</ComboboxEmpty>
              <ComboboxList<App>>
                {(app) => (
                  <ComboboxItem<string> key={app.id} value={app.id} disabled={!app.published}>
                    <ComboboxItemText>
                      {app.name}{' '}
                      <span className="ms-1 system-xs-regular text-text-tertiary">
                        {app.published ? app.mode : 'Not published'}
                      </span>
                    </ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <p className="system-xs-regular text-text-tertiary">
        Saved value:{' '}
        <code className="font-mono system-xs-medium text-text-secondary">{appId ?? 'null'}</code>
      </p>
    </div>
  )
}
