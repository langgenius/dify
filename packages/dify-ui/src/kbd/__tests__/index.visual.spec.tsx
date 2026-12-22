import { Kbd, KbdGroup } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

describeVisual('kbd', {
  variants: {
    width: 420,
    render: () => (
      <div className="grid grid-cols-[72px_repeat(2,minmax(0,1fr))] items-center gap-x-4 gap-y-3">
        <div />
        <div className="system-xs-medium text-text-tertiary">enabled</div>
        <div className="system-xs-medium text-text-tertiary">disabled</div>

        <div className="system-xs-medium text-text-secondary">gray</div>
        <div className="flex items-center gap-3">
          <Kbd color="gray">K</Kbd>
          <KbdGroup>
            <Kbd color="gray">⌘</Kbd>
            <Kbd color="gray">⇧</Kbd>
            <Kbd color="gray">P</Kbd>
          </KbdGroup>
        </div>
        <div className="flex items-center gap-3">
          <Kbd color="gray" disabled>
            K
          </Kbd>
          <KbdGroup>
            <Kbd color="gray" disabled>
              ⌘
            </Kbd>
            <Kbd color="gray" disabled>
              ⇧
            </Kbd>
            <Kbd color="gray" disabled>
              P
            </Kbd>
          </KbdGroup>
        </div>

        <div className="system-xs-medium text-text-secondary">white</div>
        <div className="flex w-fit items-center gap-3 rounded-lg bg-gray-900 px-2.5 py-1.5">
          <Kbd color="white">K</Kbd>
          <KbdGroup>
            <Kbd color="white">⌘</Kbd>
            <Kbd color="white">⇧</Kbd>
            <Kbd color="white">P</Kbd>
          </KbdGroup>
        </div>
        <div className="flex w-fit items-center gap-3 rounded-lg bg-gray-900 px-2.5 py-1.5">
          <Kbd color="white" disabled>
            K
          </Kbd>
          <KbdGroup>
            <Kbd color="white" disabled>
              ⌘
            </Kbd>
            <Kbd color="white" disabled>
              ⇧
            </Kbd>
            <Kbd color="white" disabled>
              P
            </Kbd>
          </KbdGroup>
        </div>
      </div>
    ),
  },
})
