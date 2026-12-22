import { Button } from '@langgenius/dify-ui/button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'

export function KbdButtonDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="primary">
        Publish
        <KbdGroup aria-hidden="true">
          <Kbd color="white">⌘</Kbd>
          <Kbd color="white">⇧</Kbd>
          <Kbd color="white">P</Kbd>
        </KbdGroup>
      </Button>
      <Button variant="primary" disabled>
        Publish
        <KbdGroup aria-hidden="true">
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
      </Button>
      <Button>
        Save draft
        <KbdGroup aria-hidden="true">
          <Kbd>⌘</Kbd>
          <Kbd>S</Kbd>
        </KbdGroup>
      </Button>
    </div>
  )
}
