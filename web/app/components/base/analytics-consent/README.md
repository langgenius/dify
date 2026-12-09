# Analytics Consent

This module owns CookieYes consent state and the Dify Cloud analytics boundary.

- `request-boundary.ts` allows Cloud production analytics on the configured Console and Web App hosts. The configured CookieYes site key needs to cover each host where consent is collected.
- `cloud-analytics-layout-boundary.tsx` uses the active route segments to mount consumer analytics on Personal Apps and the standalone Chat, Agent, Completion, Workflow, and environment app routes. The embedded chatbot and Web App authentication routes skip consumer analytics, as do framed requests to eligible consumer routes. Consumer CookieYes loads after hydration so it also works when users navigate from sign-in. Google Analytics is mounted only for the Console branch.
- `cookieyes-consent-bridge.tsx` is the only CookieYes-to-application state adapter.
- `consent-store.ts` owns the client consent snapshot; analytics consumers must gate SDK activation or event emission on that snapshot.
- `cloud-analytics.tsx` gates analytics scripts and runtime mounting by deployment, environment, and host.
- `console-analytics-runtime.tsx` mounts the full Amplitude configuration and external-attribution consumers.
- `web-app-analytics-runtime.tsx` mounts consent and the dedicated custom-event-only Amplitude provider for published Web Apps and Personal Apps. It must not mount Google Analytics, automatic Amplitude tracking, session replay, or external attribution. Conversion and authorization events use the SDK's anonymous device identity.

Amplitude, Google Analytics, attribution, and other consumers must depend on these boundaries instead of reading CookieYes state directly. WebApp components must use `trackWebAppEvent` rather than the console `trackEvent` API.
