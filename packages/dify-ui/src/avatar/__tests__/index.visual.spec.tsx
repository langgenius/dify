import { Avatar, AvatarFallback, AvatarGroup, AvatarGroupCount } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

const AVATAR_SIZES = ['xxs', 'xs', 'sm', 'md', 'lg', 'xl', '2xl', '3xl'] as const
const GROUP_SIZES = ['sm', 'md', 'lg'] as const

const MEMBERS = [
  { initial: 'A', name: 'Alex', bgClass: 'bg-components-icon-bg-blue-solid' },
  { initial: 'E', name: 'Emma', bgClass: 'bg-components-icon-bg-orange-dark-solid' },
  { initial: 'S', name: 'Sam', bgClass: 'bg-components-icon-bg-teal-solid' },
] as const

describeVisual('avatar', {
  'fallbacks-and-groups': {
    width: 560,
    render: () => (
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-2">
          <div className="system-xs-medium text-text-tertiary">AvatarFallback sizes</div>
          <div className="flex items-end gap-3.5">
            {AVATAR_SIZES.map((size) => (
              <div key={size} className="flex flex-col items-center gap-1.5">
                <Avatar size={size} role="img" aria-label={`Alex ${size}`}>
                  <AvatarFallback>A</AvatarFallback>
                </Avatar>
                <span className="system-xs-regular text-text-tertiary">{size}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <div className="system-xs-medium text-text-tertiary">
            AvatarGroup &amp; AvatarGroupCount
          </div>
          <div className="flex flex-wrap items-center gap-6">
            {GROUP_SIZES.map((size) => (
              <div key={size} className="flex items-center gap-2">
                <span className="system-xs-regular text-text-tertiary">{size}</span>
                <AvatarGroup size={size}>
                  {MEMBERS.map(({ initial, name, bgClass }) => (
                    <Avatar key={name} role="img" aria-label={name}>
                      <AvatarFallback className={bgClass}>{initial}</AvatarFallback>
                    </Avatar>
                  ))}
                  <AvatarGroupCount role="img" aria-label="3 more members">
                    +3
                  </AvatarGroupCount>
                </AvatarGroup>
              </div>
            ))}
          </div>
        </div>
      </div>
    ),
  },
})
