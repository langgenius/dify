import type { ESLint } from 'eslint'
import consistentPlaceholders from './rules/consistent-placeholders.ts'
import featureBoundary from './rules/feature-boundary.ts'
import i18nFlatKey from './rules/i18n-flat-key.ts'
import marketplaceBoundary from './rules/marketplace-boundary.ts'
import noAlwaysOpenOverlay from './rules/no-always-open-overlay.ts'
import noButtonTriggeredCombobox from './rules/no-button-triggered-combobox.ts'
import noCrossDomainParentImports from './rules/no-cross-domain-parent-imports.ts'
import noExtraKeys from './rules/no-extra-keys.ts'
import noFileWideDisable from './rules/no-file-wide-disable.ts'
import noFocusOutlineTransition from './rules/no-focus-outline-transition.ts'
import noFocusRing from './rules/no-focus-ring.ts'
import noHandwrittenSkeleton from './rules/no-handwritten-skeleton.ts'
import noManualQueryKeyConcat from './rules/no-manual-query-key-concat.ts'
import noModuleScopeClock from './rules/no-module-scope-clock.ts'
import noMutationPolicyBypass from './rules/no-mutation-policy-bypass.ts'
import noOverlayDelayOverride from './rules/no-overlay-delay-override.ts'
import noQueryDataTypeParameters from './rules/no-query-data-type-parameters.ts'
import noRawReactflowGraphWrite from './rules/no-raw-reactflow-graph-write.ts'
import noRedundantCursorPointer from './rules/no-redundant-cursor-pointer.ts'
import noRestrictedDisable from './rules/no-restricted-disable.ts'
import noTestImportsInProd from './rules/no-test-imports-in-prod.ts'
import noUseClient from './rules/no-use-client.ts'
import preferFieldset from './rules/prefer-fieldset.ts'
import preferInvalidateQueryKeys from './rules/prefer-invalidate-query-keys.ts'
import preferKeepPreviousDataForKey from './rules/prefer-keep-previous-data-for-key.ts'
import preferReactComponent from './rules/prefer-react-component.ts'
import preferRelativeChildImports from './rules/prefer-relative-child-imports.ts'
import preferTailwindIcons from './rules/prefer-tailwind-icons.ts'
import preferTextLink from './rules/prefer-text-link.ts'
import requireDisableDirectiveDescription from './rules/require-disable-directive-description.ts'
import requireI18nNamespace from './rules/require-i18n-namespace.ts'
import requireTFunctionNamespace from './rules/require-t-function-namespace.ts'

const plugin: ESLint.Plugin = {
  meta: {
    name: 'dify',
    version: '1.0.0',
  },
  rules: {
    'consistent-placeholders': consistentPlaceholders,
    'feature-boundary': featureBoundary,
    'i18n-flat-key': i18nFlatKey,
    'marketplace-boundary': marketplaceBoundary,
    'no-always-open-overlay': noAlwaysOpenOverlay,
    'no-button-triggered-combobox': noButtonTriggeredCombobox,
    'no-cross-domain-parent-imports': noCrossDomainParentImports,
    'no-extra-keys': noExtraKeys,
    'no-file-wide-disable': noFileWideDisable,
    'no-focus-outline-transition': noFocusOutlineTransition,
    'no-focus-ring': noFocusRing,
    'no-handwritten-skeleton': noHandwrittenSkeleton,
    'no-manual-query-key-concat': noManualQueryKeyConcat,
    'no-module-scope-clock': noModuleScopeClock,
    'no-mutation-policy-bypass': noMutationPolicyBypass,
    'no-overlay-delay-override': noOverlayDelayOverride,
    'no-query-data-type-parameters': noQueryDataTypeParameters,
    'no-raw-reactflow-graph-write': noRawReactflowGraphWrite,
    'no-redundant-cursor-pointer': noRedundantCursorPointer,
    'no-restricted-disable': noRestrictedDisable,
    'no-test-imports-in-prod': noTestImportsInProd,
    'no-use-client': noUseClient,
    'prefer-fieldset': preferFieldset,
    'prefer-invalidate-query-keys': preferInvalidateQueryKeys,
    'prefer-keep-previous-data-for-key': preferKeepPreviousDataForKey,
    'prefer-react-component': preferReactComponent,
    'prefer-relative-child-imports': preferRelativeChildImports,
    'prefer-tailwind-icons': preferTailwindIcons,
    'prefer-text-link': preferTextLink,
    'require-disable-directive-description': requireDisableDirectiveDescription,
    'require-i18n-namespace': requireI18nNamespace,
    'require-t-function-namespace': requireTFunctionNamespace,
  },
}

export default plugin
