# Employment vs Entrepreneurship provenance

This folder preserves the original Website calculator. It is the calculation authority for the contractor office page. Do not edit `index.html`. Do not replace it with the parked Python decision tool.

| Fact | Value |
|------|--------|
| Website project | `appgprj_6a9095543b74819186183f9a522890e5` |
| Website version | 31 |
| Source SHA | `5dcb4f2b9cc0a291a16375f06ce89f09a02262cf` |
| Recorded deployment | `appgdep_6abd379bbb8081918aae3b170706263b` |
| Archive | `calibraytai-website-v31-concrete-stair-source-recovery.zip` |
| Archive SHA-256 | `c991ee6418da69a134a615a77dfa403b914cb2f90537a64c8c9896093eacc240` |
| Public route | `/employment-vs-entrepreneurship/` |
| Calculator | `website-source/public/employment-vs-entrepreneurship/index.html` |
| Calculator SHA-256 | `41f449de2a148a4f26b89cf52d6e878052a97d61e341f8a3fac8b5586e5fa295` |
| Test | `website-source/tests/employment-calculator.test.mjs` |
| Test SHA-256 | `d2ae8e1acff5313e483ac39a4c13fdd59a7ac00d75ae564a426f6b6e8b10d4cd` |
| Design record | `website-source/docs/superpowers/specs/2026-09-26-employment-vs-entrepreneurship-integration-design.md` |
| Design SHA-256 | `6d76168f8caff017c31cccaf01daab9e235ed2e7822a6699793ab909e070b34f` |
| Library note | The design record names library file `CalibraytAI_Business_Owner_App.html`, version 2. The recovered page is the Version 31 source. |
| Test command | `node --test website-source/tests/employment-calculator.test.mjs` |
| Office page proof | `node --test tests/office-page-browser.mjs` |
| Dependencies | None. The page is one HTML file. The test uses Node's built-in test runner and `vm`. |
| Office runtime | The signed-in office route sends this HTML file. The office does not call the public Website, does not run a Python formula, and does not write a project or an estimate. |

The comparison is neutral. A non-numeric entry is read as zero by the preserved `num` function. The page does not show a separate validation message.

## Version 1.1 (14 Oct 2026)

Joel's decision 5: invalid entries must show a clear message instead of becoming zero. `v1.1/index.html` is the office page from this date; `website-source/public/employment-vs-entrepreneurship/index.html` stays the immutable recovered reference (SHA-256 `41f449de…` unchanged).

| Fact | Value |
|------|--------|
| File | `v1.1/index.html` |
| SHA-256 | `4c5388482d596a9f10309903a0b17e13298af5e974f985023378de1c3c0250c3` |
| Change | The original `calc` is renamed `calcOriginal` and is otherwise byte-for-byte the same. A new `calc` first checks every number entry and every annual cost: blank, non-numeric or negative entries are outlined, a message is shown, and the results keep the last valid calculation. Valid entries call `calcOriginal` unchanged. |
| Proof | `tests/test_employment_calculator_v11.py`: identical results to the original for valid entry sets; refusal for blank, text and negative entries. |

## Version 1.1.1 (28 Dec 2026)

The Office page now keeps the business model and regular helper choice synchronized in both directions. Selecting No removes helper payroll and productivity gains. Calculation formulas are unchanged. The recovered source and 1.1 remain archived with their original hashes.

SHA-256 of `v1.1.1/index.html` is `aec86d9c3923cf39dbe7e6eee8b00eb9a53912d5f41faee02afec2ab2a7fba00`.

## Version 1.1.2

Compact mobile header and five visible steps. A recovery button focuses the first invalid entry across steps. The original calculation script is unchanged. SHA-256 of v1.1.2/index.html is bd54de7ddecaa055ef36682e53a444fe93c00c7e9618e6d81b2853c17fa09422.
