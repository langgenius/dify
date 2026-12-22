/**
 * The design's 24px mouse pointer, with its tip at the parent's top-left corner: a white outline
 * under an arrow in `color`. A system pointer is black; a collaborator's takes their color.
 */
export function PointerArrow({ color }: { color: string }) {
  return (
    <span
      aria-hidden
      dir="ltr"
      className="absolute -inset-s-1.75 -top-0.75 size-6 drop-shadow-[0_1px_1.8px_rgb(0_0_0/0.65)]"
    >
      <span className="absolute inset-0 i-custom-vender-workflow-collaborator-cursor-outline size-6 text-white" />
      <span
        className="absolute inset-0 i-custom-vender-workflow-collaborator-cursor-arrow size-6"
        style={{ color }}
      />
    </span>
  )
}
