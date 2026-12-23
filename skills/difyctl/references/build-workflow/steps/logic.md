# Logic without code

## Contents

- [Which step](#which-step)
- [A test an if-else can't do](#a-test-an-if-else-cant-do)
- [When code is right](#when-code-is-right)

## Which step

People change these steps on the canvas without reading code. Look here before you write a `code` step:

| Job                                                     | Step                                                                 |
| ------------------------------------------------------- | -------------------------------------------------------------------- |
| Choose a path by a value                                | `if-else`, with several conditions or cases                          |
| Choose a path by meaning                                | `question-classifier`                                                |
| Join, format or shorten text; a sum or count to show    | `template-transform` (Jinja2: `if`, `for`, `length`, `sum`, `round`) |
| Get fields out of free text                             | `parameter-extractor`, or an `llm` step with structured output       |
| Filter, sort or cut a list; its first or last item      | `list-operator`                                                      |
| Bring branches back together                            | `variable-aggregator`: the first in its list that ran                |
| Do the same for every item                              | [`iteration`](repeat.md)                                             |
| Repeat until something is true                          | [`loop`](repeat.md)                                                  |
| Remember, count or add up across messages or loop turns | [`assigner`](remember.md) on a conversation or loop variable         |
| Read a file's text                                      | `document-extractor`                                                 |

## A test an if-else can't do

A template's output is always text. To branch on something an if-else can't test, such as the length of a text, let the template answer a word, and test that word with `is`:

```yaml
template: '{% if text | length > 200 %}long{% else %}ok{% endif %}'
variables: [{ variable: text, value_selector: [start, ticket] }]
```

## When code is right

`code` is right when a later step needs a real number, list or object that no step above gives, for example from the JSON text in an HTTP `body`, and for work on dates, signatures or encodings. Keep it to that one job: leave choices, wording and calls to other services to other steps.
