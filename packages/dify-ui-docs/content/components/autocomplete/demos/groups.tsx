import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteCollection,
  AutocompleteEmpty,
  AutocompleteGroup,
  AutocompleteGroupLabel,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteItemText,
  AutocompleteList,
  AutocompletePopup,
  AutocompletePortal,
  AutocompletePositioner,
  AutocompleteSeparator,
  AutocompleteTrigger,
  useAutocompleteFilteredItems,
} from '@langgenius/dify-ui/autocomplete'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

type HeaderSuggestion = {
  value: string
  label: string
  hint: string
}

type HeaderGroup = {
  label: string
  items: HeaderSuggestion[]
}

const headerGroups: HeaderGroup[] = [
  {
    label: 'Authentication',
    items: [
      { value: 'Authorization', label: 'Authorization', hint: 'Bearer / Basic' },
      { value: 'X-Api-Key', label: 'X-Api-Key', hint: 'API key' },
      { value: 'X-Workspace-Id', label: 'X-Workspace-Id', hint: 'Tenant scope' },
      { value: 'X-Signature-256', label: 'X-Signature-256', hint: 'Webhook HMAC' },
    ],
  },
  {
    label: 'Content & format',
    items: [
      { value: 'Accept', label: 'Accept', hint: 'Response MIME' },
      { value: 'Content-Type', label: 'Content-Type', hint: 'Payload MIME' },
      { value: 'Accept-Language', label: 'Accept-Language', hint: 'Locale' },
      { value: 'Content-Encoding', label: 'Content-Encoding', hint: 'Compression' },
      { value: 'User-Agent', label: 'User-Agent', hint: 'Client ID' },
    ],
  },
  {
    label: 'Caching & tracing',
    items: [
      { value: 'Cache-Control', label: 'Cache-Control', hint: 'Cache policy' },
      { value: 'Idempotency-Key', label: 'Idempotency-Key', hint: 'Retry safety' },
      { value: 'X-Request-Id', label: 'X-Request-Id', hint: 'Request trace' },
      { value: 'X-Forwarded-For', label: 'X-Forwarded-For', hint: 'Client IP' },
      { value: 'X-Correlation-Id', label: 'X-Correlation-Id', hint: 'Span trace' },
    ],
  },
]

function HeaderList() {
  const groups = useAutocompleteFilteredItems<HeaderGroup>()

  return (
    <AutocompleteList>
      {groups.map((group, index) => (
        <AutocompleteGroup key={group.label} items={group.items}>
          {index > 0 && <AutocompleteSeparator />}
          <AutocompleteGroupLabel>{group.label}</AutocompleteGroupLabel>
          <AutocompleteCollection<HeaderSuggestion>>
            {(header) => (
              <AutocompleteItem key={header.value} value={header}>
                <AutocompleteItemText>{header.label}</AutocompleteItemText>
                <span className="shrink-0 system-xs-regular text-text-tertiary">{header.hint}</span>
              </AutocompleteItem>
            )}
          </AutocompleteCollection>
        </AutocompleteGroup>
      ))}
    </AutocompleteList>
  )
}

export function AutocompleteGroupsDemo() {
  return (
    <Field name="httpHeader" className="w-full max-w-80">
      <FieldLabel>HTTP request header</FieldLabel>
      <Autocomplete items={headerGroups} openOnInputClick>
        <AutocompleteInputGroup>
          <AutocompleteInput placeholder="Pick a header or enter X-…" />
          <AutocompleteClear />
          <AutocompleteTrigger className="data-popup-open:bg-components-input-bg-hover data-popup-open:text-text-secondary" />
        </AutocompleteInputGroup>
        <AutocompletePortal>
          <AutocompletePositioner>
            <AutocompletePopup>
              <AutocompleteEmpty>
                No standard header matches. Your custom header name will be kept.
              </AutocompleteEmpty>
              <HeaderList />
            </AutocompletePopup>
          </AutocompletePositioner>
        </AutocompletePortal>
      </Autocomplete>
      <FieldDescription>
        Choose a standard header or type a custom header for the HTTP Request node.
      </FieldDescription>
    </Field>
  )
}
