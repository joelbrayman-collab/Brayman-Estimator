# Instruction guides (branded step-by-step walkthroughs)

Owner-approved format (Joel, 14-19 Dec 2026) for teaching a person how to use one specific feature. First used for Bart's change-order sign-off, then Ben's text-the-link guide for CO-000005. Use it whenever Joel asks for "instructions" for Ben, a customer-facing helper, Nicole or anyone else.

## The format (do not drift from it)
- Navy masthead, transparent logo placed directly on the navy (never a plate, box or tile behind a logo). Use `logo/brayman-construction-logo-dark.png`.
- Gold rule under the masthead, sticky progress bar ("N of N steps done"), warm paper page.
- A "What is going on" card with 2-3 plain sentences and a few value tiles.
- Numbered step cards. Each has: short action title, one-line why, click-by-click list, optional "What you will see" picture of the screen, a gold button that opens the real screen, a tick box.
- Yellow note boxes for tips; red "Stop if..." boxes for anything that must not be guessed.
- Finish card appears when every box is ticked. Progress is saved in the reader's own browser only.
- Written "butt simple": short sentences, real button names, no jargon, no time estimates beyond "about N minutes" for the reader.

## How to make one
1. Copy `template.html`, fill every `{{placeholder}}`, set a unique progress key.
2. Use only facts verified from the app or repo; mark anything not checked live in the hand-off to Joel.
3. Test it in a browser at phone and laptop widths, and tick every box.
4. Deliver it as a private Claude artifact (publish the HTML plus the logo file); Joel shares it. Do not send it to anyone for him.
5. Leave the rendered guide in `examples/` only if Joel wants it kept; guides name real customers, so keep contact details and links out of the repo.

## Example
`examples/ben-allen-co5-text-guide.html` (logo path points at `../logo/`).

For MatterHeader (Discovery-Search) guides, use the same format with MatterHeader branding as directed by GPT/Joel; that repo's lane rules still apply.
