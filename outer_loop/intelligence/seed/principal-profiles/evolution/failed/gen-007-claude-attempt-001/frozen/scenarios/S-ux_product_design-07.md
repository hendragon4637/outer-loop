# S-ux_product_design-07 - Government form redesign

Source scenario: `S-ux_product_design-07` (progressive-180-v1). Primary objective: **enable screen-reader use and plain language.**

## Task
A prototype "Apply for a community permit" form in plain language. Four fields: full name (required), date of birth as `DD/MM/YYYY` (required, must be a real past date), 5-digit postal code (required), and a consent checkbox (required). Submitting with problems must tell the person clearly what to fix, keep what they already typed, and let them correct and resubmit without reloading. A successful submit shows a confirmation with a reference number.

## Test hooks (`data-testid`)
- Inputs: `field-fullname`, `field-dob`, `field-postcode`, `field-consent` (checkbox). `submit`: the submit button.
- `error-summary`: container shown after a failed submit, listing every problem; each item is a link to its field.
- `error-fullname`, `error-dob`, `error-postcode`, `error-consent`: the inline message for each field, present only while that field is invalid.
- `success`: confirmation shown after a valid submit, containing a reference number of at least 6 letters, digits or hyphens.
- `status`: live region that receives feedback messages.
