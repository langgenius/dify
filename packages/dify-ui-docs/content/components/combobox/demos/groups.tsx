import {
  Combobox,
  ComboboxClear,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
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
  ComboboxSeparator,
  ComboboxStatus,
  useComboboxFilteredItems,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type WorkflowTool = {
  value: string
  label: string
}

type ToolGroup = {
  label: string
  items: WorkflowTool[]
}

const toolGroups: ToolGroup[] = [
  {
    label: 'Search & web',
    items: [
      { value: 'web-search', label: 'Web search' },
      { value: 'firecrawl', label: 'Firecrawl scraper' },
      { value: 'jina-reader', label: 'Jina Reader' },
      { value: 'wikipedia', label: 'Wikipedia lookup' },
    ],
  },
  {
    label: 'Knowledge & files',
    items: [
      { value: 'doc-extractor', label: 'Document extractor' },
      { value: 'pdf-parser', label: 'PDF table parser' },
      { value: 'notion-sync', label: 'Notion reader' },
      { value: 'gdrive-fetch', label: 'Google Drive fetcher' },
    ],
  },
  {
    label: 'Communication',
    items: [
      { value: 'slack-post', label: 'Slack message' },
      { value: 'lark-bot', label: 'Lark webhook' },
      { value: 'email-send', label: 'Email sender' },
      { value: 'pagerduty', label: 'PagerDuty alert' },
    ],
  },
  {
    label: 'Developer tools',
    items: [
      { value: 'github-issue', label: 'GitHub issue' },
      { value: 'linear-ticket', label: 'Linear ticket' },
      { value: 'postgres-query', label: 'PostgreSQL query' },
      { value: 'http-webhook', label: 'HTTP webhook' },
    ],
  },
]

function GroupedToolList() {
  const groups = useComboboxFilteredItems<ToolGroup>()
  const matchCount = groups.reduce((total, group) => total + group.items.length, 0)

  return (
    <React.Fragment>
      <ComboboxStatus className="border-b-[0.5px] border-divider-subtle py-1.5 system-xs-regular tabular-nums">
        {matchCount > 0 ? `${matchCount} ${matchCount === 1 ? 'tool' : 'tools'}` : ''}
      </ComboboxStatus>
      <ComboboxEmpty>No workflow tool matches.</ComboboxEmpty>
      <ComboboxList<ToolGroup>>
        {(group, index) => (
          <ComboboxGroup<WorkflowTool> key={group.label} items={group.items}>
            {index > 0 && <ComboboxSeparator />}
            <ComboboxGroupLabel>{group.label}</ComboboxGroupLabel>
            <ComboboxCollection<WorkflowTool>>
              {(tool) => (
                <ComboboxItem<WorkflowTool> key={tool.value} value={tool}>
                  <ComboboxItemText>{tool.label}</ComboboxItemText>
                  <ComboboxItemIndicator />
                </ComboboxItem>
              )}
            </ComboboxCollection>
          </ComboboxGroup>
        )}
      </ComboboxList>
    </React.Fragment>
  )
}

export function ComboboxGroupsDemo() {
  return (
    <Field name="workflowTool" className="w-full max-w-72">
      <FieldLabel>Workflow tool</FieldLabel>
      <Combobox items={toolGroups}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="Search workflow tools…" />
          <ComboboxClear />
          <ComboboxInputTrigger className="data-popup-open:bg-components-input-bg-hover data-popup-open:text-text-secondary" />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <GroupedToolList />
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <FieldDescription>Empty groups hide automatically as you filter.</FieldDescription>
    </Field>
  )
}
