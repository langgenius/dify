import { basePath } from '@/utils/var'

type LogoEmbeddedChatAvatarProps = {
  className?: string
}
const LogoEmbeddedChatAvatar = ({ className }: LogoEmbeddedChatAvatarProps) => {
  return (
    <img
      src={`${basePath}/logo/logo-embedded-chat-avatar.png`}
      className={`block size-10 ${className}`}
      alt="logo"
    />
  )
}

export default LogoEmbeddedChatAvatar
