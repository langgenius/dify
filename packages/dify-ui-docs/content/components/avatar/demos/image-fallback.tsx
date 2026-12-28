import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'

export function AvatarImageFallbackDemo() {
  return (
    <div className="flex flex-wrap items-start justify-center gap-8">
      <div className="flex flex-col items-center gap-2">
        <Avatar size="xl" role="img" aria-label="Noah Kim">
          <AvatarFallback className="bg-components-icon-bg-orange-dark-solid">NK</AvatarFallback>
          <AvatarImage src="data:image/png;base64,broken" alt="" />
        </Avatar>
        <span className="system-xs-regular text-text-tertiary">Broken image</span>
      </div>
      <div className="flex flex-col items-center gap-2">
        <Avatar size="xl" role="img" aria-label="Deleted member">
          <AvatarFallback className="bg-components-icon-bg-midnight-solid">
            <span aria-hidden="true" className="i-ri-user-line size-5" />
          </AvatarFallback>
        </Avatar>
        <span className="system-xs-regular text-text-tertiary">Icon fallback</span>
      </div>
    </div>
  )
}
