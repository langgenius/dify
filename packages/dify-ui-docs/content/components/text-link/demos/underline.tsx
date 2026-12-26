import { TextLink } from '@langgenius/dify-ui/text-link'

export function TextLinkUnderlineDemo() {
  return (
    <div className="flex w-full max-w-md flex-col gap-3">
      <p className="system-sm-regular text-text-secondary">
        Review the{' '}
        <TextLink href="https://example.com/security" onClick={(event) => event.preventDefault()}>
          security policy
        </TextLink>{' '}
        before inviting external collaborators.
      </p>
      <div className="flex flex-wrap items-center gap-4 system-sm-medium">
        <TextLink
          href="https://example.com/members"
          underline="hover"
          onClick={(event) => event.preventDefault()}
        >
          Manage members
        </TextLink>
        <TextLink
          href="https://example.com/audit-logs"
          underline="hover"
          onClick={(event) => event.preventDefault()}
        >
          Audit logs
        </TextLink>
      </div>
    </div>
  )
}
