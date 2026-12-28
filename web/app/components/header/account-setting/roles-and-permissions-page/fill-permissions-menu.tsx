import { Button } from '@langgenius/dify-ui/button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'

/** Replaces the selected permissions with those of an existing role or permission set. */
export function FillPermissionsMenu<Source extends { id: string; name: string }>({
  label,
  sources,
  onFill,
}: {
  label: string
  sources: Source[]
  onFill: (source: Source) => void
}) {
  return (
    <Menu>
      <MenuTrigger render={<Button size="sm" />}>
        {label}
        <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
      </MenuTrigger>
      <MenuContent align="end" className="max-w-80">
        {sources.map((source) => (
          <MenuItem key={source.id} onClick={() => onFill(source)}>
            <span className="truncate">{source.name}</span>
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  )
}
