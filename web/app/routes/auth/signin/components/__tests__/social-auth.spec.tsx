import { render as renderWithoutRouter, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { useLocale } from '#i18n'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { getBrowserTimezone } from '@/utils/browser-timezone'
import SocialAuth from '../social-auth'

const navigation = createTestNavigation({ url: '/signin' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: vi.fn(),
}))

vi.mock('@/utils/browser-timezone', () => ({
  getBrowserTimezone: vi.fn(),
}))

const mockUseLocale = vi.mocked(useLocale)
const mockGetBrowserTimezone = vi.mocked(getBrowserTimezone)

describe('SocialAuth', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    navigation.navigate('?')
    mockUseLocale.mockReturnValue('zh-Hans')
    mockGetBrowserTimezone.mockReturnValue('Asia/Shanghai')
  })

  describe('OAuth params', () => {
    it('preserves the complete PKCE return context through social authentication', () => {
      const target = {
        is_end_user: '1',
        app_code: 'my-webapp',
        code_challenge: 'a'.repeat(43),
        code_challenge_method: 'S256',
        redirect_url:
          'https://agent-app.dify.dev/web-prefix/workflow/my-webapp?input=hello%20world#history',
      }
      navigation.navigate(`?${new URLSearchParams(target)}`)
      render(<SocialAuth />)

      for (const name of ['login.withGitHub', 'login.withGoogle']) {
        const oauth = new URL(
          screen.getByRole('link', { name }).getAttribute('href')!,
          window.location.origin,
        )
        expect(oauth.searchParams.get('mode')).toBe('end_user')
        const resume = new URL(oauth.searchParams.get('redirect_url')!, window.location.origin)
        expect(resume.origin).toBe(window.location.origin)
        expect(resume.pathname).toBe('/signin')
        expect(Object.fromEntries(resume.searchParams)).toEqual(target)
      }
    })

    it('should include browser timezone and locale in oauth links', () => {
      render(<SocialAuth />)

      expect(screen.getByRole('link', { name: 'login.withGitHub' })).toHaveAttribute(
        'href',
        expect.stringContaining('timezone=Asia%2FShanghai'),
      )
      expect(screen.getByRole('link', { name: 'login.withGitHub' })).toHaveAttribute(
        'href',
        expect.stringContaining('language=zh-Hans'),
      )
      expect(screen.getByRole('link', { name: 'login.withGoogle' })).toHaveAttribute(
        'href',
        expect.stringContaining('timezone=Asia%2FShanghai'),
      )
      expect(screen.getByRole('link', { name: 'login.withGoogle' })).toHaveAttribute(
        'href',
        expect.stringContaining('language=zh-Hans'),
      )
    })

    it('should preserve invite token when adding timezone', () => {
      navigation.navigate('?invite_token=invite-123')

      render(<SocialAuth />)

      const githubLink = screen.getByRole('link', { name: 'login.withGitHub' })
      expect(githubLink).toHaveAttribute('href', expect.stringContaining('invite_token=invite-123'))
      expect(githubLink).toHaveAttribute(
        'href',
        expect.stringContaining('timezone=Asia%2FShanghai'),
      )
      expect(githubLink).toHaveAttribute('href', expect.stringContaining('language=zh-Hans'))
    })
  })

  describe('Edge Cases', () => {
    it('should omit timezone when browser timezone is unavailable', () => {
      mockGetBrowserTimezone.mockReturnValue(undefined)

      render(<SocialAuth />)

      expect(
        screen.getByRole('link', { name: 'login.withGitHub' }).getAttribute('href'),
      ).not.toContain('timezone=')
    })
  })
})
