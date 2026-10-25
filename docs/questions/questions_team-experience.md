# Team experience — owner questions

Plan: [`work/team-experience-plan.md`](../../work/team-experience-plan.md). Spec:
[`docs/SPEC.md`](../SPEC.md). Each question states what it blocks and the recommendation the
work proceeds on unless the owner answers otherwise.

## Q1. Chief of Staff model for conversation (blocks nothing; affects feel)

Today the Chief of Staff runs through `pi` with `deepseek/deepseek-v4-pro --thinking high`.
That fits planning but makes every chat reply slow (tens of seconds or more), which works
against the Grokbot feel.

- A. Separate setting for conversation: same harness and model with lower thinking for
  replies; high thinking stays for planning and loop decisions. **Recommended.**
- B. Keep high thinking for everything (slower replies; note the standing rule that
  DeepSeek runs at maximum reasoning).
- C. A different fast model for conversation only.

## Q2. Demo branch on the sample project (blocks A7, the live story)

The live story needs a real task branch with something for the review to find. The
requirement says activating a routine never creates branches by itself.

- A. I push one small branch `demo-1` to File-Commander (GitHub) containing a deliberate
  defect, as the operator preparing the demo, then enrol it through the conversation.
  **Recommended.**
- B. The owner pushes the branch.

## Q3. Phase B cutover (blocks phase B start, not phase A)

- A. Shadow one real Tessallite branch through this product while OpenClaw is paused for
  that branch only; then switch OpenClaw's loop off. **Recommended.**
- B. Switch OpenClaw off first and run all branches here.
