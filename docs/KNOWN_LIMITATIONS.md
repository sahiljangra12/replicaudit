# Known limitations

- The free AI model (3 billion parameters) is weak. In the live check of 28 December 2026 it failed to write a working script in both attempts, so reconstruction and sensitivity checks will often be missing. Findings from the authors' code do not depend on it.
- Accuracy on real papers and of the AI reconstruction is unknown.
- Paper labels rarely equal names in code. Without the code's names, many findings will be "Number found, model unverified" and need a person.
- LaTeX and HTML tables, side-by-side tables, R hypothesis tests, ARIMA and ML metrics are searched for numbers only.
- One language per package is run (the one with most scripts). Others are listed as not run.
- Stata, SAS, SPSS, MATLAB and Julia code is not run. Reading `.dta` or `.sav` files is not the same as running Stata or SPSS.
- Code that downloads data stops. Large or slow packages stop at 5 minutes.
- No OCR. Tables over several pages, merged headers and footnotes are not handled specially.
- The PDF location (page and position) is stored, but the PDF is not shown next to the estimate.
- Review happens on the command line; there are no reviewer accounts. The name of a reviewer is not verified.
- Steps cannot be resumed; an audit is run again as a whole.
- Uploads of unsent forms are not deleted automatically.
- Accessibility was checked with axe and by keyboard, not with screen readers or by people with disabilities. Phones were simulated in Chrome, not tested on devices or in Safari.
