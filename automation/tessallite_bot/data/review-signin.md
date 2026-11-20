Reviews through ChatGPT use the `GPT` command, which drives the ChatGPT page in a headless browser. It reads the ChatGPT sign-in saved in one shared browser profile, so every review harness uses the same sign-in.

**When to sign in:** on first use, and whenever a review stops with "Not logged in" or the Chief of Staff reports that reviews are blocked by the sign-in.

**How to sign in:**

1. Start the deployment's sign-in browser.
2. Open its page, sign in to chatgpt.com as usual and close the tab.
3. Stop the sign-in browser. The next review uses the new sign-in.

**Fallback:** a review tool set to the fallback reviewer uses a GPT model through the Codex sign-in instead, with no browser.

The exact commands and addresses belong to the deployment. A deployment shows its own steps here by placing `review-signin.md` next to its configuration file (one line per paragraph).
