import { Avatar, AvatarFallback, AvatarGroup, AvatarGroupCount } from '@langgenius/dify-ui/avatar'
import * as React from 'react'

const editors = [
  { name: 'Evan Chen', initials: 'EC', color: 'bg-components-icon-bg-blue-solid' },
  { name: 'Sofia Rossi', initials: 'SR', color: 'bg-components-icon-bg-orange-dark-solid' },
  { name: 'Riku Tanaka', initials: 'RT', color: 'bg-components-icon-bg-teal-solid' },
  { name: 'Mia Johnson', initials: 'MJ', color: 'bg-components-icon-bg-violet-solid' },
  { name: 'Noah Kim', initials: 'NK', color: 'bg-components-icon-bg-pink-solid' },
]

const visible = editors.slice(0, 3)
const hidden = editors.length - visible.length

export function AvatarGroupDemo() {
  const labelId = React.useId()

  return (
    <div className="flex items-center gap-3">
      <span id={labelId} className="system-xs-medium text-text-tertiary">
        Editors
      </span>
      <AvatarGroup role="group" aria-labelledby={labelId} size="sm">
        {visible.map((editor) => (
          <Avatar key={editor.name} role="img" aria-label={editor.name}>
            <AvatarFallback className={editor.color}>{editor.initials}</AvatarFallback>
          </Avatar>
        ))}
        <AvatarGroupCount role="img" aria-label={`${hidden} more editors`}>
          +{hidden}
        </AvatarGroupCount>
      </AvatarGroup>
    </div>
  )
}
