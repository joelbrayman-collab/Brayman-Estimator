# Customer form: "Same as the project address" button (20 Dec 2026)

On the customer edit page (`/clients/<id>`), the "Customer's mailing address" box shows a button
**Same as the project address** whenever the customer has a project with a job address.

- One project: one button. Several projects: one button per project ("Same as the project address: <project name>").
- Pressing it fills street, city, province or state, postal code and country from the project's location
  (falling back to the project's address line for the street) and clears the unit field.
- It only fills the form. The office checks it and presses **Save Client**; nothing is saved by the button itself.
- No button appears on the New Customer form, or when no project has an address.

Code: `app/services/clients.py` (`project_address_options`), `app/routes/clients.py` (`edit_client`),
`app/templates/clients/_fields.html`, `app/static/js/customer-fields.js`.
Tests: `tests/test_client_same_as_project_address.py`.
