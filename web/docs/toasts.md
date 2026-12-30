# Toasts

A toast reports a result the user cannot see where they acted. It is the last choice for feedback, not the default completion signal of a mutation.

## Choose the Feedback Owner

Before adding a toast, check in order:

1. If the result is already visible where the user acted, add nothing.
1. If the feedback can live at the trigger, such as a button state, an inline message, or a field error, put it there.
1. Otherwise a toast is appropriate.

Show at most one toast for one user action. When an action succeeds with a warning, show the warning and not a separate success message.

## Choose the Type

The type says whether the thing the user asked for happened.

| Type      | Meaning                                                                                | Example                                                   |
| --------- | -------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| `success` | It happened as asked, and the result is not on screen.                                 | An export finished; reindexing started.                   |
| `warning` | It happened only in part, is held up, or has a side effect the user should know about. | An import completed with warnings.                        |
| `error`   | It did not happen.                                                                     | A request failed.                                         |
| `info`    | Something the user did not trigger happened, and it needs no response from the user.   | A collaborator restored a version of the shared workflow. |

A toast is not the place to explain why an action is unavailable. When a precondition is not met, such as missing permission, a response still in progress, or a feature that is not available, prevent the action at the control instead: disable it, keep it focusable, and give the reason in a tooltip or inline text next to it.

## Success

Do not show a success toast when:

- A switch, select, segmented control, checkbox, toggle, or rating control shows the new value itself. After a failed request the control must show the server value again.
- A button copies content. Show the copied state on the button. For an icon button use [CopyFeedback], which changes the icon, the tooltip, and the accessible name.
- The created, changed, or removed item is visible on the current surface, whether the action ran inline, from a menu, or through a dialog that closed.
- The action navigates to the item it just created, or the page reloads right after.

A success toast is appropriate when the result is not on screen: a background job started, an import, export, or download finished, a save left the page looking the same, or the action left the page that showed its subject, such as deleting an item from its detail page. The message must name what happened. Do not use generic messages such as “Action succeeded” or “Modified successfully” in new code.

## Errors

The code defines which failures are reported automatically, what `meta` changes, and which text is shown: see [query error toasts] and [request error messages]. These rules decide who presents a failure.

- Present a failure once. Do not add a toast in `catch` or `onError` for a failure the query client already reports.
- Run a user action through a mutation. When a request runs outside TanStack Query, its caller presents the failure, unless the helper that runs it already does, as event streams do.
- When a business flow owns the error feedback, opt its requests out of the automatic toast and present the failure at that business boundary. Prefer inline errors; use a business-specific toast only when the feedback cannot live where the user acted. For multi-request actions, let the business flow choose one message for the overall result. An opted-out request with no other error presentation fails without any feedback.
- Preserve the actionable reason, such as a name conflict, a quota limit, an unsupported file type, or a permission requirement. Take the text of a failed request from [`useRequestErrorMessage`] or the resolver behind it instead of replacing it with a generic message.
- Failures that are not failed requests, such as a rejected clipboard write or a client-side exception, need their own feedback.
- Client-side validation belongs at the field through the [form contract], never in a toast.

## Actions

A toast action is a shortcut, not the only path to an outcome; see the [Dify UI Toast contract] for the primitive API and keyboard model.

- Dismiss the toast (`toast.dismiss(id)`) when its action or link completes.
- Prefer self-contained action callbacks (passing explicit IDs or routing via a link) over unmount cleanup. Only persistent (`timeout: 0`) or surface-bound toasts need to dismiss their stable `id` when their owner unmounts or changes identity.
- Deduplicate repeated notifications for the same subject with a stable `id`, and include a `description` when similar action toasts can stack.
- Keep `description` to phrasing content, such as text and links. Use `actionProps` for a command and an inline link for navigation.

## Existing Code

Many existing calls predate these rules. Do not copy them into new code, and do not remove an error toast without confirming the query cache covers that failure.

[CopyFeedback]: ../app/components/base/copy-feedback/index.tsx
[Dify UI Toast contract]: ../../packages/dify-ui-docs/content/components/toast/index.mdx
[`useRequestErrorMessage`]: ../service/use-request-error-message.ts
[form contract]: ../../packages/dify-ui-docs/content/guides/forms/index.mdx
[query error toasts]: ../app/query-error-toast.ts
[request error messages]: ../service/request-error-message.ts
