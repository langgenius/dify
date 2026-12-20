import {
  Combobox,
  ComboboxClear,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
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
  {
    id: 'app_7a42',
    name: 'Enterprise contract compliance reviewer',
    mode: 'Workflow',
    published: true,
  },
  { id: 'app_2b80', name: 'Sales lead qualifier', mode: 'Chatflow', published: true },
  { id: 'app_6d19', name: 'SQL query assistant', mode: 'Agent', published: true },
  { id: 'app_e305', name: 'Changelog translator', mode: 'Completion', published: true },
  { id: 'app_4f61', name: 'Bug report triager', mode: 'Workflow', published: true },
  { id: 'app_b094', name: 'Onboarding concierge', mode: 'Chatflow', published: true },
  { id: 'app_1c38', name: 'Incident postmortem drafter', mode: 'Completion', published: false },
  { id: 'app_94de', name: 'Knowledge gap detector', mode: 'Workflow', published: true },
  { id: 'app_58a3', name: 'RFP response builder', mode: 'Agent', published: true },
  { id: 'app_a72f', name: 'Support ticket router', mode: 'Workflow', published: true },
  { id: 'app_d18c', name: 'API docs helper', mode: 'Chatflow', published: true },
]

const appItems = createComboboxItems(apps, {
  getValue: (app) => app.id,
  getLabel: (app) => app.name,
})

export function ComboboxItemIdsDemo() {
  const [appId, setAppId] = React.useState<string | null>('app_81c2')

  return (
    <Field className="w-full max-w-72">
      <FieldLabel>Fallback app</FieldLabel>
      <Combobox<string, false, App> items={appItems} value={appId} onValueChange={setAppId}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. Invoice extractor" />
          <ComboboxClear aria-label="Clear fallback app" />
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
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
      <p aria-live="polite" className="system-xs-regular text-text-tertiary">
        Saved value:{' '}
        <code className="font-mono system-xs-medium text-text-secondary">{appId ?? 'null'}</code>
      </p>
    </Field>
  )
}
