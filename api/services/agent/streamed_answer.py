"""Reconcile process text with the final answer of one Agent App turn."""


def remaining_answer(streamed: str, answer: str) -> str:
    """Return the unseen tail, preserving unrelated text and repetitions within an answer.

    A final answer may extend streamed text or already be the suffix of an
    intermediate explanation. Matching individual tokens would eat valid text
    at coincidental word boundaries.
    """
    if answer.startswith(streamed):
        return answer[len(streamed) :]
    if streamed.endswith(answer):
        return ""
    return answer
