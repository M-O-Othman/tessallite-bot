# Open questions: fix rounds that do not converge

Raised 28 Oct 2026 from the VM 1 tessallite-bot loop. Owner to decide.

## What was seen

Every fix round on `enhancement` and `bot-integration` added 680 to 960 lines (a new module,
`launch.py`, in one round). Each re-review covers only the fix, and finds new HIGH findings in
the code the fix added:

| Round | Fixer | Lines added | Review after it |
|---|---|---|---|
| enhancement 1 (`338470a`) | Faza3 | 829 | 1 HIGH, 3 MEDIUM, 1 LOW |
| enhancement 2 (`b233d27`) | Hadeya | 678 | 0 HIGH: merged |
| integration 1 (`b37b247`) | Hagras | 964 | 2 HIGH, 3 MEDIUM, 1 LOW |
| integration 2 (`891dc77`) | Faza3 | 958 | 4 HIGH, 3 MEDIUM (3 of the HIGH in the new `launch.py`) |

Nothing limits the number of fix rounds for blocking findings (`max_minor_fix_rounds` covers
MEDIUM and LOW only), and the integration branch stays untrusted throughout.

## Questions

1. **Limit fix rounds?**
   - (a) After N rounds (for example 3) with the HIGH count not falling, pause the run and ask
     the owner (recommended).
   - (b) No limit; keep fixing.
2. **Keep fixes small?**
   - (a) The fix instruction says: change only what the finding needs; no new modules or
     mechanisms without asking the Chief of Staff (recommended).
   - (b) Leave the fixers free to redesign.
3. **The current run (#9 on VM 1):** let it continue, or pause it after the round now running
   (Hadeya) for the owner to look at the branch?
