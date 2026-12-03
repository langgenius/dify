import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'

export function AvatarImageFallbackDemo() {
  return (
    <div className="flex items-center gap-4">
      <Avatar size="xl" role="img" aria-label="Noah Kim">
        <AvatarFallback className="bg-components-icon-bg-orange-dark-solid">NK</AvatarFallback>
        <AvatarImage src="data:image/png;base64,broken" alt="" />
      </Avatar>
      <Avatar size="xl" role="img" aria-label="Deleted member">
        <AvatarFallback className="bg-components-icon-bg-midnight-solid">
          <span aria-hidden="true" className="i-ri-user-line size-5" />
        </AvatarFallback>
      </Avatar>
    </div>
  )
}
