import {
  Avatar,
  AvatarFallback,
  AvatarGroup,
  AvatarGroupCount,
  AvatarImage,
} from '@langgenius/dify-ui/avatar'

const portrait = `data:image/svg+xml,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="#fde4cf"/><path d="M6 80c3-14 17-22 34-22s31 8 34 22z" fill="#3b5bdb"/><rect x="33" y="46" width="14" height="14" rx="5" fill="#d9976b"/><ellipse cx="40" cy="36" rx="15" ry="17" fill="#f1bf94"/><path d="M24 37c-3-16 6-26 16-26 11 0 19 10 16 25-3-8-9-12-16-12s-13 5-16 13z" fill="#2b2118"/></svg>',
)}`

export function AvatarHeroDemo() {
  return (
    <div className="flex flex-wrap items-center gap-8">
      <Avatar size="lg" role="img" aria-label="Evan Chen">
        <AvatarFallback>EC</AvatarFallback>
        <AvatarImage src={portrait} alt="" />
      </Avatar>
      <Avatar size="lg" role="img" aria-label="Sofia Rossi">
        <AvatarFallback className="bg-components-icon-bg-orange-dark-solid">SR</AvatarFallback>
      </Avatar>
      <AvatarGroup size="lg" role="group" aria-label="Workspace members">
        <Avatar role="img" aria-label="Riku Tanaka">
          <AvatarFallback className="bg-components-icon-bg-teal-solid">RT</AvatarFallback>
        </Avatar>
        <Avatar role="img" aria-label="Mia Johnson">
          <AvatarFallback className="bg-components-icon-bg-violet-solid">MJ</AvatarFallback>
        </Avatar>
        <AvatarGroupCount role="img" aria-label="3 more members">
          +3
        </AvatarGroupCount>
      </AvatarGroup>
    </div>
  )
}
