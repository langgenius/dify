import { Spinner } from '@langgenius/dify-ui/spinner'

const sizes = [
  { size: 'small', label: 'Loading node output' },
  { size: 'medium', label: 'Loading conversation' },
  { size: 'large', label: 'Loading workflow' },
] as const

export function SpinnerSizesDemo() {
  return (
    <div className="flex items-end gap-8">
      {sizes.map(({ size, label }) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <Spinner size={size} aria-label={label} />
          <span className="system-xs-regular text-text-tertiary">{size}</span>
        </div>
      ))}
    </div>
  )
}
