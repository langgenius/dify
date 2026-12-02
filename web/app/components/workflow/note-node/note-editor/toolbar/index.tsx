import type { ColorPickerProps } from './color-picker'
import type { OperatorProps } from './operator'
import { memo } from 'react'
import ColorPicker from './color-picker'
import Command from './command'
import Divider from './divider'
import FontSizeSelector from './font-size-selector'
import Operator from './operator'

type ToolbarProps = ColorPickerProps & OperatorProps
const Toolbar = ({
  theme,
  onThemeChange,
  onCopy,
  onDuplicate,
  onDelete,
  showAuthor,
  onShowAuthorChange,
}: ToolbarProps) => {
  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Floating toolbar isolates canvas pointer clicks from parent React Flow selection.
    <div
      className="nodrag nopan nowheel inline-flex items-center rounded-lg border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-sm"
      onMouseDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
    >
      <ColorPicker theme={theme} onThemeChange={onThemeChange} />
      <Divider />
      <FontSizeSelector />
      <Divider />
      <div className="flex items-center space-x-0.5">
        <Command type="bold" />
        <Command type="italic" />
        <Command type="strikethrough" />
        <Command type="link" />
        <Command type="bullet" />
      </div>
      <Divider />
      <Operator
        onCopy={onCopy}
        onDuplicate={onDuplicate}
        onDelete={onDelete}
        showAuthor={showAuthor}
        onShowAuthorChange={onShowAuthorChange}
      />
    </div>
  )
}

export default memo(Toolbar)
