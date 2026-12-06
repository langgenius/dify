import { IconButton } from '@langgenius/dify-ui/icon-button'

const sizes = [
  { size: 'xs', icon: 'size-3' },
  { size: 'sm', icon: 'size-3.5' },
  { size: 'md', icon: 'size-4' },
  { size: 'lg', icon: 'size-4' },
  { size: 'xl', icon: 'size-5' },
] as const

export function IconButtonSizesDemo() {
  return (
    <div className="flex flex-wrap items-end justify-center gap-6">
      {sizes.map(({ size, icon }) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <IconButton aria-label={`Add variable (${size})`} size={size} variant="secondary">
            <span aria-hidden="true" className={`i-ri-add-line ${icon}`} />
          </IconButton>
          <span className="font-mono system-xs-regular text-text-tertiary">{size}</span>
        </div>
      ))}
    </div>
  )
}
