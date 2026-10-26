# Team experience — owner questions

Plan: [`work/team-experience-plan.md`](../../../work/team-experience-plan.md). Spec:
[`docs/SPEC.md`](../../product/spec.md). Each question states what it blocks and the recommendation the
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

## Q4. Can the Chief of Staff waive minor findings on the Tessallite integration branch? — ANSWERED

Owner, 2026-10-25: "keep it open, every project has its scenarios." Waiving MEDIUM/LOW is a
per-scenario policy setting; the product does not fix it globally (spec section 6).

The two owner statements differ:
- Workday scenario 5.1.2: the Chief of Staff may declare MEDIUM/LOW findings ceremonial or
  insignificant and mark the integration branch trusted.
- requirements-hl.md: "For our stricter Tessallite workday, every finding on the integration
  branch must be resolved, including MEDIUM and LOW. The Chief of Staff cannot simply waive
  those findings."

Options:
- A. Strict for Tessallite (no waivers); waivers allowed on other projects such as the sample.
- B. Waivers allowed for Tessallite too, each with a written reason shown in the conversation.
