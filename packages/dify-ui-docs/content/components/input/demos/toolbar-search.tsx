import { Input } from '@langgenius/dify-ui/input'

export function InputToolbarSearchDemo() {
  return (
    <div className="flex w-96 items-center justify-between gap-3">
      <span className="system-md-semibold text-text-primary">Apps</span>
      <search>
        <Input
          type="search"
          aria-label="Search apps"
          placeholder="Search…"
          autoComplete="off"
          spellCheck={false}
          className="w-48"
        />
      </search>
    </div>
  )
}
