import type { ReactNode } from 'react'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Link } from 'react-router'
import { setPostLoginRedirect } from '@/app/routes/auth/signin/utils/post-login-redirect'

type Props = {
  returnUrl: string
  label: ReactNode
  children?: ReactNode
}

/** Social and SSO sign-in leave the page and drop `redirect_url`, so the return URL is also saved. */
export function SignInPrompt({ returnUrl, label, children }: Props) {
  return (
    <div className="flex flex-col gap-2">
      <Link
        to={`/signin?redirect_url=${encodeURIComponent(returnUrl)}`}
        className={cn(buttonVariants({ variant: 'primary', size: 'lg' }), 'w-full')}
        onClick={() => setPostLoginRedirect(returnUrl)}
      >
        {label}
      </Link>
      {children}
    </div>
  )
}
