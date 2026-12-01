import type { Decorator, Preview, StoryContext } from '@storybook/react-vite'
import { withThemeByDataAttribute } from '@storybook/addon-themes'
import './storybook.css'

const THEME_ATTRIBUTES = {
  light: 'light',
  dark: 'dark',
} as const

type ThemeName = keyof typeof THEME_ATTRIBUTES

const DEFAULT_THEME: ThemeName = 'light'

function resolveThemeAttribute(context: Pick<StoryContext, 'globals' | 'parameters'>): string {
  const themeParams = context.parameters?.themes as { themeOverride?: string } | undefined
  const themeOverride = themeParams?.themeOverride
  const selected = typeof context.globals?.theme === 'string' ? context.globals.theme : ''
  const candidate = themeOverride || selected || DEFAULT_THEME
  const themeKey: ThemeName = Object.hasOwn(THEME_ATTRIBUTES, candidate)
    ? (candidate as ThemeName)
    : DEFAULT_THEME
  return THEME_ATTRIBUTES[themeKey]
}

function applyThemeAttribute(
  context: Pick<StoryContext, 'globals' | 'parameters' | 'viewMode'>,
): void {
  // Only sync `<html>` in single-story canvases, isolated docs iframes, and Vitest (`viewMode === 'story'`);
  // inline Docs stories share one document where arg rerenders must not repaint the page or sibling examples.
  if (typeof document === 'undefined' || context.viewMode !== 'story') return
  document.documentElement.dataset.theme = resolveThemeAttribute(context)
}

const withThemeAttribute = withThemeByDataAttribute({
  themes: THEME_ATTRIBUTES,
  defaultTheme: DEFAULT_THEME,
  attributeName: 'data-theme',
})

// `@storybook/addon-themes` updates `data-theme` in Storybook's post-render `useEffect`.
// Sync it before rendering so initial renders and `useLayoutEffect` read the active theme and tokens.
const withImmediateThemeAttribute: Decorator = (storyFn, context) => {
  applyThemeAttribute(context)
  return withThemeAttribute(storyFn, context)
}

export const decorators = [withImmediateThemeAttribute]

const preview: Preview = {
  beforeEach(context) {
    applyThemeAttribute(context)
  },
  parameters: {
    controls: {
      matchers: {
        color: /(background|color)$/i,
        date: /Date$/i,
      },
    },
    docs: {
      toc: true,
    },
    a11y: {
      test: 'error',
      config: {
        rules: [
          {
            id: 'color-contrast',
            enabled: false,
          },
        ],
      },
    },
  },
  tags: ['autodocs'],
}

export default preview
