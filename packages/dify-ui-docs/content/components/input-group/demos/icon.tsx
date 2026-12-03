import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupIconDemo() {
  return (
    <search className="w-64">
      <InputGroup>
        <InputGroupInput
          type="search"
          aria-label="Search knowledge bases"
          placeholder="Search"
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="search"
        />
        <InputGroupAddon>
          <span
            aria-hidden="true"
            className="i-ri-search-line size-4 text-components-input-text-placeholder"
          />
        </InputGroupAddon>
      </InputGroup>
    </search>
  )
}
