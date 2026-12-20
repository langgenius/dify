import { buttonVariants } from '@langgenius/dify-ui/button'

export function ButtonLinkDemo() {
  return (
    <a
      href="https://docs.dify.ai"
      target="_blank"
      rel="noreferrer"
      className={buttonVariants({ variant: 'secondary' })}
    >
      Read docs
      <span aria-hidden="true" className="i-ri-external-link-line size-4" />
    </a>
  )
}
