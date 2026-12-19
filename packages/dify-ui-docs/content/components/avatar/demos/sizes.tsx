import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'

const sizes = ['xxs', 'xs', 'sm', 'md', 'lg', 'xl', '2xl', '3xl'] as const

export function AvatarSizesDemo() {
  return (
    <div className="flex flex-wrap items-end justify-center gap-x-3 gap-y-5">
      {sizes.map((size) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <Avatar size={size} role="img" aria-label={`Evan Chen (${size})`}>
            <AvatarFallback>EC</AvatarFallback>
          </Avatar>
          <span className="font-mono system-xs-regular text-text-tertiary">{size}</span>
        </div>
      ))}
    </div>
  )
}
