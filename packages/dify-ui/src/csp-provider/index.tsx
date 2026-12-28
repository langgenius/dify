'use client'

import { CSPProvider as BaseCSPProvider } from '@base-ui/react/csp-provider'

/**
 * Configures Content Security Policy (CSP) `nonce` and `disableStyleElements` for inline `<style>`
 * and `<script>` tags rendered by Dify UI and Base UI components.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI CSP Provider](https://base-ui.com/react/utils/csp-provider)
 */
const CSPProvider = BaseCSPProvider
type CSPProviderProps = BaseCSPProvider.Props

export { CSPProvider }
export type { CSPProviderProps }
